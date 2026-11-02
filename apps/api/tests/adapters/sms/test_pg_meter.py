from typing import Any

import pytest

from rada.adapters.clock.fake import FakeClock
from rada.adapters.sms import select
from rada.adapters.sms.decorators import MeteredSms, with_cost_reporting
from rada.adapters.sms.fake import FakeSmsGateway
from rada.adapters.sms.meter import BudgetExceeded, MeterUnavailable
from rada.adapters.sms.pg_meter import PgCostMeter
from rada.adapters.sms.port import SmsPermanent, SmsTemporary
from rada.core.errors import DbUnavailable, GrantMissing, Invalid
from rada.core.settings import Settings
from tests.adapters.sms.contract import BODY, KEY, TO
from tests.adapters.stub_db import StubDb

ALLOWED = {"allowed": True, "refusal": None, "spent_cents": 0, "messages": 0, "retry_after": None}
STATUS = {
    "spent_cents": 160,
    "budget_cents": 10_000,
    "messages": 2,
    "message_cap": 500,
    "refused": 0,
    "notice_share_pct": 70,
    "otp_spent_cents": 80,
    "otp_messages": 1,
    "otp_share_pct": 80,
    "security_reserve_pct": 5,
    "security_reserve_cents": 500,
    "security_reserve_messages": 25,
}


def meter(db: StubDb) -> PgCostMeter:
    return PgCostMeter(db, clock=FakeClock())  # type: ignore[arg-type]


async def test_reserve_and_settle_call_the_published_procedures_in_contract_order():
    db = StubDb({"alerts.sms_budget_reserve": ALLOWED})
    m = meter(db)
    await m.reserve(KEY, 80, "otp")
    await m.settle(KEY, None, "indeterminate")
    assert db.calls == [
        ("alerts.sms_budget_reserve", (KEY, 80, "otp")),
        ("alerts.sms_budget_settle", (KEY, None, "indeterminate")),
    ]


async def test_a_notice_reserves_through_the_notice_only_entry_and_never_names_a_class():
    db = StubDb({"alerts.sms_budget_reserve_notice": ALLOWED})
    await meter(db).reserve(KEY, 80, "notice")
    assert db.calls == [("alerts.sms_budget_reserve_notice", (KEY, 80))]


async def test_a_refused_row_becomes_budget_exceeded_with_the_databases_retry_after_and_totals():
    refused = {"allowed": False, "refusal": "message_cap", "spent_cents": 4000, "messages": 50, "retry_after": 7200}
    m = meter(StubDb({"alerts.sms_budget_reserve": refused}))
    with pytest.raises(BudgetExceeded) as e:
        await m.reserve(KEY, 80, "otp")
    assert e.value.retry_after == 7200.0
    assert e.value.detail == {"spent_cents": 4000, "messages": 50, "refusal": "message_cap"}


async def test_a_refusal_reason_the_meter_has_never_seen_passes_through_so_a_new_rule_needs_no_adapter_change():
    """Callers catch `BudgetExceeded` by type, so an OTP ceiling (left out 2026-10-23) plugs in on the database side."""
    refused = {"allowed": False, "refusal": "otp_share", "spent_cents": 800, "messages": 10, "retry_after": 3600}
    with pytest.raises(BudgetExceeded) as e:
        await meter(StubDb({"alerts.sms_budget_reserve": refused})).reserve(KEY, 80, "otp")
    assert e.value.detail["refusal"] == "otp_share" and e.value.retry_after == 3600


async def test_a_retry_after_below_one_second_is_raised_to_one_so_the_outbox_never_spins():
    refused = {"allowed": False, "refusal": "budget", "spent_cents": 1, "messages": 1, "retry_after": 0}
    with pytest.raises(BudgetExceeded) as e:
        await meter(StubDb({"alerts.sms_budget_reserve": refused})).reserve(KEY, 80, "otp")
    assert e.value.retry_after == 1.0


