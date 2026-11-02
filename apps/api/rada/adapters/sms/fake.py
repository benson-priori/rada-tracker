import hmac
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from rada.adapters.errors import HealthResult, RequestMeta
from rada.adapters.sms.port import (
    PROVIDER_ID_RULE,
    DeliveryReport,
    DeliveryState,
    SmsIndeterminate,
    SmsPermanent,
    SmsResult,
    SmsTemporary,
    failure_reason,
    normalise_state,
    provider_id_ok,
    segments,
    validate_body,
    validate_idempotency_key,
    validate_msisdn,
)

FailureKind = Literal["temporary", "permanent", "indeterminate"]
_FAILURES = {"temporary": SmsTemporary, "permanent": SmsPermanent, "indeterminate": SmsIndeterminate}
_DEFAULT_CODES = {"temporary": "provider_unavailable", "permanent": "rejected", "indeterminate": "response_lost"}


@dataclass(frozen=True)
class FakeSend:
    to: str
    body: str
    idempotency_key: str
    result: SmsResult


class FakeSmsGateway:
    """Message ids carry a token of this instance, because the database keeps them unique per provider and a
    restarted process would otherwise issue `fake-...-000001` again."""

    name = "fake"
    billable = False

    def __init__(self, unit_cost_cents: int = 80, max_segments: int = 3, webhook_secret: str | None = None):
        self.unit_cost_cents = unit_cost_cents
        self.max_segments = max_segments
        self.webhook_secret = webhook_secret
        self.sent: list[FakeSend] = []
        self.healthy = True
        self.closed = False
        self.resends_after_indeterminate = 0
        self.states: dict[str, DeliveryState] = {}
        self._by_key: dict[str, FakeSend] = {}
        self._maybe_sent: set[str] = set()
        self._failures: list[tuple[FailureKind, str]] = []
        self._run = secrets.token_hex(4)
        self._seq = 0

    def fail_next(self, kind: FailureKind, times: int = 1, code: str | None = None) -> None:
        self._failures.extend([(kind, code or _DEFAULT_CODES[kind])] * times)

    async def send(self, to_e164: str, body: str, idempotency_key: str) -> SmsResult:
        to = validate_msisdn(to_e164)
        body = validate_body(body, self.max_segments)
        key = validate_idempotency_key(idempotency_key)
        prior = self._by_key.get(key)
        if prior is not None:
            if (prior.to, prior.body) != (to, body):
                raise SmsPermanent("idempotency_key_reused", "idempotency key was used for a different message")
            return prior.result
        if self._failures:
            kind, code = self._failures.pop(0)
            if kind == "indeterminate":
                self._maybe_sent.add(key)
                self._record(to, body, key)
            raise _FAILURES[kind](code, f"fake {kind} failure")
        if key in self._maybe_sent:
            self.resends_after_indeterminate += 1
        record = self._record(to, body, key)
        self._by_key[key] = record
        return record.result

    def _record(self, to: str, body: str, key: str) -> FakeSend:
        self._seq += 1
        provider_id = f"fake-{self._run}-{self._seq:06d}"
        n = segments(body)
        record = FakeSend(to, body, key, SmsResult(provider_id, True, n * self.unit_cost_cents, n))
        self.sent.append(record)
        return record

    def deliver(self, provider_id: str, state: str = "delivered", failure_reason: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"provider_id": provider_id, "state": state}
        if failure_reason:
            payload["failure_reason"] = failure_reason
        return payload

    def parse_delivery_report(self, payload: Mapping[str, Any]) -> DeliveryReport:
        provider_id = payload.get("provider_id")
        if not provider_id_ok(provider_id):
            raise SmsPermanent("bad_delivery_report", PROVIDER_ID_RULE)
        state = normalise_state(payload.get("state"))
        self.states[provider_id] = state
        return DeliveryReport(provider_id, state, None, failure_reason(state, payload.get("failure_reason")))

    def verify_origin(self, meta: RequestMeta) -> bool:
        if self.webhook_secret is None or not meta.path_secret:
            return False
        return hmac.compare_digest(meta.path_secret.encode(), self.webhook_secret.encode())

    async def healthcheck(self) -> HealthResult:
        return HealthResult(self.healthy, self.name, "" if self.healthy else "forced unhealthy", 0)

    async def aclose(self) -> None:
        self.closed = True
