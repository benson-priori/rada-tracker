import asyncio
import json
import logging
import os
import struct
import time
from datetime import datetime, timedelta, timezone

import store

HOST = os.environ.get("FMB_HOST", "0.0.0.0")
PORT = int(os.environ.get("FMB_PORT", "5027"))
ALLOWED = {i.strip() for i in os.environ.get("FMB_IMEIS", "").split(",") if i.strip()}
OUT = os.environ.get("FMB_OUT") or os.path.join(os.environ.get("STATE_DIRECTORY", "."), "records.jsonl")
MAX_CONN = int(os.environ.get("FMB_MAX_CONN", "50"))
IDLE_SECONDS = int(os.environ.get("FMB_IDLE_SECONDS", "600"))
COMMAND_TIMEOUT = int(os.environ.get("FMB_COMMAND_TIMEOUT", "60"))
COMMAND_TTL_HOURS = int(os.environ.get("FMB_COMMAND_TTL_HOURS", "24"))
POLL_SECONDS = float(os.environ.get("FMB_POLL_SECONDS", "1"))
MAX_PACKET = 65536
KEEP_FIELDS = ("time", "lat", "lon", "speed", "angle", "sats", "event_io")
KEEP_IO = ("239", "16")

log = logging.getLogger("fmb")
active = 0
sessions = {}
db = None


def crc16(data):
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def frame(body):
    return b"\x00\x00\x00\x00" + struct.pack(">I", len(body)) + body + struct.pack(">I", crc16(body))


def codec12_command(text):
    data = text.encode("ascii")
    return frame(b"\x0c\x01\x05" + struct.pack(">I", len(data)) + data + b"\x01")


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def raw(self, n):
        if self.pos + n > len(self.data):
            raise ValueError("packet too short")
        chunk = self.data[self.pos:self.pos + n]
        self.pos += n
        return chunk

    def u(self, n):
        return int.from_bytes(self.raw(n), "big")

    def s(self, n):
        return int.from_bytes(self.raw(n), "big", signed=True)

    def end(self):
        if self.pos != len(self.data):
            raise ValueError("trailing bytes")


def parse_codec12(body):
    r = Reader(body)
    if r.u(1) != 0x0C:
        raise ValueError("not codec 12")
    count = r.u(1)
    kind = r.u(1)
    text = r.raw(r.u(4)).decode("ascii", "replace")
    if r.u(1) != count:
        raise ValueError("command counts differ")
    r.end()
    return kind, text


def parse_avl(body):
    r = Reader(body)
    codec = r.u(1)
    if codec not in (0x08, 0x8E):
        raise ValueError(f"unsupported codec 0x{codec:02X}")
    ext = codec == 0x8E
    width = 2 if ext else 1
    count = r.u(1)
    records = []
    for _ in range(count):
        ts = r.u(8)
        rec = {
            "time": datetime.fromtimestamp(ts / 1000, timezone.utc).isoformat(),
            "priority": r.u(1),
            "lon": r.s(4) / 1e7,
            "lat": r.s(4) / 1e7,
            "alt": r.s(2),
            "angle": r.u(2),
            "sats": r.u(1),
            "speed": r.u(2),
            "event_io": r.u(width),
        }
        r.u(width)
        io = {}
        for size in (1, 2, 4, 8):
            for _ in range(r.u(width)):
                key = r.u(width)
                io[str(key)] = r.u(size)
        if ext:
            for _ in range(r.u(2)):
                key = r.u(2)
                io[str(key)] = r.raw(r.u(2)).hex()
        rec["io"] = io
        records.append(rec)
    if r.u(1) != count:
        raise ValueError("record counts differ")
    r.end()
    return codec, records


def slim(rec):
    io = rec["io"]
    keep = {k: io[k] for k in KEEP_IO if k in io}
    event = str(rec["event_io"])
    if event in io:
        keep[event] = io[event]
    return {**{k: rec[k] for k in KEEP_FIELDS}, "io": keep}


def save(imei, records):
    received = datetime.now(timezone.utc).isoformat()
    with open(OUT, "a", encoding="utf-8") as f:
        for rec in records:
            line = {"imei": imei, "received": received, **slim(rec)}
            f.write(json.dumps(line, separators=(",", ":")) + "\n")
        f.flush()
        os.fsync(f.fileno())


class Session:
    def __init__(self, imei, peer, writer):
        self.imei = imei
        self.peer = peer
        self.writer = writer
        self.lock = asyncio.Lock()
        self.inflight = None
        self.sent_at = 0.0

    async def send(self, data):
        async with self.lock:
            self.writer.write(data)
            await self.writer.drain()

    async def send_command(self, cid, text):
        self.inflight = cid
        self.sent_at = time.monotonic()
        store.mark_sent(db, cid)
        await self.send(codec12_command(text))
        log.info("%s command #%d sent: %s", self.imei, cid, store.redact(text))

    def answer(self, text):
        if self.inflight is None:
            log.info("%s unsolicited response: %s", self.imei, store.redact(text))
            return
        store.mark_answered(db, self.inflight, text)
        log.info("%s command #%d answered: %s", self.imei, self.inflight, store.redact(text))
        self.inflight = None


