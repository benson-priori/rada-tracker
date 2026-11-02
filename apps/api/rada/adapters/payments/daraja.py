import hashlib
import hmac
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from rada.adapters import http
from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock
from rada.adapters.errors import AdapterConfigError, HealthResult, RequestMeta
from rada.adapters.payments.port import (
    ERRORS,
    AckKind,
    PaymentMessage,
    PaymentPermanent,
    PaymentStatus,
    PaymentTemporary,
    Registration,
    StatementLine,
    StatementPage,
    StatusState,
    amount_to_cents,
    check_pull_window,
    ip_allowed,
    mask_msisdn,
    nairobi_compact_to_utc,
    normalise_account_ref,
    normalise_name,
    normalise_shortcode,
    normalise_trans_id,
    parse_allowlist,
    public_allowlist,
    validate_callback_url,
)
from rada.core.opday import NAIROBI

Environment = Literal["sandbox", "production"]
HOSTS: dict[str, str] = {"sandbox": "https://sandbox.safaricom.co.ke", "production": "https://api.safaricom.co.ke"}
ALLOW = frozenset({"sandbox.safaricom.co.ke", "api.safaricom.co.ke"})
TOKEN_PATH = "/oauth/v1/generate"
REGISTER_PATH = "/mpesa/c2b/v1/registerurl"
STATUS_PATH = "/mpesa/transactionstatus/v1/query"
PULL_REGISTER_PATH = "/pulltransactions/v1/register"
PULL_QUERY_PATH = "/pulltransactions/v1/query"
TOKEN_REFRESH_MARGIN = 60.0

PULL_FOUND = "1000"
"""Pull's own codes: `1000` is transactions found, or a shortcode newly registered; `1001` is none found, or a
shortcode registered before."""
PULL_NONE = "1001"
READ_ERRORS = http.ErrorFamily(PaymentTemporary, PaymentPermanent, PaymentTemporary)
"""The pull query is a POST that changes nothing, so a lost answer is temporary: asking again is safe."""
BILL_REF_MAX = 40
PULL_LINE_SLACK = timedelta(days=1)
"""A line whose time lies more than this outside the range asked for is refused: it is not a line of that range,
and billing.statement_record refuses a whole page holding a time more than 7 days from now(). Pull's ranges end at
now and span at most 48 hours, so a refused line never costs the rest of its page."""
_PULL_KIND = re.compile(r"[a-z0-9 _-]{1,40}")
_NOMINATED_NUMBER = re.compile(r"254[17]\d{8}")

DEFAULT_IP_ALLOWLIST: tuple[str, ...] = (
    "196.201.214.200",
    "196.201.214.206",
    "196.201.213.114",
    "196.201.214.207",
    "196.201.214.208",
    "196.201.213.44",
    "196.201.212.127",
    "196.201.212.138",
    "196.201.212.129",
    "196.201.212.136",
    "196.201.212.74",
    "196.201.212.69",
)
FORBIDDEN_URL_WORDS: tuple[str, ...] = ("mpesa", "m-pesa", "safaricom", "exe", "cmd", "sql", "query")

CallbackDoor = Literal["c2b", "c2b_validate", "billing", "billing_validate", "status_result", "status_timeout", "pull"]
CALLBACK_PATHS: dict[CallbackDoor, str] = {
    "c2b": "/payments/c2b/{shortcode}/{secret}",
    "c2b_validate": "/payments/c2b/{shortcode}/{secret}/validate",
    "billing": "/payments/billing/{shortcode}/{secret}",
    "billing_validate": "/payments/billing/{shortcode}/{secret}/validate",
    "status_result": "/payments/status/result/{secret}",
    "status_timeout": "/payments/status/timeout/{secret}",
    "pull": "/payments/pull/{secret}",
}
"""The callback routes the API mounts and the URLs Safaricom is given, from one table."""

