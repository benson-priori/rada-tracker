import math
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal, Protocol, TypeGuard

from rada.adapters.errors import AdapterError, HealthResult, Indeterminate, Permanent, RequestMeta, Temporary
from rada.adapters.http import ErrorFamily
from rada.adapters.validation import IDEMPOTENCY_KEY_RULE, idempotency_key_ok

DeliveryState = Literal["delivered", "failed", "unknown"]
DELIVERY_STATES: frozenset[str] = frozenset({"delivered", "failed", "unknown"})

PROVIDER_ID = re.compile(r"[A-Za-z0-9_.:-]{1,100}")
PROVIDER_ID_RULE = "provider id must be 1 to 100 characters of [A-Za-z0-9_.:-]"
PROVIDER_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
PROVIDER_NAME_RULE = "a gateway's name must be a lower-case letter, then at most 31 of [a-z0-9_]"
"""A gateway's `name` keys its message ids in the database, so delivery reports find the notification."""

UNKNOWN_REASON = "unknown_reason"
FAILURE_REASONS: frozenset[str] = frozenset(
    {
        "blacklisted",
        "insufficient_credit",
        "user_inactive",
        "account_suspended",
        "not_network_subscriber",
        "not_subscribed_to_product",
        "user_does_not_exist",
        "delivery_failure",
        "invalid_link_id",
        UNKNOWN_REASON,
    }
)


class SmsError(AdapterError):
    code = "sms_error"


class SmsTemporary(SmsError, Temporary):
    code = "sms_temporary"


class SmsPermanent(SmsError, Permanent):
    code = "sms_permanent"


class SmsIndeterminate(SmsError, Indeterminate):
    code = "sms_indeterminate"


ERRORS = ErrorFamily(SmsTemporary, SmsPermanent, SmsIndeterminate)


@dataclass(frozen=True)
class SmsResult:
    provider_id: str
    accepted: bool
    cost_cents: int | None
    segments: int


@dataclass(frozen=True)
class DeliveryReport:
    provider_id: str
    state: DeliveryState
    cost_cents: int | None = None
    failure_reason: str | None = None


class SmsGateway(Protocol):
    name: str

    async def send(self, to_e164: str, body: str, idempotency_key: str) -> SmsResult: ...

    def parse_delivery_report(self, payload: Mapping[str, Any]) -> DeliveryReport: ...

    def verify_origin(self, meta: RequestMeta) -> bool: ...

    async def healthcheck(self) -> HealthResult: ...

    async def aclose(self) -> None: ...


_KENYAN_MOBILE = re.compile(r"^(?:\+?254|0)?([17]\d{8})$")
_COST = re.compile(r"^\s*([A-Z]{3})\s+(\d+(?:\.\d+)?)\s*$")

GSM7_BASIC = frozenset(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM7_EXTENSION = frozenset("^{}\\[~]|€")
GSM7_SINGLE, GSM7_CONCAT = 160, 153
UCS2_SINGLE, UCS2_CONCAT = 70, 67


def validate_msisdn(raw: str) -> str:
    digits = re.sub(r"[\s\-().]", "", raw or "")
    m = _KENYAN_MOBILE.match(digits)
    if not m:
        raise SmsPermanent("invalid_msisdn", "destination must be a Kenyan mobile number in E.164 form")
    return "+254" + m.group(1)


def validate_idempotency_key(key: str) -> str:
    if not idempotency_key_ok(key):
        raise SmsPermanent("invalid_idempotency_key", IDEMPOTENCY_KEY_RULE)
    return key


def gsm7_units(body: str) -> int | None:
    units = 0
    for ch in body:
        if ch in GSM7_BASIC:
            units += 1
        elif ch in GSM7_EXTENSION:
            units += 2
        else:
            return None
    return units


def segments(body: str) -> int:
    units = gsm7_units(body)
    if units is not None:
        return 1 if units <= GSM7_SINGLE else math.ceil(units / GSM7_CONCAT)
    code_units = sum(2 if ord(ch) > 0xFFFF else 1 for ch in body)
    return 1 if code_units <= UCS2_SINGLE else math.ceil(code_units / UCS2_CONCAT)


def validate_body(body: str, max_segments: int = 3) -> str:
    if not isinstance(body, str) or not body.strip():
        raise SmsPermanent("empty_body", "SMS body is empty")
    for ch in body:
        if ch != "\n" and unicodedata.category(ch) in ("Cc", "Cf"):
            raise SmsPermanent("control_characters", "SMS body contains control characters")
    n = segments(body)
    if n > max_segments:
        raise SmsPermanent(
            "too_many_segments", f"SMS body needs {n} segments, the limit is {max_segments}", detail={"segments": n}
        )
    return body


def parse_cost_cents(text: object, currency: str = "KES") -> int | None:
    m = _COST.match(str(text or ""))
    if not m or m.group(1) != currency:
        return None
    try:
        return int((Decimal(m.group(2)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return None


def normalise_state(state: object) -> DeliveryState:
    return state if state in DELIVERY_STATES else "unknown"  # type: ignore[return-value]


def provider_id_ok(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and PROVIDER_ID.fullmatch(value) is not None


def provider_name_ok(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and PROVIDER_NAME.fullmatch(value) is not None


def failure_reason(state: DeliveryState, code: object) -> str | None:
    if state != "failed" or not code:
        return None
    return code if isinstance(code, str) and code in FAILURE_REASONS else UNKNOWN_REASON
