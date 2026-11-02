from datetime import UTC, datetime

import pytest

from rada.adapters.clock.fake import FakeClock
from rada.adapters.errors import AdapterConfigError, HealthResult
from rada.adapters.retry import RetryPolicy
from rada.adapters.sms import select
from rada.adapters.sms.africastalking import AfricasTalkingSms
from rada.adapters.sms.decorators import HealthOnlySms, MeteredSms, RetryingSms, with_cost_reporting, with_retry
from rada.adapters.sms.fake import FakeSmsGateway
from rada.adapters.sms.meter import BudgetExceeded, MemoryCostMeter, MeterUnavailable
from rada.adapters.sms.port import SmsIndeterminate, SmsPermanent, SmsTemporary
from rada.core.settings import Settings
from tests.adapters.replay import ReplayTransport
from tests.adapters.sms.contract import BODY, KEY, TO

NAIROBI_0100_UTC = datetime(2026, 10, 15, 22, 0, tzinfo=UTC)


async def test_retry_wrapper_retries_temporary_failures_with_the_clock_and_keeps_one_send():
    clock = FakeClock()
    fake = FakeSmsGateway()
    fake.fail_next("temporary", times=2)
    g = with_retry(fake, RetryPolicy(attempts=3, jitter=0), clock)
    result = await g.send(TO, BODY, KEY)
    assert result.accepted and len(fake.sent) == 1
    assert clock.sleeps == [0.2, 0.4] and g.retries == 2


async def test_retry_wrapper_never_resends_after_indeterminate_or_permanent():
    clock = FakeClock()
    fake = FakeSmsGateway()
    g = with_retry(fake, RetryPolicy(attempts=5, jitter=0), clock)
    fake.fail_next("indeterminate")
    with pytest.raises(SmsIndeterminate):
        await g.send(TO, BODY, KEY)
    fake.fail_next("permanent")
    with pytest.raises(SmsPermanent):
        await g.send(TO, BODY, KEY + ":2")
    assert clock.sleeps == [] and fake.resends_after_indeterminate == 0


async def test_retry_wrapper_gives_up_and_raises_the_temporary_error():
    fake = FakeSmsGateway()
    fake.fail_next("temporary", times=3)
    g = with_retry(fake, RetryPolicy(attempts=2, jitter=0), FakeClock())
    with pytest.raises(SmsTemporary):
        await g.send(TO, BODY, KEY)
    assert len(fake.sent) == 0


async def test_meter_reserves_before_the_attempt_and_settles_actual_cost():
    clock = FakeClock(NAIROBI_0100_UTC)
    meter = MemoryCostMeter(daily_budget_cents=250, clock=clock)
    fake = FakeSmsGateway(unit_cost_cents=80)
    g = with_cost_reporting(fake, meter, unit_cost_cents=100, purpose="otp")
    await g.send(TO, BODY, KEY)
    assert meter.spent_cents == 80 and meter.messages == 1 and meter.reserved == {}
    await g.send(TO, BODY, KEY + ":2")
    assert meter.spent_cents == 160
    with pytest.raises(BudgetExceeded) as e:
        await g.send(TO, BODY, KEY + ":3")
    assert isinstance(e.value, SmsTemporary) and e.value.code == "sms_budget_exceeded"
    assert len(fake.sent) == 2 and meter.refused == 1
    assert e.value.retry_after == pytest.approx(2 * 3600.0)


async def test_meter_counts_indeterminate_as_spent_and_frees_temporary_and_permanent_reservations():
    clock = FakeClock(NAIROBI_0100_UTC)
    meter = MemoryCostMeter(daily_budget_cents=1000, clock=clock)
    fake = FakeSmsGateway()
    g = with_cost_reporting(fake, meter, unit_cost_cents=80, purpose="otp")
    fake.fail_next("indeterminate")
    with pytest.raises(SmsIndeterminate):
        await g.send(TO, BODY, KEY)
    assert meter.spent_cents == 80 and meter.messages == 1
    fake.fail_next("temporary")
    with pytest.raises(SmsTemporary):
        await g.send(TO, BODY, KEY + ":t")
    fake.fail_next("permanent")
    with pytest.raises(SmsPermanent):
        await g.send(TO, BODY, KEY + ":p")
    assert meter.spent_cents == 80 and meter.reserved == {}
    assert [h[2] for h in meter.history] == ["indeterminate", "temporary", "permanent"]


