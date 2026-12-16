import re
import struct
from datetime import UTC, datetime

PREAMBLE = b"\x00\x00\x00\x00"
MAX_PACKET = 65536
MAX_COMMAND = 1000
CODEC8, CODEC8E, CODEC12 = 0x08, 0x8E, 0x0C
CODEC12_COMMAND, CODEC12_RESPONSE = 0x05, 0x06
SIM_PROBE = "getimeiccid"
_REPLY_ICCID = re.compile(r"\bI?CCID\s*:?\s*([0-9]{18,22})F?\b", re.IGNORECASE)
_REPLY_IMEI = re.compile(r"\bIMEI\s*:?\s*([0-9]{15})\b", re.IGNORECASE)


def crc16(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def frame(body: bytes) -> bytes:
    return PREAMBLE + struct.pack(">I", len(body)) + body + struct.pack(">I", crc16(body))


def codec12_command(text: str) -> bytes:
    data = text.encode("ascii")
    return frame(bytes([CODEC12, 1, CODEC12_COMMAND]) + struct.pack(">I", len(data)) + data + b"\x01")


class Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def raw(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise ValueError("packet too short")
        chunk = self.data[self.pos : self.pos + n]
        self.pos += n
        return chunk

    def u(self, n: int) -> int:
        return int.from_bytes(self.raw(n), "big")

    def s(self, n: int) -> int:
        return int.from_bytes(self.raw(n), "big", signed=True)

    def end(self) -> None:
        if self.pos != len(self.data):
            raise ValueError("trailing bytes")


def parse_codec12(body: bytes) -> tuple[int, str]:
    r = Reader(body)
    if r.u(1) != CODEC12:
        raise ValueError("not codec 12")
    count = r.u(1)
    kind = r.u(1)
    text = r.raw(r.u(4)).decode("ascii", "replace")
    if r.u(1) != count:
        raise ValueError("command counts differ")
    r.end()
    return kind, text


def parse_avl(body: bytes) -> tuple[int, list[dict]]:
    r = Reader(body)
    codec = r.u(1)
    if codec not in (CODEC8, CODEC8E):
        raise ValueError(f"unsupported codec 0x{codec:02X}")
    ext = codec == CODEC8E
    width = 2 if ext else 1
    count = r.u(1)
    records = []
    for _ in range(count):
        ts = r.u(8)
        rec = {
            "time": datetime.fromtimestamp(ts / 1000, UTC).isoformat(),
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


def iccid_from_reply(text: str, imei: str) -> str | None:
    """The SIM's ICCID in a `getimeiccid` reply (`IMEI: 358480084593450, CCID: 8937002180500123456`), or None when
    the reply names no ICCID, names it twice, or names another tracker's IMEI: a late answer to another command must
    never be read as this tracker's SIM."""
    iccids = _REPLY_ICCID.findall(text)
    imeis = _REPLY_IMEI.findall(text)
    if len(iccids) != 1 or imeis != [imei]:
        return None
    return iccids[0]


def luhn_ok(imei: str) -> bool:
    if len(imei) != 15 or not imei.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(imei)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def validate_command(text: str) -> str:
    text = text.strip()
    if not text or len(text) > MAX_COMMAND or not (text.isascii() and text.isprintable()):
        raise ValueError(f"command must be 1-{MAX_COMMAND} printable ASCII characters")
    return text
