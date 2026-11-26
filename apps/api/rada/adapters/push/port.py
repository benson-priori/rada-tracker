import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from rada.adapters.errors import AdapterError, HealthResult, Indeterminate, Permanent, Temporary
from rada.adapters.http import ErrorFamily
from rada.adapters.sms.port import PROVIDER_ID_RULE, provider_id_ok
from rada.adapters.validation import IDEMPOTENCY_KEY_RULE, idempotency_key_ok

MAX_TOKEN = 4096
MAX_TITLE = 100
MAX_BODY = 1000
MAX_DATA_KEYS = 20
MAX_DATA_VALUE = 1000
MAX_RECEIPTS = 1000

ReceiptState = Literal["delivered", "failed", "unknown"]
UNKNOWN_REASON = "unknown_reason"
FAILURE_REASONS: frozenset[str] = frozenset(
    {
        "device_not_registered",
        "message_too_big",
        "rate_limited",
        "mismatch_sender_id",
        "invalid_credentials",
        UNKNOWN_REASON,
    }
)
"""The closed vocabulary a push failure is told in; `alerts.push_receipt_record` disables a token on the first."""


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


@dataclass(frozen=True)
class PushReceipt:
    ticket: str
    state: ReceiptState
    failure_reason: str | None = None


class PushReceipts(Protocol):
    """A gateway whose send answers with a ticket and whose delivery is learned later by asking for receipts."""

    async def receipts(self, tickets: Sequence[str]) -> list[PushReceipt]: ...


def failure_reason(code: object) -> str:
    return code if isinstance(code, str) and code in FAILURE_REASONS else UNKNOWN_REASON


def validate_tickets(tickets: Sequence[str]) -> list[str]:
    if isinstance(tickets, str) or not 1 <= len(tickets) <= MAX_RECEIPTS:
        raise PushPermanent("invalid_tickets", f"ask for 1 to {MAX_RECEIPTS} receipts at a time")
    if not all(provider_id_ok(t) for t in tickets):
        raise PushPermanent("invalid_tickets", f"each ticket: {PROVIDER_ID_RULE}")
    return list(dict.fromkeys(tickets))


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
