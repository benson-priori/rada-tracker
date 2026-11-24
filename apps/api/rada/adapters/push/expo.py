import json
import re
import time
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from rada.adapters import http
from rada.adapters.errors import HealthResult
from rada.adapters.push.port import (
    ERRORS,
    UNKNOWN_REASON,
    PushError,
    PushIndeterminate,
    PushPermanent,
    PushReceipt,
    PushResult,
    PushTemporary,
    failure_reason,
    validate_body,
    validate_data,
    validate_idempotency_key,
    validate_tickets,
    validate_title,
    validate_token,
)
from rada.adapters.sms.port import provider_id_ok

BASE_URL = "https://exp.host"
ALLOW = frozenset({"exp.host"})
SEND_PATH = "/--/api/v2/push/send"
RECEIPTS_PATH = "/--/api/v2/push/getReceipts"
DEADLINE = 10.0
MAX_MESSAGE_BYTES = 4096
PROBE_TICKET = "00000000-0000-0000-0000-000000000000"

EXPO_TOKEN = re.compile(r"Expo(?:nent)?PushToken\[[A-Za-z0-9_-]{1,64}\]")
"""The grammar `identity.push_token_set` stores, so a token the database holds is one Expo takes."""

TICKET_ERRORS: dict[str, tuple[type[PushError], str]] = {
    "DeviceNotRegistered": (PushPermanent, "device_not_registered"),
    "MessageTooBig": (PushPermanent, "message_too_big"),
    "MessageRateExceeded": (PushTemporary, "rate_limited"),
    "MismatchSenderId": (PushPermanent, "mismatch_sender_id"),
    "InvalidCredentials": (PushPermanent, "invalid_credentials"),
}
REASONS: dict[str, str] = {error: reason for error, (_, reason) in TICKET_ERRORS.items()}


def _error_code(answer: Mapping[str, Any]) -> str | None:
    details = answer.get("details")
    code = details.get("error") if isinstance(details, Mapping) else None
    return code[:64] if isinstance(code, str) and code else None


class ExpoPush:
    """Expo's push service: a send answers with a ticket, and the receipt for it says later whether it arrived.

    Expo keeps no idempotency key, so a send whose answer is lost is `PushIndeterminate` and never resent.
    """

    name = "expo"

    def __init__(self, access_token: str | None = None, transport: httpx.AsyncBaseTransport | None = None):
        headers = {"Accept": "application/json"}
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        self.unknown_states = 0
        self.unknown_reasons = 0
        self.client = http.client(BASE_URL, ALLOW, headers=headers, transport=transport)

    async def aclose(self) -> None:
        await self.client.aclose()

    async def send(
        self, device_token: str, title: str, body: str, data: Mapping[str, str], idempotency_key: str
    ) -> PushResult:
        token = validate_token(device_token)
        message: dict[str, Any] = {
            "to": token,
            "title": validate_title(title),
            "body": validate_body(body),
            "sound": "default",
            "priority": "high",
        }
        payload = validate_data(data)
        if payload:
            message["data"] = payload
        validate_idempotency_key(idempotency_key)
        if not EXPO_TOKEN.fullmatch(token):
            raise PushPermanent("invalid_device_token", "device token is not an Expo push token")
        if len(json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode()) > MAX_MESSAGE_BYTES:
            raise PushPermanent("message_too_big", f"push message exceeds {MAX_MESSAGE_BYTES} bytes")
        return self._ticket(await self._post(SEND_PATH, [message]))

    def _ticket(self, answer: Any) -> PushResult:
        tickets = answer.get("data") if isinstance(answer, Mapping) else None
        if tickets is None and isinstance(answer, Mapping) and answer.get("errors"):
            raise PushPermanent("request_rejected", "expo refused the request")
        if not isinstance(tickets, list) or len(tickets) != 1 or not isinstance(tickets[0], Mapping):
            raise PushIndeterminate("unknown_provider_answer", "expo answered without exactly one ticket")
        ticket = tickets[0]
        status = ticket.get("status")
        if status == "ok":
            ticket_id = ticket.get("id")
            return PushResult(ticket_id if provider_id_ok(ticket_id) else "", True)
        if status == "error":
            code = _error_code(ticket)
            cls, reason = TICKET_ERRORS.get(code or "", (PushPermanent, UNKNOWN_REASON))
            raise cls(reason, f"expo refused the push: {code or 'no error code'}", detail={"error": code})
        raise PushIndeterminate("unknown_provider_status", "expo answered a ticket with an unknown status")

    async def receipts(self, tickets: Sequence[str]) -> list[PushReceipt]:
        ids = validate_tickets(tickets)
        answer = await self._post(RECEIPTS_PATH, {"ids": ids})
        data = answer.get("data") if isinstance(answer, Mapping) else None
        if not isinstance(data, Mapping):
            raise PushTemporary("unknown_provider_answer", "expo answered receipts without data")
        return [self._receipt(t, data[t]) for t in ids if isinstance(data.get(t), Mapping)]

    def _receipt(self, ticket: str, receipt: Mapping[str, Any]) -> PushReceipt:
        status = receipt.get("status")
        if status == "ok":
            return PushReceipt(ticket, "delivered")
        if status == "error":
            reason = failure_reason(REASONS.get(_error_code(receipt) or ""))
            if reason == UNKNOWN_REASON:
                self.unknown_reasons += 1
            return PushReceipt(ticket, "failed", reason)
        self.unknown_states += 1
        return PushReceipt(ticket, "unknown")

    async def _post(self, path: str, body: Any) -> Any:
        response = await http.request(
            self.client, "POST", path, json=body, errors=ERRORS, raise_for_status=False, deadline=DEADLINE
        )
        if response.status_code in (401, 403):
            raise PushPermanent(
                "invalid_credentials",
                f"expo answered {response.status_code}",
                detail={"status": response.status_code},
            )
        http.check_status(response, ERRORS)
        return http.json_body(response, ERRORS)

    async def healthcheck(self) -> HealthResult:
        started = time.monotonic()
        try:
            await self._post(RECEIPTS_PATH, {"ids": [PROBE_TICKET]})
        except PushError as e:
            return HealthResult(False, self.name, f"{e.code}: {e}", int((time.monotonic() - started) * 1000))
        return HealthResult(True, self.name, "receipts endpoint answered", int((time.monotonic() - started) * 1000))