async def test_meter_resets_at_the_operating_day_boundary_and_enforces_the_message_cap():
    clock = FakeClock(datetime(2026, 10, 15, 23, 30, tzinfo=UTC))
    meter = MemoryCostMeter(daily_message_cap=2, clock=clock)
    g = with_cost_reporting(FakeSmsGateway(), meter, purpose="otp")
    await meter.reserve("notice:0", 80, "notice")
    await g.send(TO, BODY, KEY)
    with pytest.raises(BudgetExceeded) as e:
        await g.send(TO, BODY, KEY + ":2")
    assert e.value.detail["refusal"] == "message_cap" and e.value.retry_after == pytest.approx(30 * 60.0)
    clock.advance(31 * 60)
    await g.send(TO, BODY, KEY + ":3")
    assert meter.messages == 1 and meter.day.isoformat() == "2026-10-16"


async def test_budget_refusal_is_not_retried_when_the_meter_wraps_the_retry():
    clock = FakeClock(NAIROBI_0100_UTC)
    meter = MemoryCostMeter(daily_budget_cents=10, clock=clock)
    fake = FakeSmsGateway()
    g = with_cost_reporting(with_retry(fake, RetryPolicy(attempts=5, jitter=0), clock), meter, purpose="otp")
    with pytest.raises(BudgetExceeded):
        await g.send(TO, BODY, KEY)
    assert clock.sleeps == [] and len(fake.sent) == 0


async def test_a_non_string_body_is_refused_before_anything_is_reserved():
    meter = MemoryCostMeter(daily_budget_cents=1000, clock=FakeClock(NAIROBI_0100_UTC))
    fake = FakeSmsGateway()
    g = with_cost_reporting(fake, meter, unit_cost_cents=80, purpose="otp")
    with pytest.raises(SmsPermanent) as e:
        await g.send(TO, None, KEY)
    assert e.value.code == "invalid_body"
    assert meter.reserved == {} and meter.spent_cents == 0 and fake.sent == []


async def test_closing_a_wrapped_gateway_closes_the_gateway_inside():
    clock = FakeClock(NAIROBI_0100_UTC)
    inner = FakeSmsGateway()
    meter = MemoryCostMeter(daily_budget_cents=250, clock=clock)
    g = with_cost_reporting(with_retry(inner, RetryPolicy(attempts=3, jitter=0), clock), meter, purpose="notice")
    await g.aclose()
    assert inner.closed is True


def test_select_refuses_an_in_process_meter_in_production():
    memory = MemoryCostMeter(daily_budget_cents=1000)
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(environment="production", _env_file=None), meter=memory)
    assert e.value.code == "memory_meter"
    for spelling in ("Production", " PRODUCTION "):
        with pytest.raises(AdapterConfigError) as e:
            select(Settings(environment=spelling, _env_file=None), meter=memory)
        assert e.value.code == "memory_meter", "the guard relies on ops normalising the value"
    assert isinstance(select(Settings(environment="dev", _env_file=None), meter=memory, purpose="otp"), MeteredSms)
    production = Settings(environment="production", _env_file=None)
    assert isinstance(select(production, meter=DurableMeter(), purpose="otp"), MeteredSms)


def test_select_refuses_a_gateway_that_sends_unmetered_in_production():
    production = Settings(environment="production", _env_file=None)
    with pytest.raises(AdapterConfigError) as e:
        select(production)
    assert e.value.code == "meterless_gateway"
    assert isinstance(select(Settings(environment="dev", _env_file=None)), RetryingSms)


