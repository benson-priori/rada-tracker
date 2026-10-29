import base64
import hashlib
import hmac
import secrets
import struct
from datetime import datetime
from typing import Protocol
from urllib.parse import quote

from rada.adapters.errors import AdapterError, HealthResult, Permanent

PERIOD_SECONDS = 30
DIGITS = 6
DRIFT_STEPS = 1
SECRET_BYTES = 20


class TotpError(AdapterError):
    code = "totp_error"


class TotpPermanent(TotpError, Permanent):
    code = "totp_permanent"


class TotpVerifier(Protocol):
    name: str

    def verify(self, secret: bytes, code: str, at: datetime) -> int | None: ...

    async def healthcheck(self) -> HealthResult: ...


def generate_secret(length: int = SECRET_BYTES) -> bytes:
    if length < 16:
        raise TotpPermanent("weak_secret", "TOTP secrets must be at least 16 bytes")
    return secrets.token_bytes(length)


def secret_to_base32(secret: bytes) -> str:
    return base64.b32encode(secret).decode("ascii").rstrip("=")


def secret_from_base32(text: str) -> bytes:
    padded = text.strip().upper().replace(" ", "")
    padded += "=" * (-len(padded) % 8)
    try:
        return base64.b32decode(padded)
    except ValueError as e:
        raise TotpPermanent("bad_secret_encoding", "secret is not base32") from e


def time_step(at: datetime, period: int = PERIOD_SECONDS) -> int:
    if at.tzinfo is None:
        raise TotpPermanent("naive_datetime", "TOTP needs an aware datetime")
    return int(at.timestamp()) // period


def hotp(secret: bytes, counter: int, digits: int = DIGITS) -> str:
    digest = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(binary % (10**digits)).zfill(digits)


def totp_code(secret: bytes, at: datetime, period: int = PERIOD_SECONDS, digits: int = DIGITS) -> str:
    return hotp(secret, time_step(at, period), digits)


def provisioning_uri(secret: bytes, account: str, issuer: str = "Rada") -> str:
    label = quote(f"{issuer}:{account}", safe="")
    return (
        f"otpauth://totp/{label}?secret={secret_to_base32(secret)}&issuer={quote(issuer, safe='')}"
        f"&algorithm=SHA1&digits={DIGITS}&period={PERIOD_SECONDS}"
    )


RFC6238_SECRET = b"12345678901234567890"
RFC6238_STEP_1_EIGHT_DIGITS = "94287082"


def self_test() -> bool:
    """RFC 6238 appendix B at T=59: proves HMAC-SHA1 works here, which a FIPS-restricted OpenSSL can refuse."""
    try:
        return hotp(RFC6238_SECRET, 1, 8) == RFC6238_STEP_1_EIGHT_DIGITS
    except ValueError:
        return False


def well_formed(code: str, digits: int = DIGITS) -> bool:
    return isinstance(code, str) and len(code) == digits and code.isdigit()