TRANSACTION_TYPES: dict[str, str] = {
    "pay bill": "paybill",
    "paybill": "paybill",
    "buy goods": "till",
    "buygoods": "till",
    "till": "till",
}
STATUS_RESULT_STATES: dict[str, StatusState] = {
    "completed": "completed",
    "reversed": "reversed",
    "pending": "pending",
    "initiated": "pending",
    "failed": "failed",
    "cancelled": "failed",
    "declined": "failed",
}
VALIDATION_REJECT_CODES: dict[str, str] = {
    "invalid_msisdn": "C2B00011",
    "invalid_account": "C2B00012",
    "invalid_amount": "C2B00013",
    "invalid_kyc": "C2B00014",
    "invalid_shortcode": "C2B00015",
}
VALIDATION_OTHER_CODE = "C2B00016"


def accepted_code(code: str) -> bool:
    """Daraja writes success as `0` in its docs and as `00000000` on the wire (sandbox, 2026-10-23)."""
    return bool(code) and set(code) == {"0"}


@dataclass(frozen=True)
class PullRegistration:
    """A shortcode registered for Pull Transactions. `already` is true when Safaricom answered that it was registered
    before, which is as good as a new registration: registering is a one-time step per shortcode."""

    shortcode: str
    provider_ref: str | None
    already: bool