def at_settings(environment: str, at_environment: str) -> Settings:
    return Settings(
        environment=environment,
        sms_gateway="africastalking",
        at_username="sandbox",
        at_api_key="not-a-real-key",
        at_environment=at_environment,
        _env_file=None,
    )


@pytest.mark.parametrize("environment", ["dev", "test-drive", "staging"])
def test_a_billable_gateway_needs_a_durable_meter_whatever_the_environment_is_called(environment):
    """The label is a hint; the host that bills is the fact. Real AT keys under `test-drive` once ran unmetered."""
    billable = at_settings(environment, "production")
    with pytest.raises(AdapterConfigError) as e:
        select(billable)
    assert e.value.code == "meterless_gateway"
    with pytest.raises(AdapterConfigError) as e:
        select(billable, meter=MemoryCostMeter(daily_budget_cents=1000), purpose="otp")
    assert e.value.code == "memory_meter"
    assert isinstance(select(billable, meter=DurableMeter(), purpose="otp"), MeteredSms)


def test_the_free_sandbox_may_run_on_a_memory_meter_or_none_outside_production():
    sandbox = at_settings("dev", "sandbox")
    assert isinstance(select(sandbox), RetryingSms)
    assert isinstance(select(sandbox, meter=MemoryCostMeter(daily_budget_cents=1000), purpose="otp"), MeteredSms)


def test_the_sandbox_under_production_still_needs_the_durable_meter_and_never_bills():
    """The first deploy runs RADA_ENVIRONMENT=production on AT's sandbox until the user has a live account."""
    sandbox = at_settings("production", "sandbox")
    with pytest.raises(AdapterConfigError) as e:
        select(sandbox)
    assert e.value.code == "meterless_gateway"
    with pytest.raises(AdapterConfigError) as e:
        select(sandbox, meter=MemoryCostMeter(daily_budget_cents=1000), purpose="otp")
    assert e.value.code == "memory_meter"
    g = select(sandbox, meter=DurableMeter(), purpose="otp")
    while hasattr(g, "inner"):
        g = g.inner
    assert isinstance(g, AfricasTalkingSms) and g.environment == "sandbox" and not g.billable


async def test_the_health_only_gateway_checks_health_and_can_never_send():
    g = select(at_settings("production", "production"), health_only=True)
    assert isinstance(g, HealthOnlySms) and isinstance(g.inner, RetryingSms), "radactl adapters check builds this"
    with pytest.raises(AdapterConfigError) as e:
        await g.send(TO, BODY, KEY)
    assert e.value.code == "health_only_gateway"


async def test_a_504_to_a_send_is_indeterminate_sent_once_and_counted_as_spent():
    t = ReplayTransport()
    t.feed(
        [
            {
                "request": {"method": "POST", "url": "https://api.sandbox.africastalking.com/version1/messaging"},
                "response": {"status": 504, "text": "Gateway Timeout"},
            }
        ]
    )
    meter = DurableMeter()
    at = AfricasTalkingSms("sandbox", "not-a-real-key", environment="sandbox", transport=t)
    g = with_cost_reporting(with_retry(at, RetryPolicy(attempts=3, jitter=0), FakeClock()), meter, purpose="otp")
    with pytest.raises(SmsIndeterminate) as e:
        await g.send(TO, BODY, KEY)
    assert e.value.code == "http_504" and len(t.played) == 1
    assert meter.settled == [(KEY, None, "indeterminate")], "a maybe-sent SMS is counted at its estimate"


def test_a_metered_gateway_needs_a_purpose_and_passes_it_to_the_meter():
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(_env_file=None), meter=DurableMeter())
    assert e.value.code == "missing_purpose"


async def test_the_composed_purpose_reaches_every_reservation():
    meter = DurableMeter()
    g = select(Settings(_env_file=None), meter=meter, purpose="notice")
    await g.send(TO, BODY, KEY)
    assert meter.reserved == [(KEY, 80, "notice")]


