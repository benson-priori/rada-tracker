import asyncio
import logging
import struct
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from rada.devices import codec
from rada.devices.masking import mask_secrets
from rada.devices.store import DeviceStore
from rada.devices.tls import TlsEndpoint, open_tls_port

log = logging.getLogger("rada.listener")
ACCEPT, REJECT = b"\x01", b"\x00"
PREAMBLE = b"\x00\x00\x00\x00"
KEEPALIVE = b"\xff"


@dataclass(frozen=True)
class Limits:
    max_conn: int = 500
    max_conn_per_ip: int = 20
    handshake_seconds: float = 10.0
    idle_seconds: float = 600.0
    command_timeout: float = 60.0
    command_ttl_hours: float = 24.0
    poll_seconds: float = 1.0
    probe_sim: bool = False


class Session:
    def __init__(self, imei: str, peer: str, writer: asyncio.StreamWriter, probe_sim: bool = False):
        self.imei = imei
        self.peer = peer
        self.writer = writer
        self.lock = asyncio.Lock()
        self.inflight: int | None = None
        self.sent_at = 0.0
        self.probe_due = probe_sim
        self.probing = False

    @property
    def busy(self) -> bool:
        return self.inflight is not None or self.probing

    async def send(self, data: bytes) -> None:
        async with self.lock:
            self.writer.write(data)
            await self.writer.drain()

    async def send_command(self, store: DeviceStore, command_id: int, text: str) -> None:
        await store.mark_command_sent(command_id)
        self.inflight = command_id
        self.sent_at = time.monotonic()
        await self.send(codec.codec12_command(text))
        log.info("%s command #%d sent: %s", self.imei, command_id, mask_secrets(text))

    async def probe(self) -> None:
        """Ask the tracker for its SIM once per session, before any queued command."""
        self.probe_due = False
        self.probing = True
        self.sent_at = time.monotonic()
        await self.send(codec.codec12_command(codec.SIM_PROBE))
        log.info("%s SIM probe sent", self.imei)

    def probe_timed_out(self) -> None:
        self.probing = False
        log.warning("%s SIM probe got no answer", self.imei)

    async def answer(self, store: DeviceStore, text: str) -> str | None:
        """Route a reply to what is in flight; returns the SIM outcome when it answered the probe."""
        if self.probing:
            self.probing = False
            return await self._attest(store, text)
        if self.inflight is None:
            log.info("%s unsolicited response: %s", self.imei, mask_secrets(text))
            return None
        await store.mark_command_answered(self.inflight, text)
        log.info("%s command #%d answered: %s", self.imei, self.inflight, mask_secrets(text))
        self.inflight = None
        return None

    async def _attest(self, store: DeviceStore, text: str) -> str:
        iccid = codec.iccid_from_reply(text, self.imei)
        if iccid is None:
            log.warning("%s SIM probe answer unreadable: %s", self.imei, mask_secrets(text))
            return "sim_unreadable"
        try:
            matches = await store.attest_sim(self.imei, iccid)
        except Exception:
            log.exception("%s SIM attestation failed", self.imei)
            return "sim_attest_failed"
        log.info("%s SIM %s %s", self.imei, iccid, "matches inventory" if matches else "differs from inventory")
        return "sim_matched" if matches else "sim_mismatch"


class PacketHooks(Protocol):
    def on_packet(self, imei: str, records: int, seconds: float) -> None: ...