class DarajaPaymentSource:
    name = "daraja"

    def __init__(
        self,
        consumer_key: str,
        consumer_secret: str,
        environment: Environment = "sandbox",
        *,
        ip_allowlist: Iterable[str] | None = None,
        initiator_name: str | None = None,
        security_credential: str | None = None,
        webhook_key: str | None = None,
        callback_base_url: str | None = None,
        max_amount_cents: int | None = 50_000_000,
        clock: Clock | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if environment not in HOSTS:
            raise AdapterConfigError("bad_environment", f"RADA_DARAJA_ENVIRONMENT must be one of {sorted(HOSTS)}")
        if not consumer_key or not consumer_secret:
            raise AdapterConfigError(
                "missing_setting", "RADA_DARAJA_CONSUMER_KEY and RADA_DARAJA_CONSUMER_SECRET are required"
            )
        self.environment = environment
        self._auth = (consumer_key, consumer_secret)
        self.allowlist = public_allowlist(
            parse_allowlist(None, ip_allowlist if ip_allowlist is not None else DEFAULT_IP_ALLOWLIST)
        )
        self.initiator_name = initiator_name
        self.security_credential = security_credential
        self._status_urls = _status_urls(callback_base(callback_base_url), webhook_key)
        self.max_amount_cents = max_amount_cents
        self.clock = clock or SystemClock()
        self.client = http.client(
            HOSTS[environment], ALLOW, headers={"Accept": "application/json"}, transport=transport
        )
        self._token: str | None = None
        self._token_expires_at = 0.0
        self.token_fetches = 0
        self.origin_rejected = 0
        self.unknown_states = 0
        self.pull_refused = 0

    async def aclose(self) -> None:
        await self.client.aclose()

    async def _bearer(self) -> str:
        if self._token and self.clock.monotonic() < self._token_expires_at - TOKEN_REFRESH_MARGIN:
            return self._token
        response = await http.request(
            self.client,
            "GET",
            TOKEN_PATH,
            params={"grant_type": "client_credentials"},
            auth=self._auth,
            errors=ERRORS,
            raise_for_status=False,
        )
        self.token_fetches += 1
        if response.status_code in (400, 401, 403):
            raise PaymentPermanent(
                "bad_credentials",
                "provider rejected the consumer key or secret",
                detail={"status": response.status_code},
            )
        http.check_status(response, ERRORS)
        payload = http.json_body(response, ERRORS)
        token = str(payload.get("access_token") or "") if isinstance(payload, Mapping) else ""
        if not token:
            raise PaymentPermanent("bad_token_response", "provider returned no access token")
        try:
            ttl = float(payload.get("expires_in", 3599))
        except (TypeError, ValueError):
            ttl = 3599.0
        self._token = token
        self._token_expires_at = self.clock.monotonic() + ttl
        return token

    async def _authed(
        self, method: str, path: str, body: Mapping[str, Any], errors: http.ErrorFamily = ERRORS
    ) -> Mapping[str, Any]:
        token = await self._bearer()
        response = await http.request(
            self.client,
            method,
            path,
            json=dict(body),
            headers={"Authorization": f"Bearer {token}"},
            errors=errors,
            raise_for_status=False,
        )
        if response.status_code == 401:
            self._token = None
            raise PaymentTemporary("token_rejected", "provider rejected the access token; it will be refreshed")
        if 400 <= response.status_code < 500:
            detail = _error_detail(response)
            raise PaymentPermanent("provider_rejected", f"provider answered {response.status_code}", detail=detail)
        http.check_status(response, errors)
        payload = http.json_body(response, errors)
        if not isinstance(payload, Mapping):
            raise PaymentPermanent("bad_provider_json", "provider response was not an object")
        return payload

    async def register(self, shortcode: str, confirmation_url: str, validation_url: str) -> Registration:
        shortcode = normalise_shortcode(shortcode)
        validate_callback_url(confirmation_url, FORBIDDEN_URL_WORDS)
        validate_callback_url(validation_url, FORBIDDEN_URL_WORDS)
        payload = await self._authed(
            "POST",
            REGISTER_PATH,
            {
                "ShortCode": shortcode,
                "ResponseType": "Completed",
                "ConfirmationURL": confirmation_url,
                "ValidationURL": validation_url,
            },
        )
        code = str(payload.get("ResponseCode", "")).strip()
        ref = payload.get("OriginatorCoversationID") or payload.get("OriginatorConversationID")
        if not accepted_code(code):
            raise PaymentPermanent(
                "register_rejected", "provider did not accept the URL registration", detail={"response_code": code}
            )
        return Registration(shortcode, confirmation_url, validation_url, str(ref) if ref else None, True)

    def verify_origin(self, meta: RequestMeta) -> bool:
        ok = ip_allowed(meta.client_ip, self.allowlist)
        if not ok:
            self.origin_rejected += 1
        return ok

    def parse(self, raw: Mapping[str, Any]) -> PaymentMessage:
        kind = TRANSACTION_TYPES.get(str(raw.get("TransactionType", "")).strip().lower(), "unknown")
        return PaymentMessage(
            trans_id=normalise_trans_id(raw.get("TransID")),
            amount_cents=amount_to_cents(raw.get("TransAmount"), self.max_amount_cents),
            trans_time_utc=nairobi_compact_to_utc(raw.get("TransTime")),
            shortcode=normalise_shortcode(raw.get("BusinessShortCode")),
            account_ref=normalise_account_ref(raw.get("BillRefNumber")),
            msisdn_masked=mask_msisdn(raw.get("MSISDN")),
            payer_name=normalise_name(raw.get("FirstName"), raw.get("MiddleName"), raw.get("LastName")),
            raw=dict(raw),
            kind=kind,  # type: ignore[arg-type]
        )

    def ack_payload(self, kind: AckKind, accept: bool = True, reason: str | None = None) -> dict[str, Any]:
        if kind == "confirmation":
            return {"ResultCode": 0, "ResultDesc": "Success"}
        if accept:
            return {"ResultCode": "0", "ResultDesc": "Accepted"}
        return {
            "ResultCode": VALIDATION_REJECT_CODES.get(reason or "", VALIDATION_OTHER_CODE),
            "ResultDesc": "Rejected",
        }

    async def status(self, trans_id: str, shortcode: str) -> PaymentStatus:
        trans_id = normalise_trans_id(trans_id)
        shortcode = normalise_shortcode(shortcode)
        if not (self.initiator_name and self.security_credential and self._status_urls):
            raise PaymentPermanent(
                "status_not_configured",
                "RADA_DARAJA_INITIATOR_NAME, RADA_DARAJA_SECURITY_CREDENTIAL, RADA_DARAJA_WEBHOOK_KEY "
                "and RADA_DARAJA_CALLBACK_BASE_URL are required for status queries",
            )
        result_url, timeout_url = self._status_urls
        payload = await self._authed(
            "POST",
            STATUS_PATH,
            {
                "Initiator": self.initiator_name,
                "SecurityCredential": self.security_credential,
                "CommandID": "TransactionStatusQuery",
                "TransactionID": trans_id,
                "PartyA": shortcode,
                "IdentifierType": "4",
                "ResultURL": result_url,
                "QueueTimeOutURL": timeout_url,
                "Remarks": "Rada reversal watch",
                "Occasion": "",
            },
        )
        if not accepted_code(str(payload.get("ResponseCode", "")).strip()):
            raise PaymentPermanent(
                "status_rejected",
                "provider did not accept the status query",
                detail={"response_code": payload.get("ResponseCode")},
            )
        ref = payload.get("ConversationID") or payload.get("OriginatorConversationID")
        return PaymentStatus(trans_id, "pending", None, str(ref) if ref else None, None)

    def parse_status_result(self, raw: Mapping[str, Any]) -> PaymentStatus:
        result = raw.get("Result") if isinstance(raw.get("Result"), Mapping) else raw
        params = _result_parameters(result)
        receipt = params.get("ReceiptNo") or result.get("TransactionID")
        try:
            trans_id = normalise_trans_id(receipt)
        except PaymentPermanent:
            raise PaymentPermanent("bad_status_result", "status result carries no transaction id") from None
        ref = result.get("ConversationID") or result.get("OriginatorConversationID")
        try:
            result_code = int(str(result.get("ResultCode", "")).strip())
        except ValueError:
            result_code = -1
        state: StatusState
        if result_code != 0:
            state = "unknown"
            self.unknown_states += 1
        else:
            key = str(params.get("TransactionStatus", "")).strip().lower()
            mapped = STATUS_RESULT_STATES.get(key)
            if mapped is None:
                self.unknown_states += 1
            state = mapped or "unknown"
        amount = params.get("Amount")
        amount_cents = None
        if amount not in (None, ""):
            try:
                amount_cents = amount_to_cents(amount, None)
            except PaymentPermanent:
                amount_cents = None
        return PaymentStatus(trans_id, state, amount_cents, str(ref) if ref else None, dict(raw))

    async def pull_register(self, shortcode: str, nominated_number: str, callback_url: str) -> PullRegistration:
        """Registers a shortcode for Pull Transactions, once. `nominated_number` is the organisation's own Safaricom
        number as registered in the M-Pesa portal; production also needs Safaricom's approval."""
        shortcode = normalise_shortcode(shortcode)
        number = _nominated_number(nominated_number)
        validate_callback_url(callback_url, FORBIDDEN_URL_WORDS)
        payload = await self._authed(
            "POST",
            PULL_REGISTER_PATH,
            {"ShortCode": shortcode, "RequestType": "Pull", "NominatedNumber": number, "CallBackURL": callback_url},
        )
        status = str(payload.get("ResponseStatus", payload.get("Response Status", ""))).strip()
        if status not in (PULL_FOUND, PULL_NONE):
            raise PaymentPermanent(
                "pull_register_rejected",
                "provider did not register the shortcode for pulls",
                detail={"response_status": status[:20]},
            )
        ref = payload.get("ResponseRefID")
        return PullRegistration(shortcode, str(ref) if ref else None, status == PULL_NONE)

    async def pull(self, shortcode: str, start: datetime, end: datetime, offset: int = 0) -> StatementPage:
        """One page of the paybill's transactions from `start` to `end`, from row `offset`. The times go out as
        Nairobi wall-clock time, as Safaricom works in it."""
        shortcode = normalise_shortcode(shortcode)
        check_pull_window(start, end, offset)
        payload = await self._authed(
            "POST",
            PULL_QUERY_PATH,
            {
                "ShortCode": shortcode,
                "StartDate": _pull_time(start),
                "EndDate": _pull_time(end),
                "OffSetValue": str(offset),
            },
            READ_ERRORS,
        )
        code = str(payload.get("ResponseCode", "")).strip()
        if code == PULL_NONE:
            return StatementPage((), None)
        if code != PULL_FOUND:
            raise PaymentPermanent(
                "pull_rejected", "provider did not answer the pull", detail={"response_code": code[:20]}
            )
        rows = _pull_rows(payload.get("Response"))
        lines = [
            line
            for line in map(_statement_line, rows)
            if line is not None and start - PULL_LINE_SLACK <= line.trx_at <= end + PULL_LINE_SLACK
        ]
        refused = len(rows) - len(lines)
        self.pull_refused += refused
        return StatementPage(tuple(lines), offset + len(rows) if rows else None, refused)

    async def healthcheck(self) -> HealthResult:
        started = time.monotonic()
        try:
            self._token = None
            await self._bearer()
        except (PaymentTemporary, PaymentPermanent) as e:
            return HealthResult(False, self.name, f"{e.code}: {e}", int((time.monotonic() - started) * 1000))
        ttl = int(self._token_expires_at - self.clock.monotonic())
        return HealthResult(True, self.name, f"token ok, expires in {ttl}s", int((time.monotonic() - started) * 1000))


def _error_detail(response: httpx.Response) -> dict[str, Any]:
    detail: dict[str, Any] = {"status": response.status_code}
    try:
        body = response.json()
    except ValueError:
        return detail
    if isinstance(body, Mapping):
        for key in ("errorCode", "requestId"):
            if key in body:
                detail[key] = str(body[key])
    return detail


def _nominated_number(value: object) -> str:
    """The organisation's Safaricom number in the 254 form the parameter table names; 07... and 01... are accepted."""
    text = re.sub(r"[\s+\-]", "", str(value or ""))
    if len(text) == 10 and text.startswith("0"):
        text = "254" + text[1:]
    if not _NOMINATED_NUMBER.fullmatch(text):
        raise PaymentPermanent("invalid_nominated_number", "the nominated number must be a Kenyan mobile number")
    return text


def _pull_time(at: datetime) -> str:
    return at.astimezone(NAIROBI).strftime("%Y-%m-%d %H:%M:%S")


def _pull_rows(value: object) -> list[object]:
    """The documented `Response` is a list holding one list of transactions; a flat list is read the same way."""
    if not isinstance(value, list):
        raise PaymentPermanent("bad_pull_response", "pull response carries no transaction list")
    rows: list[object] = []
    for item in value:
        rows.extend(item if isinstance(item, list) else [item])
    return rows


def _statement_line(row: object) -> StatementLine | None:
    if not isinstance(row, Mapping):
        return None
    try:
        trans_id = normalise_trans_id(row.get("transactionId"))
        amount_cents = amount_to_cents(row.get("amount"))
        trx_at = _pull_trx_at(row.get("trxDate"))
    except PaymentPermanent:
        return None
    kind = str(row.get("transactiontype") or "").strip().lower()
    bill_ref = normalise_account_ref(row.get("billreference"))[:BILL_REF_MAX]
    return StatementLine(trans_id, amount_cents, trx_at, bill_ref, kind if _PULL_KIND.fullmatch(kind) else "unknown")


def _pull_trx_at(value: object) -> datetime:
    """ISO 8601 with a time. The documented sample is UTC (`2020-08-05T10:13:00Z`); a time with no offset is read as
    Nairobi's, as everything else M-Pesa sends."""
    text = str(value or "").strip()
    try:
        at = datetime.fromisoformat(text) if 16 <= len(text) <= 40 else None
    except ValueError:
        at = None
    if at is None:
        raise PaymentPermanent("invalid_trans_time", "trxDate must be an ISO 8601 date and time")
    return (at if at.tzinfo else at.replace(tzinfo=NAIROBI)).astimezone(UTC)


def _result_parameters(result: Mapping[str, Any]) -> dict[str, Any]:
    container = result.get("ResultParameters")
    items = container.get("ResultParameter") if isinstance(container, Mapping) else None
    params: dict[str, Any] = {}
    if isinstance(items, Mapping):
        items = [items]
    for item in items or []:
        if isinstance(item, Mapping) and "Key" in item:
            params[str(item["Key"])] = item.get("Value")
    return params


def c2b_path_secret(key: str | None, shortcode: str) -> str:
    """The C2B callbacks' path secret for one shortcode (as `normalise_shortcode` gives it), so a new till needs no
    env edit. Empty when no key is set, which the webhook guard refuses."""
    return _path_secret(key, f"c2b:{shortcode}")


def billing_path_secret(key: str | None, shortcode: str) -> str:
    """Rada's own paybill's confirmation path secret: its own purpose, so a tenant shortcode's C2B secret never
    opens the billing door."""
    return _path_secret(key, f"billing:{shortcode}")


def pull_path_secret(key: str | None) -> str:
    return _path_secret(key, "pull")


def status_path_secret(key: str | None, door: Literal["result", "timeout"]) -> str:
    """Each status query hands Safaricom both URLs, so their secrets are derived too and no setting holds one."""
    return _path_secret(key, f"status:{door}")


def callback_base(url: str | None) -> str | None:
    """`RADA_DARAJA_CALLBACK_BASE_URL` as the callback URLs start: https, a host, no credentials, query or fragment,
    and none of the words Safaricom refuses. A bad one stops start-up rather than the first status query."""
    if not url:
        return None
    parts = urlsplit(url)
    try:
        validate_callback_url(url, FORBIDDEN_URL_WORDS)
        if parts.query or parts.fragment:
            raise PaymentPermanent("invalid_callback_url", "callback base URLs take no query or fragment")
    except PaymentPermanent as e:
        raise AdapterConfigError("bad_callback_base_url", f"RADA_DARAJA_CALLBACK_BASE_URL: {e}") from None
    return url.rstrip("/")


def callback_url(base: str, door: CallbackDoor, secret: str, shortcode: str = "") -> str:
    if not secret:
        raise PaymentPermanent("callback_not_configured", "RADA_DARAJA_WEBHOOK_KEY is not set")
    path = CALLBACK_PATHS[door].format(shortcode=shortcode, secret=secret)
    return validate_callback_url(base + path, FORBIDDEN_URL_WORDS)


def callback_urls(base: str, key: str, c2b: Iterable[str] = (), billing: Iterable[str] = ()) -> list[tuple[str, str]]:
    """Every callback URL Safaricom is given, labelled, for the registering host to print. Each carries its path
    secret, so never log the result."""
    urls = [
        ("status result", callback_url(base, "status_result", status_path_secret(key, "result"))),
        ("status timeout", callback_url(base, "status_timeout", status_path_secret(key, "timeout"))),
        ("pull", callback_url(base, "pull", pull_path_secret(key))),
    ]
    for shortcode in map(normalise_shortcode, c2b):
        urls += _shortcode_urls(base, "c2b", c2b_path_secret(key, shortcode), shortcode)
    for shortcode in map(normalise_shortcode, billing):
        urls += _shortcode_urls(base, "billing", billing_path_secret(key, shortcode), shortcode)
    return urls


def _shortcode_urls(base: str, door: Literal["c2b", "billing"], secret: str, shortcode: str) -> list[tuple[str, str]]:
    validate: CallbackDoor = "c2b_validate" if door == "c2b" else "billing_validate"
    return [
        (f"{door} {shortcode} confirmation", callback_url(base, door, secret, shortcode)),
        (f"{door} {shortcode} validation", callback_url(base, validate, secret, shortcode)),
    ]


def _status_urls(base: str | None, key: str | None) -> tuple[str, str] | None:
    result, timeout = status_path_secret(key, "result"), status_path_secret(key, "timeout")
    if not (base and result):
        return None
    return callback_url(base, "status_result", result), callback_url(base, "status_timeout", timeout)


def _path_secret(key: str | None, purpose: str) -> str:
    """Hex, so a derived secret never holds a word `validate_callback_url` refuses. Never log the result."""
    raw = (key or "").strip()
    if not raw:
        return ""
    return hmac.new(raw.encode(), purpose.encode(), hashlib.sha256).hexdigest()
