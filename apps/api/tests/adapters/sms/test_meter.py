from datetime import UTC, datetime

import pytest

from rada.adapters.clock.fake import FakeClock
from rada.adapters.errors import AdapterConfigError
from rada.adapters.sms.meter import BudgetExceeded, CostMeter, MemoryCostMeter
from tests.adapters.sms.meter_contract import KEY, CostMeterContract, SecurityReserveContract

NAIROBI_0100_UTC = datetime(2026, 10, 15, 22, 0, tzinfo=UTC)


class TestMemoryCostMeterContract(CostMeterContract, SecurityReserveContract):
    async def meter(
        self, budget_cents: int, message_cap: int, notice_share_pct: int = 70, otp_share_pct: int = 80
    ) -> CostMeter:
        return MemoryCostMeter(budget_cents, message_cap, FakeClock(NAIROBI_0100_UTC), notice_share_pct, otp_share_pct)

    async def totals(self, meter: CostMeter) -> tuple[int, int]:
        assert isinstance(meter, MemoryCostMeter)
        return meter.spent_cents, meter.messages

    async def security_meter(
        self, budget_cents: int, message_cap: int, notice_share_pct: int, security_reserve_pct: int
    ) -> CostMeter:
        return MemoryCostMeter(
            budget_cents,
            message_cap,
            FakeClock(NAIROBI_0100_UTC),
            notice_share_pct,
            security_reserve_pct=security_reserve_pct,
        )


@pytest.mark.parametrize("share", [10, 70, 90])
def test_a_notice_share_from_10_to_90_is_accepted_as_sms_budget_set_accepts_it(share):
    assert MemoryCostMeter(notice_share_pct=share).notice_share_pct == share


@pytest.mark.parametrize("share", [0, 9, 91, 100, -1, 70.0, True, "70", None])
def test_a_notice_share_outside_10_to_90_is_refused_so_otp_always_keeps_a_reserve(share):
    with pytest.raises(AdapterConfigError) as e:
        MemoryCostMeter(notice_share_pct=share)
    assert e.value.code == "invalid_notice_share"


@pytest.mark.parametrize("share", [50, 80, 90])
def test_an_otp_share_from_50_to_90_is_accepted_as_sms_budget_set_accepts_it(share):
    assert MemoryCostMeter(otp_share_pct=share).otp_share_pct == share


@pytest.mark.parametrize("share", [0, 49, 91, 100, -1, 80.0, True, "80", None])
def test_an_otp_share_outside_50_to_90_is_refused_so_notices_always_keep_a_reserve(share):
    with pytest.raises(AdapterConfigError) as e:
        MemoryCostMeter(otp_share_pct=share)
    assert e.value.code == "invalid_otp_share"


def test_the_otp_share_defaults_to_80_percent_as_the_user_decided():
    assert MemoryCostMeter().otp_share_pct == 80


async def test_retry_after_runs_to_the_next_operating_day():
    meter = MemoryCostMeter(daily_budget_cents=100, clock=FakeClock(NAIROBI_0100_UTC))
    await meter.reserve(KEY, 80, "otp")
    with pytest.raises(BudgetExceeded) as e:
        await meter.reserve(KEY + ":2", 80, "otp")
    assert e.value.retry_after == pytest.approx(2 * 3600.0)


async def test_the_operating_day_roll_clears_spend_reservations_and_settled_keys():
    clock = FakeClock(datetime(2026, 10, 15, 23, 30, tzinfo=UTC))
    meter = MemoryCostMeter(daily_budget_cents=1000, clock=clock)
    await meter.reserve(KEY, 80, "otp")
    await meter.settle(KEY, 80, "accepted")
    clock.advance(31 * 60)
    await meter.settle(KEY, 80, "accepted")
    assert (meter.day.isoformat(), meter.spent_cents, meter.messages) == ("2026-10-16", 80, 1), (
        "a key settled yesterday is unknown today, so its settle counts on today's book"
    )


async def test_a_reservation_open_across_the_roll_is_counted_on_the_day_it_settles():
    clock = FakeClock(datetime(2026, 10, 15, 23, 59, tzinfo=UTC))
    meter = MemoryCostMeter(daily_budget_cents=1000, clock=clock)
    await meter.reserve(KEY, 80, "otp")
    clock.advance(120)
    await meter.settle(KEY, None, "indeterminate")
    assert (meter.spent_cents, meter.messages) == (80, 1), (
        "an estimate open across the roll still counts when it settles"
    )


@pytest.mark.parametrize(("reserve", "share"), [(1, 70), (5, 70), (20, 70), (9, 10)])
def test_a_security_reserve_from_1_to_20_below_the_notice_share_is_accepted(reserve, share):
    assert MemoryCostMeter(notice_share_pct=share, security_reserve_pct=reserve).security_reserve_pct == reserve


@pytest.mark.parametrize(
    ("reserve", "share"), [(0, 70), (21, 70), (10, 10), (5.0, 70), (True, 70), ("5", 70), (None, 70)]
)
def test_a_security_reserve_outside_1_to_20_or_not_below_the_notice_share_is_refused(reserve, share):
    with pytest.raises(AdapterConfigError) as e:
        MemoryCostMeter(notice_share_pct=share, security_reserve_pct=reserve)
    assert e.value.code == "invalid_security_reserve"


def test_the_security_reserve_defaults_to_5_percent_as_security_agreed():
    assert MemoryCostMeter().security_reserve_pct == 5
