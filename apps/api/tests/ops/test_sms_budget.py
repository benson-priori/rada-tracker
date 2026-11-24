"""The OTP share check behind alert 34 (DB-15): the arithmetic, and the real procedure as `rada_worker`."""

from dataclasses import replace
from datetime import date
from uuid import UUID

import pytest

from rada.alerts.models import BudgetStatus
from rada.ops import sms_budget
from rada.ops.sms_budget import OtpShare, SecurityReserve

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")
SEEDED = (50_000, 500, 50, 70, 80)


QUIET = BudgetStatus(
    day=date(2026, 10, 23),
    budget_cents=50_000,
    message_cap=500,
    spent_cents=0,
    messages=0,
    reserved_cents=0,
    reserved_count=0,
    refused=0,
    notice_share_pct=70,
    otp_spent_cents=0,
    otp_messages=0,
    otp_reserved_cents=0,
    otp_reserved_count=0,
    otp_share_pct=80,
    security_reserve_pct=5,
    security_reserve_cents=2500,
    security_reserve_messages=25,
)


def status(**kw) -> BudgetStatus:
    return replace(QUIET, **kw)


class Pings:
    def __init__(self):
        self.sent: list[tuple[str, str, str]] = []

    async def __call__(self, slug, state="success", *, s=None, body="", timeout=5.0):
        self.sent.append((slug, state, body))
        return True


def test_open_reservations_count_as_used():
    share = OtpShare.of(status(otp_spent_cents=100, otp_reserved_cents=60, otp_messages=2, otp_reserved_count=1))
    assert (share.otp_cents, share.otp_messages) == (160, 3)


@pytest.mark.parametrize("budget", [1, 2, 3, 999, 1000, 50_000, 50_001])
def test_the_cents_threshold_is_the_contract_formula(budget):
    """CONTRACT.md: page when `otp_spent_cents + otp_reserved_cents >= budget_cents / 2`."""
    for used in range(max(0, budget // 2 - 2), budget // 2 + 3):
        share = OtpShare.of(status(budget_cents=budget, message_cap=10**6, otp_spent_cents=used))
        assert share.paging is (used >= budget / 2), (budget, used)


def test_the_message_cap_pages_on_its_own_because_it_runs_out_first_at_the_seeded_limits():
    at_cap_half = status(otp_messages=250, otp_spent_cents=250 * 80)
    share = OtpShare.of(at_cap_half)
    assert share.cents_pct == 40 and share.messages_pct == 50 and share.paging
    assert not OtpShare.of(status(otp_messages=249, otp_spent_cents=249 * 80)).paging


def test_a_day_without_a_limit_never_divides_by_zero():
    share = OtpShare.of(status(budget_cents=0, message_cap=0, otp_spent_cents=10, otp_messages=1))
    assert (share.cents_pct, share.messages_pct, share.paging) == (0, 0, False)


def test_the_summary_names_both_limits_and_no_phone_or_key():
    text = OtpShare.of(status(otp_messages=300, otp_spent_cents=300 * 80)).summary()
    assert text.startswith("sms budget PAGE") and "500 messages" in text and "50000 cents" in text


def test_the_summary_names_the_security_reserve():
    share = OtpShare.of(QUIET)
    assert share.reserve == SecurityReserve(5, 2500, 25) and not share.reserve.holds_none
    assert share.summary().endswith("security texts keep 5 % of the day (2500 cents, 25 messages)")


@pytest.mark.parametrize(("cents", "messages"), [(0, 25), (2500, 0), (0, 0)])
def test_a_reserve_the_floors_leave_empty_is_named_but_never_pages(cents, messages):
    share = OtpShare.of(status(security_reserve_cents=cents, security_reserve_messages=messages))
    assert share.reserve.holds_none and not share.paging
    assert share.summary().startswith("sms budget ok") and "holds no message at today's limits" in share.summary()


class Broken:
    async def call_one(self, fn, *args):
        raise ConnectionError('connect to "10.0.0.5" as "rada_worker" password=hunter2')


async def test_an_unreadable_budget_fails_the_check_without_sending_the_error_text_off_the_host():
    pings = Pings()
    with pytest.raises(ConnectionError):
        await sms_budget.check(db=Broken(), ping=pings)
    assert pings.sent == [("sms-budget", "fail", "sms budget unreadable: ConnectionError")]


class TestAgainstPostgres:
    @pytest.fixture(autouse=True)
    async def _day(self, api_db, worker_db, admin):
        self.api, self.worker, self.admin = api_db, worker_db, admin
        yield
        await self.fresh_day(*SEEDED)

    async def fresh_day(self, *limits):
        await self.admin.execute("delete from alerts.sms_reservations")
        await self.admin.execute("delete from alerts.sms_days")
        await self.api.call_value("alerts.sms_budget_set", BOOTSTRAP, *limits)

    async def test_the_worker_role_reads_a_quiet_day_and_reports_success(self):
        await self.fresh_day(*SEEDED)
        pings = Pings()
        share = await sms_budget.check(db=self.worker, ping=pings)
        assert (share.budget_cents, share.message_cap, share.otp_cents, share.paging) == (50_000, 500, 0, False)
        assert share.reserve == SecurityReserve(5, 2500, 25)
        assert pings.sent == [("sms-budget", "success", share.summary())]

    async def test_at_a_one_message_cap_the_reserve_holds_none_and_the_check_still_succeeds(self):
        await self.fresh_day(50_000, 1, 1, 70, 80)
        pings = Pings()
        share = await sms_budget.check(db=self.worker, ping=pings)
        assert share.reserve.messages == 0 and share.reserve.holds_none
        assert pings.sent[-1][:2] == ("sms-budget", "success") and "holds no message" in pings.sent[-1][2]

    async def test_otp_reservations_past_half_the_messages_page(self):
        await self.fresh_day(100_000, 10, 50, 70, 80)
        for i in range(5):
            row = await self.api.call_one("alerts.sms_budget_reserve", f"otp:test:{i}", 80, "otp")
            assert row["allowed"]
        pings = Pings()
        share = await sms_budget.check(db=self.worker, ping=pings)
        assert share.otp_messages == 5 and share.messages_pct == 50 and share.paging
        assert pings.sent[-1][:2] == ("sms-budget", "fail")

    async def test_notices_do_not_count_towards_the_otp_page(self):
        await self.fresh_day(100_000, 10, 50, 90, 80)
        for i in range(6):
            row = await self.api.call_one("alerts.sms_budget_reserve_notice", f"notif:test:{i}", 80)
            assert row["allowed"]
        share = await sms_budget.check(db=self.worker, ping=Pings())
        assert share.otp_messages == 0 and not share.paging
