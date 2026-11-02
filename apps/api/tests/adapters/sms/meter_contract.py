import asyncio

import pytest

from rada.adapters.sms.meter import BudgetExceeded, CostMeter
from rada.adapters.sms.port import SmsPermanent, SmsTemporary

KEY = "notif:1001"


class CostMeterContract:
    """Every CostMeter passes this unchanged. A subclass supplies `meter` and `totals`.

    `meter(budget_cents, message_cap, notice_share_pct, otp_share_pct)` returns a meter on a fresh operating day with
    those limits; `totals(meter)` returns `(spent_cents, messages)` for today. Day-roll cases are not here: the
    durable meter takes the operating day from the database clock, so they belong to the memory meter.

    Both shares are under 100, so one class alone never reaches the budget or the cap: a case about either
    sends both classes.
    """

    async def meter(
        self, budget_cents: int, message_cap: int, notice_share_pct: int = 70, otp_share_pct: int = 80
    ) -> CostMeter:
        raise NotImplementedError

    async def totals(self, meter: CostMeter) -> tuple[int, int]:
        raise NotImplementedError

    async def test_reserves_within_the_budget_and_refuses_beyond_it_without_raising_anything_else(self):
        m = await self.meter(budget_cents=200, message_cap=100)
        await m.reserve(KEY, 80, "otp")
        await m.reserve(KEY + ":2", 80, "otp")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve(KEY + ":3", 80, "otp")
        assert isinstance(e.value, SmsTemporary) and e.value.code == "sms_budget_exceeded"
        assert e.value.detail["refusal"] == "budget" and e.value.retry_after >= 1
        assert {"spent_cents", "messages"} <= set(e.value.detail)

    async def test_refuses_on_the_message_cap_and_names_it(self):
        m = await self.meter(budget_cents=100_000, message_cap=2)
        await m.reserve(KEY, 80, "notice")
        await m.reserve(KEY + ":2", 80, "otp")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve(KEY + ":3", 80, "otp")
        assert e.value.detail["refusal"] == "message_cap"

    async def test_a_repeated_reserve_of_an_open_key_is_a_no_op(self):
        m = await self.meter(budget_cents=100, message_cap=100)
        await m.reserve(KEY, 80, "otp")
        await m.reserve(KEY, 80, "otp")
        with pytest.raises(BudgetExceeded):
            await m.reserve(KEY + ":2", 80, "otp")
        await m.settle(KEY, 80, "accepted")
        assert await self.totals(m) == (80, 1)

    async def test_spent_outcomes_count_and_the_others_release_the_reservation(self):
        m = await self.meter(budget_cents=200, message_cap=100)
        await m.reserve(KEY, 80, "otp")
        await m.settle(KEY, 75, "accepted")
        await m.reserve(KEY + ":i", 80, "otp")
        await m.settle(KEY + ":i", None, "indeterminate")
        assert await self.totals(m) == (155, 2), "accepted counts the actual cost, indeterminate the estimate"
        for outcome in ("temporary", "permanent", "rejected"):
            await m.reserve(f"{KEY}:{outcome}", 40, "notice")
            await m.settle(f"{KEY}:{outcome}", 0, outcome)
        assert await self.totals(m) == (155, 2)
        await m.reserve(KEY + ":last", 45, "notice")

    async def test_a_settle_with_no_reservation_still_counts_spend(self):
        """Over-counting only parks messages early; under-counting would let the budget never trip."""
        m = await self.meter(budget_cents=1000, message_cap=100)
        await m.settle("never-reserved", 80, "accepted")
        assert await self.totals(m) == (80, 1)

    async def test_a_repeated_settle_is_a_no_op_because_a_retried_call_is_not_a_second_message(self):
        m = await self.meter(budget_cents=1000, message_cap=100)
        await m.reserve(KEY, 80, "otp")
        await m.settle(KEY, 80, "accepted")
        await m.settle(KEY, 80, "accepted")
        assert await self.totals(m) == (80, 1)
        await m.settle("never-reserved", 50, "accepted")
        await m.settle("never-reserved", 50, "accepted")
        assert await self.totals(m) == (130, 2)

    async def test_a_key_reserved_again_after_a_settle_is_a_new_attempt(self):
        m = await self.meter(budget_cents=1000, message_cap=100)
        await m.reserve(KEY, 80, "otp")
        await m.settle(KEY, 0, "temporary")
        await m.reserve(KEY, 80, "otp")
        await m.settle(KEY, 80, "accepted")
        assert await self.totals(m) == (80, 1)

    @pytest.mark.parametrize(
        ("key", "estimate", "code"),
        [
            ("bad key", 80, "invalid_idempotency_key"),
            ("", 80, "invalid_idempotency_key"),
            (KEY + "\n", 80, "invalid_idempotency_key"),
            (KEY, -1, "invalid_estimate"),
            (KEY, 100_001, "invalid_estimate"),
            (KEY, True, "invalid_estimate"),
        ],
    )
    async def test_reserve_refuses_malformed_input_before_counting_anything(self, key, estimate, code):
        m = await self.meter(budget_cents=1000, message_cap=100)
        with pytest.raises(SmsPermanent) as e:
            await m.reserve(key, estimate, "otp")
        assert e.value.code == code
        await m.reserve(KEY + ":otp", 800, "otp")
        await m.reserve(KEY + ":notice", 200, "notice")

    @pytest.mark.parametrize(
        ("actual", "outcome", "code"),
        [
            (80, "sent", "invalid_outcome"),
            (-5, "accepted", "invalid_actual_cost"),
            (80.5, "accepted", "invalid_actual_cost"),
        ],
    )
    async def test_settle_refuses_malformed_input(self, actual, outcome, code):
        m = await self.meter(budget_cents=1000, message_cap=100)
        with pytest.raises(SmsPermanent) as e:
            await m.settle(KEY, actual, outcome)
        assert e.value.code == code
        assert await self.totals(m) == (0, 0)

    async def test_reserve_refuses_an_unknown_purpose(self):
        m = await self.meter(budget_cents=1000, message_cap=100)
        with pytest.raises(SmsPermanent) as e:
            await m.reserve(KEY, 80, "marketing")  # type: ignore[arg-type]
        assert e.value.code == "invalid_purpose"

    async def test_notices_stop_at_their_share_of_the_budget_so_logins_keep_working(self):
        m = await self.meter(budget_cents=1000, message_cap=100, notice_share_pct=70)
        for i in range(8):
            await m.reserve(f"ntf:{i}", 80, "notice")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("ntf:8", 80, "notice")
        assert e.value.detail["refusal"] == "notice_share"
        for i in range(4):
            await m.reserve(f"otp:{i}", 80, "otp")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("otp:4", 80, "otp")
        assert e.value.detail["refusal"] == "budget", "640 of notices plus 4 OTPs is 960; a fifth would pass 1000"

    async def test_notices_stop_at_their_share_of_the_message_cap_too(self):
        """75% less the 5% security reserve is 7 of 10, the same 7 a meter without the reserve allows."""
        m = await self.meter(budget_cents=100_000, message_cap=10, notice_share_pct=75)
        for i in range(7):
            await m.reserve(f"ntf:{i}", 80, "notice")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("ntf:7", 80, "notice")
        assert e.value.detail["refusal"] == "notice_share"
        for i in range(3):
            await m.reserve(f"otp:{i}", 80, "otp")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("otp:3", 80, "otp")
        assert e.value.detail["refusal"] == "message_cap"

    async def test_otp_spend_never_counts_against_the_notice_share_but_the_whole_budget_still_binds(self):
        """The share compares notices' own use, so an OTP burst cannot starve notices while money remains."""
        m = await self.meter(budget_cents=1000, message_cap=100, notice_share_pct=70)
        for i in range(10):
            await m.reserve(f"otp:{i}", 80, "otp")
        for i in range(5):
            await m.settle(f"otp:{i}", 80, "accepted")
        await m.reserve("ntf:0", 80, "notice")
        await m.reserve("ntf:1", 80, "notice")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("ntf:2", 80, "notice")
        assert e.value.detail["refusal"] == "budget", "800 of OTP, half settled, plus 160 of notices; 80 more is 1040"

    async def test_otp_messages_never_count_against_the_notice_share_of_the_cap(self):
        m = await self.meter(budget_cents=100_000, message_cap=10, notice_share_pct=70)
        for i in range(8):
            await m.reserve(f"otp:{i}", 80, "otp")
        for i in range(4):
            await m.settle(f"otp:{i}", 80, "accepted")
        await m.reserve("ntf:0", 80, "notice")
        await m.reserve("ntf:1", 80, "notice")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("ntf:2", 80, "notice")
        assert e.value.detail["refusal"] == "message_cap"

    async def test_spend_settled_with_no_reservation_counts_against_notices_so_it_never_eats_the_otp_reserve(self):
        m = await self.meter(budget_cents=1000, message_cap=100, notice_share_pct=70)
        await m.settle("never-reserved", 700, "accepted")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("ntf:0", 80, "notice")
        assert e.value.detail["refusal"] == "notice_share"
        await m.reserve("otp:0", 80, "otp")

    async def test_otp_stops_at_its_share_of_the_budget_so_a_login_flood_cannot_silence_every_notice(self):
        m = await self.meter(budget_cents=1000, message_cap=100, otp_share_pct=80)
        for i in range(10):
            await m.reserve(f"otp:{i}", 80, "otp")
        for i in range(5):
            await m.settle(f"otp:{i}", 80, "accepted")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("otp:10", 80, "otp")
        assert e.value.detail["refusal"] == "otp_share", "OTP's own spend and open reservations are 800 of 800"
        await m.reserve("ntf:0", 80, "notice")
        await m.settle("otp:9", 0, "temporary")
        await m.reserve("otp:10", 80, "otp")
        await m.reserve("ntf:1", 80, "notice")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("otp:11", 80, "otp")
        assert e.value.detail["refusal"] == "budget", "960 in all, so the budget is named before the OTP share"

    async def test_otp_stops_at_its_share_of_the_message_cap_too(self):
        m = await self.meter(budget_cents=100_000, message_cap=10, otp_share_pct=80)
        for i in range(8):
            await m.reserve(f"otp:{i}", 80, "otp")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("otp:8", 80, "otp")
        assert e.value.detail["refusal"] == "otp_share"
        await m.reserve("ntf:0", 80, "notice")
        await m.reserve("ntf:1", 80, "notice")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("ntf:2", 80, "notice")
        assert e.value.detail["refusal"] == "message_cap"

    async def test_spend_settled_with_no_reservation_never_counts_against_the_otp_share(self):
        m = await self.meter(budget_cents=1000, message_cap=100, otp_share_pct=80)
        await m.settle("never-reserved", 900, "accepted")
        await m.reserve("otp:0", 80, "otp")

    async def test_concurrent_reserves_never_overrun_the_budget(self):
        m = await self.meter(budget_cents=1000, message_cap=100)
        await m.reserve(KEY + ":otp", 600, "otp")
        results = await asyncio.gather(
            *(m.reserve(f"{KEY}:{i}", 80, "notice") for i in range(20)), return_exceptions=True
        )
        assert sum(r is None for r in results) == 5
        assert {r.detail["refusal"] for r in results if r is not None} == {"budget"}

    async def test_concurrent_reserves_never_overrun_the_otp_share(self):
        m = await self.meter(budget_cents=1000, message_cap=100, otp_share_pct=80)
        results = await asyncio.gather(*(m.reserve(f"{KEY}:{i}", 80, "otp") for i in range(20)), return_exceptions=True)
        assert sum(r is None for r in results) == 10
        assert {r.detail["refusal"] for r in results if r is not None} == {"otp_share"}

    async def test_concurrent_reserves_of_one_key_hold_one_reservation(self):
        m = await self.meter(budget_cents=2 * 80, message_cap=100)
        results = await asyncio.gather(*(m.reserve(KEY, 80, "otp") for _ in range(10)), return_exceptions=True)
        assert all(r is None for r in results)
        await m.reserve(KEY + ":2", 80, "notice")
        with pytest.raises(BudgetExceeded):
            await m.reserve(KEY + ":3", 80, "notice")

    async def test_healthcheck_is_truthful(self):
        m = await self.meter(budget_cents=1000, message_cap=100)
        health = await m.healthcheck()
        assert health.ok and health.adapter