@pytest.mark.parametrize("error", [DbUnavailable("ConnectionRefusedError"), GrantMissing("permission denied")])
async def test_reserve_fails_closed_as_a_temporary_error_when_the_budget_cannot_be_reached(error):
    with pytest.raises(MeterUnavailable) as e:
        await meter(StubDb(error=error)).reserve(KEY, 80, "otp")
    assert isinstance(e.value, SmsTemporary) and not isinstance(e.value, BudgetExceeded)
    assert e.value.code == "sms_budget_unavailable" and e.value.retry_after == 30.0
    assert e.value.detail == {"code": error.code}


async def test_an_error_the_core_wrapper_does_not_map_still_leaves_as_meter_unavailable():
    """asyncpg's InternalClientError and ProtocolError pass `Db._run` unwrapped; no raw driver error leaves a port."""
    m = meter(StubDb(error=RuntimeError("protocol state")))
    with pytest.raises(MeterUnavailable) as e:
        await m.reserve(KEY, 80, "otp")
    assert e.value.detail == {"code": "RuntimeError"}
    with pytest.raises(MeterUnavailable):
        await m.settle(KEY, 80, "accepted")


async def test_reserve_with_no_row_fails_closed():
    with pytest.raises(MeterUnavailable):
        await meter(StubDb()).reserve(KEY, 80, "otp")


async def test_input_the_database_rejects_is_permanent():
    with pytest.raises(SmsPermanent) as e:
        await meter(StubDb(error=Invalid("key_invalid"))).reserve(KEY, 80, "otp")
    assert e.value.code == "sms_budget_rejected"


async def test_malformed_input_never_reaches_the_database():
    db = StubDb({"alerts.sms_budget_reserve": ALLOWED})
    m = meter(db)
    with pytest.raises(SmsPermanent):
        await m.reserve("not a key", 80, "otp")
    with pytest.raises(SmsPermanent):
        await m.settle(KEY, 80, "sent")
    assert db.calls == []


async def test_healthcheck_reports_the_days_totals_and_fails_truthfully():
    healthy = await meter(StubDb({"alerts.sms_budget_status": STATUS})).healthcheck()
    assert healthy.ok and healthy.adapter == "pg_meter"
    assert healthy.detail == (
        "spent 160 of 10000 cents (OTP 80), 2 of 500 messages (OTP 1), 0 refused, notices up to 70%, OTP up to 80%, "
        "security reserve 5% (25 messages)"
    )
    down = await meter(StubDb(error=DbUnavailable("OSError"))).healthcheck()
    assert not down.ok and down.detail == "db_unavailable"
    missing = await meter(StubDb()).healthcheck()
    assert not missing.ok and missing.detail == "no_budget_row"


class SettleDownDb(StubDb):
    async def call_value(self, fn: str, *args: Any) -> Any:
        raise DbUnavailable("OSError")


async def test_a_database_outage_after_the_send_still_returns_the_providers_result():
    fake = FakeSmsGateway()
    g = with_cost_reporting(
        fake, meter(SettleDownDb({"alerts.sms_budget_reserve": ALLOWED})), unit_cost_cents=80, purpose="otp"
    )
    sent = await g.send(TO, BODY, KEY)
    assert sent.accepted and len(fake.sent) == 1 and g.settle_failures == 1


async def test_a_database_outage_before_the_send_sends_nothing():
    fake = FakeSmsGateway()
    g = with_cost_reporting(fake, meter(StubDb(error=DbUnavailable("OSError"))), unit_cost_cents=80, purpose="otp")
    with pytest.raises(MeterUnavailable):
        await g.send(TO, BODY, KEY)
    assert fake.sent == []


def test_select_accepts_the_postgres_meter_in_production():
    gateway = select(Settings(environment="production", _env_file=None), meter=meter(StubDb()), purpose="notice")
    assert isinstance(gateway, MeteredSms)


async def test_a_database_that_hangs_is_cut_off_by_the_meters_own_deadline():
    slow = PgCostMeter(StubDb({"alerts.sms_budget_reserve": ALLOWED}, delay=1.0), timeout=0.05)  # type: ignore[arg-type]
    with pytest.raises(MeterUnavailable) as e:
        await slow.reserve(KEY, 80, "otp")
    assert e.value.detail == {"code": "timeout"}
    health = await slow.healthcheck()
    assert not health.ok and health.detail == "timeout"
