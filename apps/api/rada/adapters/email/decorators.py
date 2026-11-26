"""Email gateway decorators: retry on temporary errors, health-only wrapper for CLI checks."""

from rada.adapters.clock import SystemClock
from rada.adapters.clock.port import Clock
from rada.adapters.email.port import EmailGateway, EmailResult
from rada.adapters.errors import AdapterConfigError, HealthResult
from rada.adapters.retry import RetryPolicy, retrying


class _RetryEmail:
    def __init__(self, inner: EmailGateway, policy: RetryPolicy, clock: Clock):
        self.inner = inner
        self.name = inner.name
        self.policy = policy
        self.clock = clock

    async def send(
        self,
        to_email: str,
        subject: str,
        body_text: str,
        body_html: str,
        idempotency_key: str,
    ) -> EmailResult:
        return await retrying(
            lambda: self.inner.send(to_email, subject, body_text, body_html, idempotency_key),
            self.policy,
            self.clock,
        )

    async def healthcheck(self) -> HealthResult:
        return await self.inner.healthcheck()

    async def aclose(self) -> None:
        await self.inner.aclose()


class HealthOnlyEmail:
    """For `radactl adapters check`: exposes healthcheck() and refuses send()."""

    def __init__(self, inner: EmailGateway):
        self.inner = inner
        self.name = inner.name

    async def send(
        self,
        to_email: str,
        subject: str,
        body_text: str,
        body_html: str,
        idempotency_key: str,
    ) -> EmailResult:
        raise AdapterConfigError("health_only_gateway", "email gateway built for healthcheck only cannot send")

    async def healthcheck(self) -> HealthResult:
        return await self.inner.healthcheck()

    async def aclose(self) -> None:
        await self.inner.aclose()


def with_retry(gateway: EmailGateway, policy: RetryPolicy | None = None, clock: Clock | None = None) -> EmailGateway:
    return _RetryEmail(gateway, policy or RetryPolicy(), clock or SystemClock())
