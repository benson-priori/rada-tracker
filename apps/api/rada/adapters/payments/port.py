import ipaddress
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit

from rada.adapters.errors import AdapterError, HealthResult, Indeterminate, Permanent, RequestMeta, Temporary
from rada.adapters.http import ErrorFamily
from rada.core.opday import NAIROBI

PaymentKind = Literal["paybill", "till", "unknown"]
StatusState = Literal["completed", "reversed", "pending", "failed", "unknown"]
STATUS_STATES: frozenset[str] = frozenset({"completed", "reversed", "pending", "failed", "unknown"})
AckKind = Literal["confirmation", "validation"]
IpNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


class PaymentError(AdapterError):
    code = "payment_error"


class PaymentTemporary(PaymentError, Temporary):
    code = "payment_temporary"


class PaymentPermanent(PaymentError, Permanent):
    code = "payment_permanent"


class PaymentIndeterminate(PaymentError, Indeterminate):
    code = "payment_indeterminate"


ERRORS = ErrorFamily(PaymentTemporary, PaymentPermanent, PaymentIndeterminate)


@dataclass(frozen=True)
class Registration:
    shortcode: str
    confirmation_url: str
    validation_url: str
    provider_ref: str | None
    accepted: bool


@dataclass(frozen=True)
class PaymentMessage:
    """A confirmation normalised into our own types.

    `raw` is the provider payload exactly as received, kept because the nightly reconciliation and the
    invariant job need the original to settle a dispute. It still holds the unmasked payer number next to
    the `msisdn_masked` field, so it belongs in the append-only inbox row and nowhere else: never log it,
    never serialise the whole message, and read `msisdn_masked` for anything a human or another service
    sees. It is excluded from `repr` so an accidental f-string cannot spill it.
    """

    trans_id: str
    amount_cents: int
    trans_time_utc: datetime
    shortcode: str
    account_ref: str
    msisdn_masked: str
    payer_name: str
    raw: Mapping[str, Any] = field(repr=False)
    kind: PaymentKind = "unknown"


@dataclass(frozen=True)
class PaymentStatus:
    trans_id: str
    state: StatusState
    amount_cents: int | None = None
    query_ref: str | None = None
    raw: Mapping[str, Any] | None = field(default=None, repr=False)


class PaymentSource(Protocol):
    name: str

    async def register(self, shortcode: str, confirmation_url: str, validation_url: str) -> Registration: ...

    def verify_origin(self, meta: RequestMeta) -> bool: ...

    def parse(self, raw: Mapping[str, Any]) -> PaymentMessage: ...

    def ack_payload(self, kind: AckKind, accept: bool = True, reason: str | None = None) -> dict[str, Any]: ...

    async def status(self, trans_id: str, shortcode: str) -> PaymentStatus: ...

    def parse_status_result(self, raw: Mapping[str, Any]) -> PaymentStatus: ...

    async def healthcheck(self) -> HealthResult: ...


PULL_SPAN = timedelta(hours=48)
"""The provider keeps a paybill's transactions for 48 hours, so one pull never asks for a longer window."""
MAX_PULL_OFFSET = 10_000_000


@dataclass(frozen=True)
class StatementLine:
    """One transaction on a paybill's statement, read on Rada's own authenticated call to the provider. It is the
    evidence that verifies a receipt, matched on `trans_id`, the shortcode pulled and `amount_cents`. `trx_at` is
    UTC. `kind` is the provider's transaction type, lowercased, or `unknown`. No phone number or name is kept."""

    trans_id: str
    amount_cents: int
    trx_at: datetime
    bill_ref: str
    kind: str


@dataclass(frozen=True)
class StatementPage:
    """One page of a pull. Ask again from `next_offset` until it is None, which follows the first empty page.
    No order is promised within or across pages, so a range counts as pulled only once every page is stored.
    `refused` counts the lines that could not be read: they are dropped rather than guessed at, and the caller
    reports the count, because a line that cannot be read cannot verify anything."""

    lines: tuple[StatementLine, ...]
    next_offset: int | None
    refused: int = 0


class StatementSource(Protocol):
    """A paybill's own transaction list, for the sources that can be asked for it (Daraja's Pull Transactions)."""

    name: str

    async def pull(self, shortcode: str, start: datetime, end: datetime, offset: int = 0) -> StatementPage: ...


def check_pull_window(start: object, end: object, offset: object) -> None:
    """Refuses a window that is not two aware instants, `start` before `end`, at most `PULL_SPAN` apart, or an
    offset outside 0..`MAX_PULL_OFFSET`; checked before any call."""
    if not (
        isinstance(start, datetime)
        and isinstance(end, datetime)
        and start.tzinfo is not None
        and end.tzinfo is not None
        and start < end
        and end - start <= PULL_SPAN
    ):
        raise PaymentPermanent("pull_window_invalid", "a pull needs aware start before end, at most 48 hours apart")
    if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= MAX_PULL_OFFSET:
        raise PaymentPermanent("pull_offset_invalid", f"the offset is a whole number from 0 to {MAX_PULL_OFFSET}")


_AMOUNT = re.compile(r"^\d{1,12}(\.\d{1,2})?$")
_TRANS_ID = re.compile(r"^[A-Z0-9]{6,32}$")
_SHORTCODE = re.compile(r"^\d{5,7}$")
_TRANS_TIME = re.compile(r"^\d{14}$")
_MSISDN = re.compile(r"^254\d{9}$")
_WS = re.compile(r"\s+")


