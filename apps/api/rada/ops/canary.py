import asyncio
import logging
import struct
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from rada.core.settings import Settings, settings
from rada.devices import codec
from rada.ops import health

log = logging.getLogger("rada.ops.canary")
NAIROBI = (-1.286389, 36.817223)
Step = Callable[[], Awaitable[str | None]]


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
    ):
        s = s or settings()
        self.s = s
        self.imei = imei or s.canary_imei
        self.host = host or s.canary_listener_host
        self.port = port or s.canary_listener_port
        self.budget = budget or s.canary_budget_seconds
        self.records = records
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self.extra_steps: dict[str, Step] = {}

    def add_step(self, name: str, step: Step) -> None:
        self.extra_steps[name] = step

    async def run(self) -> CanaryResult:
        if not self.imei:
            raise RuntimeError("RADA_CANARY_IMEI is not set; the canary needs the canary tenant's tracker IMEI")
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
                        result.steps.append(
                            StepResult(name, "fail", round(time.monotonic() - st, 3), f"{type(e).__name__}: {e}"[:200])
                        )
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
        now = datetime.now(UTC)
        recs = [
            synthetic_record(i, at=now.replace(microsecond=0) - timedelta(seconds=10 * (self.records - i)))
            for i in range(self.records)
        ]
        self.writer.write(codec.frame(encode_avl(recs)))
        await self.writer.drain()
        ack = struct.unpack(">I", await self.reader.readexactly(4))[0]
        if ack != len(recs):
            raise RuntimeError(f"ACK count {ack} differs from {len(recs)} records sent")
        return f"{ack} records acked"

    async def trip_closed(self) -> str:
        raise Skip("trip engine not deployed yet")

    async def payment_matched(self) -> str:
        raise Skip("payment source not deployed yet")

    async def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
            self.writer = None
