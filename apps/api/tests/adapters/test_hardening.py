"""Properties every port and every real adapter must hold, checked on what `select` actually composes."""

from datetime import UTC
from functools import cache

import pytest

from rada.adapters import breach, geocoder, http, payments, sms
from rada.adapters.clock import FakeClock, SystemClock
from rada.adapters.clock.port import Clock
from rada.core.settings import Settings

REAL = Settings(
    _env_file=None,
    sms_gateway="africastalking",
    at_username="sandbox",
    at_api_key="test-key",
    geocoder="nominatim",
    payment_sources=["daraja"],
    daraja_consumer_key="ck",
    daraja_consumer_secret="cs",
    breached_password_checker="hibp",
)


def chain(adapter: object) -> list[object]:
    """The decorators `select` wrapped around an adapter, outermost first, ending with the adapter."""
    out = [adapter]
    while hasattr(out[-1], "inner"):
        out.append(out[-1].inner)
    return out


@cache
def composed() -> dict[str, list[object]]:
    """Built once: each real client creates a TLS context, which costs about a second and a half on Windows."""
    return {
        "sms": chain(sms.select(REAL, health_only=True)),
        "geocoder": chain(geocoder.select(REAL)),
        "daraja": chain(payments.select(REAL)["daraja"]),
        "breach": chain(breach.select(REAL)),
    }


@pytest.mark.parametrize("port", ["sms", "geocoder", "daraja", "breach"])
def test_every_real_adapter_talks_through_a_hardened_client_with_the_default_timeouts(port):
    adapter = composed()[port][-1]
    client = adapter.client
    assert client.timeout == http.DEFAULT_TIMEOUT, f"{port}: every outbound call is bounded by connect 2 s, read 10 s"
    assert client.follow_redirects is False and client.trust_env is False


def test_every_retry_wrapper_is_capped_so_a_slow_provider_costs_bounded_time():
    policies = [d.policy for links in composed().values() for d in links if hasattr(d, "policy")]
    assert len(policies) >= 3, "sms, geocoder and daraja each retry"
    timeout = http.DEFAULT_TIMEOUT
    assert timeout.pool + timeout.connect + timeout.read <= http.ATTEMPT_DEADLINE, "a normal answer is never cut"
    for p in policies:
        assert p.attempts <= 3 and p.max_delay <= 2.0 and p.max_retry_after <= 5.0
        worst = p.attempts * http.ATTEMPT_DEADLINE + (p.attempts - 1) * max(p.max_delay, p.max_retry_after)
        assert worst <= 55.0, "every attempt is cut at its deadline, so one call ends well inside the 120 s lease"


class ClockContract:
    def clock(self) -> Clock:
        raise NotImplementedError

    def test_now_is_aware_utc(self):
        assert self.clock().now().tzinfo == UTC

    def test_monotonic_never_goes_backwards(self):
        c = self.clock()
        readings = [c.monotonic() for _ in range(100)]
        assert readings == sorted(readings)

    async def test_sleep_of_zero_or_less_returns(self):
        c = self.clock()
        await c.sleep(0)
        await c.sleep(-1)


class TestSystemClockContract(ClockContract):
    def clock(self) -> Clock:
        return SystemClock()


class TestFakeClockContract(ClockContract):
    def clock(self) -> Clock:
        return FakeClock()
