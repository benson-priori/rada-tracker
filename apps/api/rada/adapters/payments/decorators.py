from collections.abc import Mapping
from datetime import datetime
from typing import Any

from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock
from rada.adapters.errors import HealthResult, RequestMeta
from rada.adapters.payments.port import (
    AckKind,
    PaymentMessage,
    PaymentSource,
    PaymentStatus,
    Registration,
    StatementPage,
    StatementSource,
)
from rada.adapters.retry import RetryPolicy, retrying


class RetryingPaymentSource:
    def __init__(self, inner: PaymentSource, policy: RetryPolicy, clock: Clock):
        self.inner = inner
        self.name = inner.name
        self.policy = policy
        self.clock = clock

    async def register(self, shortcode: str, confirmation_url: str, validation_url: str) -> Registration:
        return await retrying(
            lambda: self.inner.register(shortcode, confirmation_url, validation_url), self.policy, self.clock
        )

    def verify_origin(self, meta: RequestMeta) -> bool:
        return self.inner.verify_origin(meta)

    def parse(self, raw: Mapping[str, Any]) -> PaymentMessage:
        return self.inner.parse(raw)

    def ack_payload(self, kind: AckKind, accept: bool = True, reason: str | None = None) -> dict[str, Any]:
        return self.inner.ack_payload(kind, accept, reason)

    async def status(self, trans_id: str, shortcode: str) -> PaymentStatus:
        return await retrying(lambda: self.inner.status(trans_id, shortcode), self.policy, self.clock)

    def parse_status_result(self, raw: Mapping[str, Any]) -> PaymentStatus:
        return self.inner.parse_status_result(raw)

    async def healthcheck(self) -> HealthResult:
        return await self.inner.healthcheck()


def with_retry(source: PaymentSource, policy: RetryPolicy | None = None, clock: Clock | None = None) -> PaymentSource:
    return RetryingPaymentSource(source, policy or RetryPolicy(), clock or SystemClock())


class RetryingStatementSource:
    """A pull changes nothing, so every temporary failure, a lost answer included, is asked again."""

    def __init__(self, inner: StatementSource, policy: RetryPolicy, clock: Clock):
        self.inner = inner
        self.name = inner.name
        self.policy = policy
        self.clock = clock

    async def pull(self, shortcode: str, start: datetime, end: datetime, offset: int = 0) -> StatementPage:
        return await retrying(lambda: self.inner.pull(shortcode, start, end, offset), self.policy, self.clock)