class Listener:
    def __init__(
        self,
        store: DeviceStore,
        limits: Limits | None = None,
        host: str = "0.0.0.0",
        port: int = 5027,
        hooks: PacketHooks | None = None,
        tls: TlsEndpoint | None = None,
    ):
        self.store = store
        self.tls = tls
        self.hooks = hooks
        self.limits = limits or Limits()
        self.host = host
        self.port = port
        self.sessions: dict[str, Session] = {}
        self.active = 0
        self.per_ip: Counter[str] = Counter()
        self.stats: Counter[str] = Counter()
        self.newest: dict[str, datetime] = {}
        self.server: asyncio.AbstractServer | None = None
        self.tls_server: asyncio.AbstractServer | None = None
        self._dispatcher: asyncio.Task | None = None

    async def start(self) -> "Listener":
        await self.store.boot_reset()
        if self.tls is not None:
            self.tls_server = await open_tls_port(
                self.handle, self.host, self.tls, self.limits.handshake_seconds, self.stats
            )
        self.server = await asyncio.start_server(self.handle, self.host, self.port, limit=codec.MAX_PACKET)
        self._dispatcher = asyncio.create_task(self._dispatch_loop())
        log.info("listening on %s", ", ".join(str(s.getsockname()) for s in self.server.sockets))
        if self.tls_server is not None:
            log.info("listening for TLS on %s", ", ".join(str(s.getsockname()) for s in self.tls_server.sockets))
        return self

    @property
    def bound_port(self) -> int:
        return self.server.sockets[0].getsockname()[1]

    def is_serving(self) -> bool:
        ports = [self.server] if self.tls is None else [self.server, self.tls_server]
        return all(port is not None and port.is_serving() for port in ports)

    async def serve_forever(self) -> None:
        async with self.server:
            await self.server.serve_forever()

    async def close(self) -> None:
        if self._dispatcher is not None:
            self._dispatcher.cancel()
        for s in list(self.sessions.values()):
            s.writer.close()
        for server in (self.server, self.tls_server):
            if server is not None:
                server.close()
                await server.wait_closed()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        addr = writer.get_extra_info("peername")
        ip = addr[0] if addr else "?"
        peer = f"{addr[0]}:{addr[1]}" if addr else "?"
        if self.active >= self.limits.max_conn or self.per_ip[ip] >= self.limits.max_conn_per_ip:
            self.stats["refused_limit"] += 1
            writer.close()
            return
        self.active += 1
        self.per_ip[ip] += 1
        try:
            await self._session_loop(reader, writer, peer)
        except (asyncio.IncompleteReadError, TimeoutError, ConnectionError):
            pass
        except ValueError as e:
            self.stats["dropped_bad_packet"] += 1
            log.warning("%s dropped: %s", peer, e)
        except Exception:
            self.stats["dropped_error"] += 1
            log.exception("%s dropped after an internal error", peer)
        finally:
            self.active -= 1
            self.per_ip[ip] -= 1
            if self.per_ip[ip] <= 0:
                del self.per_ip[ip]
            writer.close()

    async def _session_loop(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, peer: str) -> None:
        hs = self.limits.handshake_seconds
        size = struct.unpack(">H", await _read(reader, 2, hs))[0]
        if not 1 <= size <= 20:
            raise ValueError(f"bad IMEI length {size}")
        imei = (await _read(reader, size, hs)).decode("ascii", "replace")
        if not imei.isdigit() or not await self.store.session_started(imei, peer):
            self.stats["rejected_imei"] += 1
            log.warning("%s rejected IMEI %r", peer, imei)
            writer.write(REJECT)
            await writer.drain()
            return
        writer.write(ACCEPT)
        await writer.drain()
        log.info("%s IMEI %s accepted", peer, imei)
        old = self.sessions.get(imei)
        if old is not None:
            self.stats["duplicate_session"] += 1
            log.warning("%s IMEI %s replaced session from %s", peer, imei, old.peer)
            old.writer.close()
        s = Session(imei, peer, writer, probe_sim=self.limits.probe_sim)
        self.sessions[imei] = s
        try:
            while True:
                body = await self._read_frame(reader)
                if body is None:
                    continue
                if body[0] == codec.CODEC12:
                    kind, text = codec.parse_codec12(body)
                    if kind == codec.CODEC12_RESPONSE:
                        outcome = await s.answer(self.store, text)
                        if outcome is not None:
                            self.stats[outcome] += 1
                    continue
                framed_at = time.monotonic()
                codec_id, records = codec.parse_avl(body)
                result = await self.store.ingest_batch(imei, peer, body, records)
                await s.send(struct.pack(">I", len(records)))
                self._observe(imei, len(records), time.monotonic() - framed_at)
                self.stats["records"] += len(records)
                self.stats["records_out_of_order"] += self._behind(imei, records)
                self.stats["duplicates"] += result.duplicates
                self.stats["rejected_records"] += result.rejected
                log.info("%s ACK %d record(s), codec 0x%02X, %d new", imei, len(records), codec_id, result.inserted)
        finally:
            if self.sessions.get(imei) is s:
                del self.sessions[imei]
                await self.store.session_ended(imei, peer)
            if s.inflight is not None:
                await self.store.mark_command_timeout(s.inflight)

    def _behind(self, imei: str, records: list[dict]) -> int:
        """Records older than the newest one this tracker sent in an earlier packet. The worker reads positions newer
        than its cursor, so a record stored behind it is never read: the tracker must send its backlog oldest first
        (review A18), and this counts the times it did not."""
        times = [datetime.fromisoformat(r["time"]) for r in records if r.get("time")]
        if not times:
            return 0
        newest = self.newest.get(imei)
        self.newest[imei] = max(times) if newest is None else max(newest, *times)
        return 0 if newest is None else sum(t < newest for t in times)

    def _observe(self, imei: str, records: int, seconds: float) -> None:
        if self.hooks is None:
            return
        try:
            self.hooks.on_packet(imei, records, seconds)
        except Exception:
            log.exception("packet hook failed")

    async def _read_frame(self, reader: asyncio.StreamReader) -> bytes | None:
        idle = self.limits.idle_seconds
        first = await _read(reader, 1, idle)
        if first == KEEPALIVE:
            return None
        head = first + await _read(reader, 7, idle)
        if head[:4] != PREAMBLE:
            raise ValueError("bad preamble")
        length = struct.unpack(">I", head[4:])[0]
        if not 3 <= length <= codec.MAX_PACKET:
            raise ValueError(f"bad data length {length}")
        body = await _read(reader, length, idle)
        crc = struct.unpack(">I", await _read(reader, 4, idle))[0]
        if codec.crc16(body) != crc & 0xFFFF:
            raise ValueError("CRC mismatch")
        return body

    async def dispatch_once(self) -> None:
        cutoff = datetime.now(UTC) - timedelta(hours=self.limits.command_ttl_hours)
        await self.store.expire_queued(cutoff)
        for s in list(self.sessions.values()):
            late = time.monotonic() - s.sent_at > self.limits.command_timeout
            if s.probing and late:
                s.probe_timed_out()
                self.stats["sim_probe_timeout"] += 1
            if s.inflight is not None and late:
                await self.store.mark_command_timeout(s.inflight)
                self.stats["command_timeout"] += 1
                log.warning("%s command #%d got no answer", s.imei, s.inflight)
                s.inflight = None
            if s.probe_due and not s.busy:
                try:
                    await s.probe()
                except (ConnectionError, OSError):
                    s.probing = False
                continue
            if not s.busy:
                queued = await self.store.next_queued_command(s.imei)
                if queued is not None:
                    try:
                        await s.send_command(self.store, queued.id, queued.text)
                    except (ConnectionError, OSError):
                        await self.store.mark_command_timeout(queued.id)
                        s.inflight = None

    async def _dispatch_loop(self) -> None:
        while True:
            try:
                await self.dispatch_once()
            except Exception:
                log.exception("dispatcher failed")
            await asyncio.sleep(self.limits.poll_seconds)


async def _read(reader: asyncio.StreamReader, n: int, timeout: float) -> bytes:
    return await asyncio.wait_for(reader.readexactly(n), timeout)
