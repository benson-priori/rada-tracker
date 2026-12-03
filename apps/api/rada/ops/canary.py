import asyncio
import logging
import struct
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from rada.core.settings import Settings, settings
from rada.devices import codec
from rada.ops import canary_trip, health
from rada.ops.canary_trip import PgTripSource, TripSource

log = logging.getLogger("rada.ops.canary")
NAIROBI = (-1.286389, 36.817223)
Step = Callable[[], Awaitable[str | None]]
TEST_IMEI_PREFIX = "00"


class CanaryOff(RuntimeError):
    pass


def imei_problem(imei: str) -> str | None:
    """Why `imei` may not be the canary's tracker, or None when it may.

    The canary writes made-up positions through the production listener, which accepts any tracker in inventory,
    fitted or not. A real tracker's IMEI would put those positions on a customer's vehicle, its trips and its alerts.
    GSMA TS.06 keeps reporting body 00 for test IMEIs, which no Teltonika tracker carries."""
    if not codec.luhn_ok(imei):
        return "must be 15 digits with a valid check digit"
    if not imei.startswith(TEST_IMEI_PREFIX):
        return "must be a test IMEI (GSMA reporting body 00), never a real tracker's"
    return None


def payment_refusal(s: Settings) -> str | None:
    """Why the synthetic payment may not run with these settings, or None when it may.

    Rada sends no money (no STK push, no B2C), so the harm a synthetic payment can do is to be booked as real:
    credited, receipted and texted to a phone. It may run only where every payment source and the SMS gateway are
    the fakes, which production refuses (`fake_payment_source_in_production`)."""
    if s.environment == "production":
        return "never in production: a synthetic payment would be booked as real money"
    if set(s.payment_sources) != {"fake"}:
        return "runs only with RADA_PAYMENT_SOURCES=fake"
    if s.sms_gateway != "fake":
        return "runs only with RADA_SMS_GATEWAY=fake: a matched payment can text the payer"
    return None


def encode_avl(records: list[dict]) -> bytes:
    if not 1 <= len(records) <= 255:
        raise ValueError("1 to 255 records per packet")
    out = bytearray([codec.CODEC8, len(records)])
    for rec in records:
        at = datetime.fromisoformat(rec["time"])
        if at.tzinfo is None:
            raise ValueError("record time must be timezone aware")
        out += struct.pack(">Q", int(at.timestamp() * 1000))
        out += struct.pack(">B", rec.get("priority", 1))
        out += struct.pack(">i", round(rec["lon"] * 1e7))
        out += struct.pack(">i", round(rec["lat"] * 1e7))
        out += struct.pack(">h", rec.get("alt", 0))
        out += struct.pack(">H", rec.get("angle", 0))
        out += struct.pack(">B", rec.get("sats", 0))
        out += struct.pack(">H", rec.get("speed", 0))
        io = {int(k): int(v) for k, v in rec.get("io", {}).items()}
        by_size: dict[int, list[tuple[int, int]]] = {1: [], 2: [], 4: [], 8: []}
        for key, value in sorted(io.items()):
            if not 0 <= key <= 255:
                raise ValueError("codec 8 IO ids are one byte")
            size = next(n for n in (1, 2, 4, 8) if value < 1 << (8 * n))
            by_size[size].append((key, value))
        out += struct.pack(">BB", rec.get("event_io", 0), len(io))
        for size in (1, 2, 4, 8):
            out += struct.pack(">B", len(by_size[size]))
            for key, value in by_size[size]:
                out += struct.pack(">B", key) + value.to_bytes(size, "big")
    out += struct.pack(">B", len(records))
    return bytes(out)


def synthetic_record(seq: int, at: datetime | None = None, ignition: int = 1, speed: int = 40) -> dict:
    at = at or datetime.now(UTC)
    lat, lon = NAIROBI
    return {
        "time": at.isoformat(),
        "priority": 1,
        "lat": lat + seq * 0.0005,
        "lon": lon + seq * 0.0005,
        "alt": 1660,
        "angle": (seq * 15) % 360,
        "sats": 11,
        "speed": speed,
        "event_io": 239,
        "io": {"239": ignition, "240": 1 if speed else 0, "21": 4, "66": 12800, "16": 100000 + seq * 50},
    }


@dataclass(frozen=True)
class StepResult:
    name: str
    status: str
    seconds: float
    detail: str = ""


@dataclass
class CanaryResult:
    ok: bool
    steps: list[StepResult] = field(default_factory=list)
    seconds: float = 0.0

    def summary(self) -> str:
        parts = [
            f"{s.name}={s.status}" + (f"({s.detail})" if s.detail and s.status != "ok" else "") for s in self.steps
        ]
        return ("canary ok" if self.ok else "canary FAILED") + f" in {self.seconds:.1f}s: " + ", ".join(parts)