class DurableMeter:
    """Stands in for a durable meter; its settle can be made to fail and its health to drop."""

    def __init__(self) -> None:
        self.reserved: list[tuple[str, int, str]] = []
        self.settled: list[tuple[str, int | None, str]] = []
        self.settle_error: Exception | None = None
        self.healthy = True

    async def reserve(self, key: str, estimated_cents: int, purpose: str) -> None:
        self.reserved.append((key, estimated_cents, purpose))

    async def settle(self, key: str, actual_cents: int | None, outcome: str) -> None:
        if self.settle_error is not None:
            raise self.settle_error
        self.settled.append((key, actual_cents, outcome))

    async def healthcheck(self) -> HealthResult:
        return HealthResult(self.healthy, "durable_meter", "" if self.healthy else "db_unavailable")


async def test_a_failed_settle_never_turns_a_sent_message_into_an_error(caplog):
    meter = DurableMeter()
    meter.settle_error = MeterUnavailable(retry_after=30)
    fake = FakeSmsGateway()
    g = with_cost_reporting(fake, meter, unit_cost_cents=80, purpose="otp")
    result = await g.send(TO, BODY, KEY)
    assert result.accepted and len(fake.sent) == 1 and g.settle_failures == 1
    assert any(getattr(r, "event", None) == "sms_budget_settle_failed" for r in caplog.records)
    assert KEY not in caplog.text, "the idempotency key stays out of the log"


async def test_even_an_unexpected_settle_failure_never_turns_a_sent_message_into_an_error(caplog):
    meter = DurableMeter()
    meter.settle_error = RuntimeError("asyncpg protocol error the core wrapper does not map")
    fake = FakeSmsGateway()
    g = with_cost_reporting(fake, meter, unit_cost_cents=80, purpose="otp")
    result = await g.send(TO, BODY, KEY)
    assert result.accepted and len(fake.sent) == 1 and g.settle_failures == 1
    assert [getattr(r, "code", None) for r in caplog.records] == ["RuntimeError"]


async def test_a_cost_far_above_the_estimate_is_settled_at_the_ceiling_and_reported(caplog):
    meter = DurableMeter()
    g = with_cost_reporting(FakeSmsGateway(unit_cost_cents=1000), meter, unit_cost_cents=80, purpose="notice")
    await g.send(TO, BODY, KEY)
    assert meter.settled == [(KEY, 240, "accepted")], "three times the 80-cent estimate"
    anomaly = [r for r in caplog.records if getattr(r, "event", None) == "sms_cost_anomaly"]
    assert len(anomaly) == 1 and anomaly[0].reported_cents == 1000 and anomaly[0].estimate_cents == 80
    plain = DurableMeter()
    await with_cost_reporting(FakeSmsGateway(unit_cost_cents=200), plain, unit_cost_cents=80, purpose="otp").send(
        TO, BODY, KEY
    )
    assert plain.settled == [(KEY, 200, "accepted")], "within three times the estimate the provider's cost stands"


async def test_a_failed_settle_on_an_error_path_keeps_the_providers_error():
    meter = DurableMeter()
    meter.settle_error = MeterUnavailable(retry_after=30)
    fake = FakeSmsGateway()
    fake.fail_next("permanent")
    g = with_cost_reporting(fake, meter, unit_cost_cents=80, purpose="otp")
    with pytest.raises(SmsPermanent) as e:
        await g.send(TO, BODY, KEY)
    assert not isinstance(e.value, MeterUnavailable) and g.settle_failures == 1


async def test_the_metered_gateway_reports_unhealthy_when_its_meter_is():
    meter = DurableMeter()
    g = with_cost_reporting(FakeSmsGateway(), meter, purpose="otp")
    assert (await g.healthcheck()).ok
    meter.healthy = False
    health = await g.healthcheck()
    assert not health.ok and "meter durable_meter: db_unavailable" in health.detail
