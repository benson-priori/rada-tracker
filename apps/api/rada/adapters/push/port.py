import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from rada.adapters.errors import AdapterError, HealthResult, Indeterminate, Permanent, Temporary
from rada.adapters.http import ErrorFamily
from rada.adapters.validation import IDEMPOTENCY_KEY_RULE, idempotency_key_ok

MAX_TOKEN = 4096
MAX_TITLE = 100
MAX_BODY = 1000
MAX_DATA_KEYS = 20
MAX_DATA_VALUE = 1000


class PushError(AdapterError):
    code = "push_error"


class PushTemporary(PushError, Temporary):
    code = "push_temporary"


class PushPermanent(PushError, Permanent):
    code = "push_permanent"


class PushIndeterminate(PushError, Indeterminate):
    code = "push_indeterminate"


ERRORS = ErrorFamily(PushTemporary, PushPermanent, PushIndeterminate)


@dataclass(frozen=True)
class PushResult:
    provider_id: str
    accepted: bool


class PushGateway(Protocol):
    name: str

    async def send(
        self, device_token: str, title: str, body: str, data: Mapping[str, str], idempotency_key: str
    ) -> PushResult: ...

    async def healthcheck(self) -> HealthResult: ...


def _clean_text(value: object, limit: int, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PushPermanent(f"empty_{what}", f"push {what} is empty")
    if len(value) > limit:
        raise PushPermanent(f"{what}_too_long", f"push {what} exceeds {limit} characters")
    if any(ch != "\n" and unicodedata.category(ch) in ("Cc", "Cf") for ch in value):
        raise PushPermanent("control_characters", f"push {what} contains control characters")
    return value


def validate_token(token: object) -> str:
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN or not token.isprintable() or " " in token:
        raise PushPermanent("invalid_device_token", "device token must be a printable string without spaces")
    return token


def validate_title(title: object) -> str:
    return _clean_text(title, MAX_TITLE, "title")


def validate_body(body: object) -> str:
    return _clean_text(body, MAX_BODY, "body")


def validate_idempotency_key(key: object) -> str:
    if not idempotency_key_ok(key):
        raise PushPermanent("invalid_idempotency_key", IDEMPOTENCY_KEY_RULE)
    return str(key)


def validate_data(data: Mapping[str, str] | None) -> dict[str, str]:
    data = dict(data or {})
    if len(data) > MAX_DATA_KEYS:
        raise PushPermanent("too_much_data", f"push data has more than {MAX_DATA_KEYS} keys")
    for key, value in data.items():
        if not isinstance(key, str) or not key or not isinstance(value, str) or len(value) > MAX_DATA_VALUE:
            raise PushPermanent("invalid_data", "push data keys and values must be short strings")
    return data
