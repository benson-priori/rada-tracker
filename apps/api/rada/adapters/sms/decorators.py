import logging
from collections.abc import Mapping
from typing import Any

from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock
from rada.adapters.errors import AdapterConfigError, HealthResult, RequestMeta
from rada.adapters.retry import RetryPolicy, retrying
from rada.adapters.sms.meter import CostMeter, Outcome, Purpose
from rada.adapters.sms.port import (
    DeliveryReport,
    SmsError,
    SmsGateway,
    SmsIndeterminate,
    SmsPermanent,
    SmsResult,
    SmsTemporary,
    segments,
)

log = logging.getLogger("rada.adapters.sms")
COST_ANOMALY_FACTOR = 3


class _Delegating:
    def __init__(self, inner: SmsGateway):
        self.inner = inner
        self.name = inner.name

    def parse_delivery_report(self, payload: Mapping[str, Any]) -> DeliveryReport:
        return self.inner.parse_delivery_report(payload)

    def verify_origin(self, meta: RequestMeta) -> bool:
        return self.inner.verify_origin(meta)

    async def healthcheck(self) -> HealthResult:
        return await self.inner.healthcheck()

    async def aclose(self) -> None:
        await self.inner.aclose()


class HealthOnlySms(_Delegating):
    """What `radactl adapters check` builds: it proves the provider answers and can never send."""

    async def send(self, to_e164: str, body: str, idempotency_key: str) -> SmsResult:
        raise AdapterConfigError("health_only_gateway", "this gateway was composed for health checks and cannot send")


class RetryingSms(_Delegating):
    def __init__(self, inner: SmsGateway, policy: RetryPolicy, clock: Clock):
        super().__init__(inner)
        self.policy = policy
        self.clock = clock
        self.retries = 0

    async def send(self, to_e164: str, body: str, idempotency_key: str) -> SmsResult:
        def count(attempt: int, error: SmsTemporary, delay: float) -> None:
            self.retries += 1

        return await retrying(
            lambda: self.inner.send(to_e164, body, idempotency_key), self.policy, self.clock, on_retry=count
        )


class MeteredSms(_Delegating):
    """Reserve before the attempt, settle after it.

    A settle that fails never turns a sent message into an error: the reservation stays open, so the
    message is still counted (the durable meter releases a stale reservation as spent), and the
    caller sees the provider's real outcome rather than a reason to resend.
    """

    def __init__(self, inner: SmsGateway, meter: CostMeter, unit_cost_cents: int, purpose: Purpose):
        super().__init__(inner)
        self.meter = meter
        self.unit_cost_cents = unit_cost_cents
        self.purpose = purpose
        self.settle_failures = 0

    async def send(self, to_e164: str, body: str, idempotency_key: str) -> SmsResult:
        if not isinstance(body, str):
            raise SmsPermanent("invalid_body", "SMS body must be a string")
        estimate = segments(body) * self.unit_cost_cents
        await self.meter.reserve(idempotency_key, estimate, self.purpose)
        try:
            result = await self.inner.send(to_e164, body, idempotency_key)
        except SmsIndeterminate:
            await self._settle(idempotency_key, None, "indeterminate")
            raise
        except SmsTemporary:
            await self._settle(idempotency_key, 0, "temporary")
            raise
        except SmsPermanent:
            await self._settle(idempotency_key, 0, "permanent")
            raise
        cost = self._bounded_cost(result, estimate)
        await self._settle(idempotency_key, cost, "accepted" if result.accepted else "rejected")
        return result

    def _bounded_cost(self, result: SmsResult, estimate: int) -> int | None:
        """A provider cost far above the estimate is a parsing or pricing fault, not a reason to spend the day's
        OTP reserve in one settle; it is settled at the ceiling and logged for the operator."""
        ceiling = COST_ANOMALY_FACTOR * estimate
        if not result.accepted or result.cost_cents is None or result.cost_cents <= ceiling:
            return result.cost_cents
        log.warning(
            "provider cost far above the estimate; settled at the ceiling",
            extra={"event": "sms_cost_anomaly", "reported_cents": result.cost_cents, "estimate_cents": estimate},
        )
        return ceiling

    async def _settle(self, key: str, actual_cents: int | None, outcome: Outcome) -> None:
        try:
            await self.meter.settle(key, actual_cents, outcome)
        except Exception as e:
            self.settle_failures += 1
            log.warning(
                "SMS budget settle failed; the reservation stays counted",
                extra={
                    "event": "sms_budget_settle_failed",
                    "code": e.code if isinstance(e, SmsError) else type(e).__name__,
                    "outcome": outcome,
                },
            )

    async def healthcheck(self) -> HealthResult:
        gateway, meter = await self.inner.healthcheck(), await self.meter.healthcheck()
        if meter.ok:
            return gateway
        detail = "; ".join(d for d in (gateway.detail, f"meter {meter.adapter}: {meter.detail}") if d)
        return HealthResult(False, gateway.adapter, detail, gateway.latency_ms)


def with_retry(gateway: SmsGateway, policy: RetryPolicy | None = None, clock: Clock | None = None) -> SmsGateway:
    return RetryingSms(gateway, policy or RetryPolicy(), clock or SystemClock())


def with_cost_reporting(
    gateway: SmsGateway, meter: CostMeter, unit_cost_cents: int = 80, *, purpose: Purpose
) -> SmsGateway:
    return MeteredSms(gateway, meter, unit_cost_cents, purpose)
