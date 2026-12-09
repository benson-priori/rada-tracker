import hashlib
import hmac
import re
import secrets

PREFIX = "rada_"
KINDS = {"at": "access", "rt": "refresh", "lt": "login", "ds": "device", "pl": "password_link"}
_TOKEN = re.compile(r"^rada_(at|rt|lt|ds|pl)_([A-Za-z0-9_-]{43})$")


def new_token(kind: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown token kind: {kind}")
    return f"{PREFIX}{kind}_{secrets.token_urlsafe(32)}"


def token_kind(token: str) -> str | None:
    m = _TOKEN.match(token)
    return m.group(1) if m else None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def new_code(digits: int = 6) -> str:
    return str(secrets.randbelow(10**digits)).zfill(digits)


def code_hash(code: str, scope: str, pepper: bytes) -> str:
    return hmac.new(pepper, f"{scope}:{code}".encode(), hashlib.sha256).hexdigest()


def key_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:32]


def equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
