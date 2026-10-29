"""S4: a sign-in flood spends OTP's 80 % of the SMS day and no more, so notices keep the rest. Through the real
meter: OTP as `rada_api`, notices as `rada_worker`, as the processes do."""

import pytest

from rada.adapters.sms.meter import BudgetExceeded
from rada.adapters.sms.pg_meter import PgCostMeter
from rada.core.errors import Invalid
from tests.ops.test_sms_budget import BOOTSTRAP, SEEDED


@pytest.fixture
async def day(api_db, admin):
    async def fresh(*limits):
        await admin.execute("delete from alerts.sms_reservations")
        await admin.execute("delete from alerts.sms_days")
        await api_db.call_value("alerts.sms_budget_set", BOOTSTRAP, *limits)

    yield fresh
    await fresh(*SEEDED)


async def flood(meter: PgCostMeter, estimate: int) -> tuple[int, BudgetExceeded]:
    for i in range(1000):
        try:
            await meter.reserve(f"otp:flood:{i}", estimate, "otp")
        except BudgetExceeded as e:
            return i, e
    raise AssertionError("the flood was never refused")


@pytest.mark.parametrize(
    ("limits", "estimate", "otp_allowed", "notices_allowed"),
    [
        pytest.param((100_000, 10, 50, 50, 80), 80, 8, 2, id="messages"),
        pytest.param((1_000, 100_000, 50, 50, 80), 80, 10, 2, id="cents"),
    ],
)
async def test_a_sign_in_flood_stops_at_the_otp_share_and_notices_keep_the_rest(
    day, api_db, worker_db, limits, estimate, otp_allowed, notices_allowed
):
    await day(*limits)
    allowed, refused = await flood(PgCostMeter(api_db), estimate)
    assert (allowed, refused.detail["refusal"]) == (otp_allowed, "otp_share")
    assert refused.retry_after >= 1
    notices = PgCostMeter(worker_db)
    for i in range(notices_allowed):
        await notices.reserve(f"notif:after-flood:{i}", estimate, "notice")
    with pytest.raises(BudgetExceeded) as spent:
        await notices.reserve("notif:after-flood:last", estimate, "notice")
    assert spent.value.detail["refusal"] in {"budget", "message_cap"}


@pytest.mark.parametrize("share", [None, 100, 91, 49, 0])
async def test_the_ceiling_cannot_be_switched_off_or_set_outside_50_to_90(day, api_db, share):
    await day(*SEEDED)
    with pytest.raises(Invalid) as e:
        await api_db.call_value("alerts.sms_budget_set", BOOTSTRAP, *SEEDED[:4], share)
    assert e.value.code == "budget_invalid"
    row = await api_db.call_one("alerts.sms_budget_status")
    assert row["otp_share_pct"] == 80