def amount_to_cents(value: object, max_cents: int | None = None) -> int:
    if isinstance(value, bool) or value is None:
        raise PaymentPermanent("invalid_amount", "amount is missing or not a number")
    if isinstance(value, Decimal):
        text = format(value, "f")
    elif isinstance(value, float):
        text = repr(value)
    elif isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise PaymentPermanent("invalid_amount", f"amount has unsupported type {type(value).__name__}")
    if not _AMOUNT.match(text):
        raise PaymentPermanent("invalid_amount", "amount must be a positive decimal with at most two places")
    whole, _, frac = text.partition(".")
    cents = int(whole) * 100 + int((frac + "00")[:2])
    if cents <= 0:
        raise PaymentPermanent("invalid_amount", "amount must be greater than zero")
    if max_cents is not None and cents > max_cents:
        raise PaymentPermanent(
            "amount_out_of_range", "amount exceeds the configured maximum", detail={"amount_cents": cents}
        )
    return cents


def decode_json(body: bytes | str) -> dict[str, Any]:
    try:
        data = json.loads(body, parse_float=Decimal)
    except (ValueError, TypeError) as e:
        raise PaymentPermanent("bad_json", "payload is not valid JSON") from e
    if not isinstance(data, dict):
        raise PaymentPermanent("bad_json", "payload must be a JSON object")
    return data


def normalise_trans_id(value: object) -> str:
    text = str(value or "").strip().upper()
    if not _TRANS_ID.match(text):
        raise PaymentPermanent("invalid_trans_id", "transaction id must be 6 to 32 letters or digits")
    return text


def normalise_shortcode(value: object) -> str:
    text = str(value or "").strip()
    if not _SHORTCODE.match(text):
        raise PaymentPermanent("invalid_shortcode", "shortcode must be 5 to 7 digits")
    return text


def normalise_account_ref(value: object) -> str:
    return _WS.sub(" ", str(value or "").strip()).upper()


def normalise_name(*parts: object) -> str:
    return _WS.sub(" ", " ".join(str(p or "").strip() for p in parts)).strip()


def mask_msisdn(value: object) -> str:
    text = re.sub(r"[\s+\-]", "", str(value or ""))
    if not text:
        return ""
    if _MSISDN.match(text):
        return text[:6] + "***" + text[-3:]
    if text.isdigit():
        return "***" + text[-3:]
    return text[:8] + "..." if len(text) > 8 else text


def nairobi_compact_to_utc(value: object) -> datetime:
    text = str(value or "").strip()
    if not _TRANS_TIME.match(text):
        raise PaymentPermanent("invalid_trans_time", "transaction time must be YYYYMMDDHHMMSS")
    try:
        local = datetime.strptime(text, "%Y%m%d%H%M%S").replace(tzinfo=NAIROBI)
    except ValueError as e:
        raise PaymentPermanent("invalid_trans_time", "transaction time is not a real date") from e
    return local.astimezone(UTC)


def utc_to_nairobi_compact(at: datetime) -> str:
    if at.tzinfo is None:
        raise ValueError("aware datetime required")
    return at.astimezone(NAIROBI).strftime("%Y%m%d%H%M%S")


def normalise_state(state: object) -> StatusState:
    return state if state in STATUS_STATES else "unknown"  # type: ignore[return-value]


def validate_callback_url(url: str, forbidden_words: Iterable[str] = ()) -> str:
    parts = urlsplit(url or "")
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise PaymentPermanent("invalid_callback_url", "callback URLs must be https with a hostname and no credentials")
    lowered = url.lower()
    hit = [w for w in forbidden_words if w.lower() in lowered]
    if hit:
        raise PaymentPermanent(
            "invalid_callback_url",
            f"callback URL contains words the provider rejects: {', '.join(hit)}",
            detail={"words": hit},
        )
    return url


def parse_allowlist(csv: str | None, default: Iterable[str]) -> tuple[IpNetwork, ...]:
    items = [p.strip() for p in csv.split(",")] if csv else list(default)
    networks: list[IpNetwork] = []
    for item in items:
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError as e:
            raise PaymentPermanent("invalid_allowlist", f"not an IP or CIDR: {item!r}") from e
    return tuple(networks)


NARROWEST_PUBLIC_PREFIX = {4: 24, 6: 48}


def public_allowlist(networks: Iterable[IpNetwork]) -> tuple[IpNetwork, ...]:
    """A provider calls from a few public addresses. A private, loopback or wide network would pass every neighbour
    of the proxy, or the whole internet, as the provider."""
    kept = tuple(networks)
    for network in kept:
        if not network.is_global:
            raise PaymentPermanent("invalid_allowlist", f"not a public network: {network}")
        if network.prefixlen < NARROWEST_PUBLIC_PREFIX[network.version]:
            raise PaymentPermanent(
                "invalid_allowlist", f"wider than /{NARROWEST_PUBLIC_PREFIX[network.version]}: {network}"
            )
    return kept


def ip_allowed(client_ip: str, allowlist: Iterable[IpNetwork]) -> bool:
    try:
        address = ipaddress.ip_address((client_ip or "").strip())
    except ValueError:
        return False
    return any(address in network for network in allowlist)
