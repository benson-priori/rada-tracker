import hmac
import time
from collections.abc import Mapping
from typing import Any, Literal

import httpx

from rada.adapters import http
from rada.adapters.errors import HealthResult, RequestMeta
from rada.adapters.sms.port import (
    ERRORS,
    PROVIDER_ID_RULE,
    UNKNOWN_REASON,
    DeliveryReport,
    DeliveryState,
    SmsIndeterminate,
    SmsPermanent,
    SmsResult,
    SmsTemporary,
    failure_reason,
    parse_cost_cents,
    provider_id_ok,
    segments,
    validate_body,
    validate_idempotency_key,
    validate_msisdn,
)

Environment = Literal["sandbox", "production"]
HOSTS: dict[str, str] = {
    "sandbox": "https://api.sandbox.africastalking.com",
    "production": "https://api.africastalking.com",
}
ALLOW = frozenset({"api.sandbox.africastalking.com", "api.africastalking.com"})
SEND_PATH = "/version1/messaging"
USER_PATH = "/version1/user"

ACCEPTED_CODES = frozenset({100, 101, 102})
TEMPORARY_CODES: dict[int, tuple[str, float | None]] = {
    401: ("risk_hold", None),
    405: ("insufficient_balance", 3600.0),
    407: ("could_not_route", None),
    500: ("provider_internal_error", None),
    501: ("gateway_error", None),
}
PERMANENT_CODES: dict[int, str] = {
    402: "invalid_sender_id",
    403: "invalid_msisdn",
    404: "unsupported_number_type",
    406: "blacklisted",
    409: "do_not_disturb",
    502: "rejected_by_gateway",
}
REPORT_STATES: dict[str, DeliveryState] = {
    "Success": "delivered",
    "Failed": "failed",
    "Rejected": "failed",
    "Sent": "unknown",
    "Submitted": "unknown",
    "Buffered": "unknown",
}
FAILURE_REASONS: dict[str, str] = {
    "UserInBlackList": "blacklisted",
    "InsufficientCredit": "insufficient_credit",
    "UserIsInactive": "user_inactive",
    "UserAccountSuspended": "account_suspended",
    "NotNetworkSubscriber": "not_network_subscriber",
    "UserNotSubscribedToProduct": "not_subscribed_to_product",
    "UserDoesNotExist": "user_does_not_exist",
    "DeliveryFailure": "delivery_failure",
    "InvalidLinkId": "invalid_link_id",
}
NO_ID = "None"


def message_id(raw: object) -> str | None:
    if provider_id_ok(raw) and raw != NO_ID:
        return raw
    return None


def reason_code(raw: object) -> object:
    if isinstance(raw, str) and raw:
        return FAILURE_REASONS.get(raw, UNKNOWN_REASON)
    return raw


class AfricasTalkingSms:
    name = "africastalking"

    def __init__(
        self,
        username: str,
        api_key: str,
        environment: Environment = "sandbox",
        sender_id: str | None = None,
        webhook_secret: str | None = None,
        max_segments: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if environment not in HOSTS:
            raise http.AdapterConfigError("bad_environment", f"RADA_AT_ENVIRONMENT must be one of {sorted(HOSTS)}")
        self.username = username
        self.environment = environment
        self.billable = environment == "production"
        self.sender_id = sender_id
        self.webhook_secret = webhook_secret
        self.max_segments = max_segments
        self.unknown_states = 0
        self.unknown_reasons = 0
        self.client = http.client(
            HOSTS[environment], ALLOW, headers={"apiKey": api_key, "Accept": "application/json"}, transport=transport
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    async def send(self, to_e164: str, body: str, idempotency_key: str) -> SmsResult:
        to = validate_msisdn(to_e164)
        body = validate_body(body, self.max_segments)
        validate_idempotency_key(idempotency_key)
        form = {"username": self.username, "to": to, "message": body}
        if self.sender_id:
            form["from"] = self.sender_id
        response = await http.request(self.client, "POST", SEND_PATH, data=form, errors=ERRORS)
        payload = http.json_body(response, ERRORS)
        data = payload.get("SMSMessageData") if isinstance(payload, Mapping) else None
        recipients = data.get("Recipients") if isinstance(data, Mapping) else None
        if not recipients:
            message = str(data.get("Message", "")) if isinstance(data, Mapping) else ""
            if "insufficient" in message.lower():
                raise SmsTemporary("insufficient_balance", "provider reports insufficient balance", retry_after=3600.0)
            raise SmsPermanent("no_recipients", "provider accepted no recipient for the message")
        return self._result(recipients[0], segments(body))

    def _result(self, recipient: Mapping[str, Any], n_segments: int) -> SmsResult:
        try:
            code = int(recipient.get("statusCode", -1))
        except (TypeError, ValueError):
            code = -1
        cost = parse_cost_cents(recipient.get("cost"))
        if code in ACCEPTED_CODES:
            return SmsResult(message_id(recipient.get("messageId")) or "", True, cost, n_segments)
        if code in TEMPORARY_CODES:
            reason, retry_after = TEMPORARY_CODES[code]
            raise SmsTemporary(reason, f"provider status {code}", retry_after=retry_after, detail={"status_code": code})
        if code in PERMANENT_CODES:
            raise SmsPermanent(PERMANENT_CODES[code], f"provider status {code}", detail={"status_code": code})
        raw = recipient.get("statusCode")
        raise SmsIndeterminate(
            "unknown_provider_status", f"provider status {raw!r} is not known", detail={"status_code": raw}
        )

    def parse_delivery_report(self, payload: Mapping[str, Any]) -> DeliveryReport:
        provider_id = message_id(payload.get("id"))
        if provider_id is None:
            raise SmsPermanent("bad_delivery_report", f"delivery report has no usable message id: {PROVIDER_ID_RULE}")
        status = payload.get("status")
        state = REPORT_STATES.get(status) if isinstance(status, str) else None
        if state is None:
            self.unknown_states += 1
            state = "unknown"
        reason = failure_reason(state, reason_code(payload.get("failureReason")))
        if reason == UNKNOWN_REASON:
            self.unknown_reasons += 1
        return DeliveryReport(provider_id, state, None, reason)

    def verify_origin(self, meta: RequestMeta) -> bool:
        if not self.webhook_secret or not meta.path_secret:
            return False
        return hmac.compare_digest(meta.path_secret.encode(), self.webhook_secret.encode())

    async def healthcheck(self) -> HealthResult:
        started = time.monotonic()
        try:
            response = await http.request(
                self.client, "GET", USER_PATH, params={"username": self.username}, errors=ERRORS
            )
            payload = http.json_body(response, ERRORS)
        except (SmsTemporary, SmsPermanent, SmsIndeterminate) as e:
            return HealthResult(False, self.name, f"{e.code}: {e}", int((time.monotonic() - started) * 1000))
        user = payload.get("UserData") if isinstance(payload, Mapping) else None
        balance = str(user.get("balance", "")) if isinstance(user, Mapping) else ""
        detail = f"balance {balance}" if balance else "no balance in response"
        return HealthResult(bool(balance), self.name, detail, int((time.monotonic() - started) * 1000))