class Skip(Exception):
    pass


class Canary:
    def __init__(
        self,
        s: Settings | None = None,
        *,
        imei: str | None = None,
        host: str | None = None,
        port: int | None = None,
        budget: float | None = None,
        records: int = 3,
        trips: TripSource | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        s = s or settings()
        self.s = s
        self.imei = imei or s.canary_imei
        self.host = host or s.canary_listener_host
        self.port = port or s.canary_listener_port
        self.budget = budget or s.canary_budget_seconds
        self.records = records
        self.clock = clock
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self.extra_steps: dict[str, Step] = {}
        self.trips = trips
        self.owns_trips = False

    def add_step(self, name: str, step: Step) -> None:
        self.extra_steps[name] = step

    async def run(self) -> CanaryResult:
        if not self.imei:
            raise CanaryOff("RADA_CANARY_IMEI is not set; the canary is off until its test-IMEI tracker is in stock")
        if problem := imei_problem(self.imei):
            raise RuntimeError(f"RADA_CANARY_IMEI {problem}")
        t0 = time.monotonic()
        result = CanaryResult(ok=True)
        steps: dict[str, Step] = {
            "connect": self.connect,
            "positions": self.positions,
            **self.extra_steps,
            "trip_closed": self.trip_closed,
            "payment_matched": self.payment_matched,
        }
        async with health.job("canary", s=self.s):
            try:
                for name, step in steps.items():
                    remaining = self.budget - (time.monotonic() - t0)
                    if remaining <= 0:
                        result.steps.append(StepResult(name, "fail", 0.0, "time budget exhausted"))
                        result.ok = False
                        break
                    st = time.monotonic()
                    try:
                        detail = await asyncio.wait_for(step(), remaining)
                        result.steps.append(StepResult(name, "ok", round(time.monotonic() - st, 3), detail or ""))
                    except Skip as e:
                        result.steps.append(StepResult(name, "skipped", round(time.monotonic() - st, 3), str(e)))
                    except Exception as e:
                        why = f"{type(e).__name__}: {e}" if str(e) else f"no answer in the {remaining:.1f}s left"
                        result.steps.append(StepResult(name, "fail", round(time.monotonic() - st, 3), why[:200]))
                        result.ok = False
                        break
            finally:
                await self.close()
            result.seconds = round(time.monotonic() - t0, 1)
            log.info(result.summary(), extra={"imei": self.imei, "ok": result.ok})
            if not result.ok:
                raise RuntimeError(result.summary())
        return result

    async def connect(self) -> str:
        self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
        self.writer.write(struct.pack(">H", len(self.imei)) + self.imei.encode("ascii"))
        await self.writer.drain()
        answer = await self.reader.readexactly(1)
        if answer != b"\x01":
            raise RuntimeError(f"handshake refused ({answer.hex()}): is {self.imei} in stock and not retired?")
        return f"{self.host}:{self.port}"

    async def positions(self) -> str:
        now = self.clock()
        recs = [
            synthetic_record(i, at=now.replace(microsecond=0) - timedelta(seconds=10 * (self.records - i)))
            for i in range(self.records)
        ]
        return f"{await self._send(recs)} records acked"

    async def trip_closed(self) -> str:
        """A drive between two made-up termini, read back as the worker reads it and closed by every engine on the
        live thresholds (`canary_trip`); nothing but the positions is written, and no worker turns them into a trip,
        because the canary's tracker is never fitted to a vehicle."""
        if self.trips is None:
            self.trips, self.owns_trips = await PgTripSource.connect(self.s), True
        config = await self.trips.thresholds()
        drive = canary_trip.plan(config, NAIROBI, self.clock().replace(microsecond=0) - timedelta(seconds=1))
        await self._send(list(drive.records))
        stored = await self.trips.positions(self.imei, drive.first, drive.last)
        return canary_trip.judge(drive, stored, config)

    async def payment_matched(self) -> str:
        if refusal := payment_refusal(self.s):
            raise Skip(refusal)
        raise Skip("payment step not built yet")

    async def _send(self, records: list[dict]) -> int:
        self.writer.write(codec.frame(encode_avl(records)))
        await self.writer.drain()
        ack = struct.unpack(">I", await self.reader.readexactly(4))[0]
        if ack != len(records):
            raise RuntimeError(f"ACK count {ack} differs from {len(records)} records sent")
        return ack

    async def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
            self.writer = None
        if self.owns_trips and self.trips is not None:
            await self.trips.close()
            self.trips, self.owns_trips = None, False