async def read(reader, n):
    return await asyncio.wait_for(reader.readexactly(n), IDLE_SECONDS)


async def session_loop(reader, writer, peer):
    size = struct.unpack(">H", await read(reader, 2))[0]
    if not 1 <= size <= 20:
        raise ValueError(f"bad IMEI length {size}")
    imei = (await read(reader, size)).decode("ascii", "replace")
    if not imei.isdigit() or not (imei in ALLOWED or store.is_allowed(db, imei)):
        log.warning("%s rejected IMEI %r", peer, imei)
        if imei.isdigit():
            store.note_rejected(db, imei, peer)
        writer.write(b"\x00")
        await writer.drain()
        return
    writer.write(b"\x01")
    await writer.drain()
    log.info("%s IMEI %s accepted", peer, imei)
    old = sessions.get(imei)
    if old is not None:
        old.writer.close()
    s = Session(imei, peer, writer)
    sessions[imei] = s
    store.device_seen(db, imei, peer)
    try:
        while True:
            first = await read(reader, 1)
            if first == b"\xff":
                continue
            head = first + await read(reader, 7)
            if head[:4] != b"\x00\x00\x00\x00":
                raise ValueError("bad preamble")
            length = struct.unpack(">I", head[4:])[0]
            if not 3 <= length <= MAX_PACKET:
                raise ValueError(f"bad data length {length}")
            body = await read(reader, length)
            crc = struct.unpack(">I", await read(reader, 4))[0]
            if crc16(body) != crc & 0xFFFF:
                raise ValueError("CRC mismatch")
            if body[0] == 0x0C:
                kind, text = parse_codec12(body)
                if kind == 0x06:
                    s.answer(text)
                continue
            codec, records = parse_avl(body)
            save(imei, records)
            store.save_records(db, imei, records)
            await s.send(struct.pack(">I", len(records)))
            store.device_seen(db, imei, peer)
            for rec in records:
                log.debug(
                    "%s %s lat=%.6f lon=%.6f speed=%dkm/h sats=%d",
                    imei, rec["time"], rec["lat"], rec["lon"], rec["speed"], rec["sats"],
                )
            log.debug("%s ACK %d record(s), codec 0x%02X", imei, len(records), codec)
    finally:
        if sessions.get(imei) is s:
            del sessions[imei]
            store.device_offline(db, imei, peer)
        if s.inflight is not None:
            store.mark_timeout(db, s.inflight)


async def handle(reader, writer):
    global active
    addr = writer.get_extra_info("peername")
    peer = f"{addr[0]}:{addr[1]}" if addr else "?"
    if active >= MAX_CONN:
        writer.close()
        return
    active += 1
    try:
        await session_loop(reader, writer, peer)
    except (asyncio.IncompleteReadError, TimeoutError, ConnectionError):
        pass
    except ValueError as e:
        log.warning("%s dropped: %s", peer, e)
    finally:
        active -= 1
        writer.close()


async def dispatch_once():
    cutoff = datetime.now(timezone.utc) - timedelta(hours=COMMAND_TTL_HOURS)
    store.expire_queued(db, cutoff.isoformat(timespec="seconds"))
    for s in list(sessions.values()):
        if s.inflight is not None and time.monotonic() - s.sent_at > COMMAND_TIMEOUT:
            store.mark_timeout(db, s.inflight)
            log.warning("%s command #%d got no answer", s.imei, s.inflight)
            s.inflight = None
        if s.inflight is None:
            row = store.next_queued(db, s.imei)
            if row is not None:
                try:
                    await s.send_command(row["id"], row["command"])
                except (ConnectionError, OSError):
                    store.mark_timeout(db, row["id"])
                    s.inflight = None


async def dispatcher():
    while True:
        try:
            await dispatch_once()
        except Exception:
            log.exception("dispatcher failed")
        await asyncio.sleep(POLL_SECONDS)


async def main():
    global db
    db = store.connect()
    db.execute("update devices set online=0")
    for imei in ALLOWED:
        if store.luhn_ok(imei) and not store.is_allowed(db, imei):
            store.allow(db, imei)
    db.execute("update commands set status=? where status=?", (store.TIMEOUT, store.SENT))
    server = await asyncio.start_server(handle, HOST, PORT, limit=MAX_PACKET)
    log.info("listening on %s:%d, writing %s", HOST, PORT, OUT)
    task = asyncio.create_task(dispatcher())
    async with server:
        try:
            await server.serve_forever()
        finally:
            task.cancel()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    asyncio.run(main())