class SecurityReserveContract:
    """Every CostMeter that sends `security` passes this. A subclass supplies `security_meter`, a meter on a fresh
    operating day with the limits, the notice share and the security reserve."""

    async def security_meter(
        self, budget_cents: int, message_cap: int, notice_share_pct: int, security_reserve_pct: int
    ) -> CostMeter:
        raise NotImplementedError

    async def test_a_notice_storm_still_leaves_room_for_a_security_text_in_cents(self):
        m = await self.security_meter(budget_cents=1000, message_cap=100, notice_share_pct=70, security_reserve_pct=5)
        for i in range(13):
            await m.reserve(f"ntf:{i}", 50, "notice")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("ntf:13", 50, "notice")
        assert e.value.detail["refusal"] == "notice_share", "650 is the share less the reserve"
        await m.reserve("sec:0", 50, "security")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("sec:1", 50, "security")
        assert e.value.detail["refusal"] == "notice_share", "700 is the whole notice share"
        await m.reserve("otp:0", 50, "otp")

    async def test_a_notice_storm_still_leaves_room_for_security_texts_in_messages(self):
        m = await self.security_meter(
            budget_cents=1_000_000, message_cap=100, notice_share_pct=70, security_reserve_pct=5
        )
        for i in range(65):
            await m.reserve(f"ntf:{i}", 80, "notice")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("ntf:65", 80, "notice")
        assert e.value.detail["refusal"] == "notice_share"
        for i in range(5):
            await m.reserve(f"sec:{i}", 80, "security")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("sec:5", 80, "security")
        assert e.value.detail["refusal"] == "notice_share"
        for i in range(10):
            await m.reserve(f"otp:{i}", 80, "otp")

    async def test_security_texts_count_as_non_otp_use_so_they_shrink_the_notices_room(self):
        m = await self.security_meter(
            budget_cents=1_000_000, message_cap=100, notice_share_pct=70, security_reserve_pct=5
        )
        for i in range(5):
            await m.reserve(f"sec:{i}", 80, "security")
        for i in range(60):
            await m.reserve(f"ntf:{i}", 80, "notice")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("ntf:60", 80, "notice")
        assert e.value.detail["refusal"] == "notice_share"

    async def test_the_whole_budget_still_binds_a_security_text(self):
        m = await self.security_meter(budget_cents=1000, message_cap=100, notice_share_pct=70, security_reserve_pct=5)
        for i in range(12):
            await m.reserve(f"otp:{i}", 50, "otp")
        for i in range(8):
            await m.reserve(f"ntf:{i}", 50, "notice")
        with pytest.raises(BudgetExceeded) as e:
            await m.reserve("sec:0", 50, "security")
        assert e.value.detail["refusal"] == "budget", "600 of OTP and 400 of notices; 50 more passes 1000"
