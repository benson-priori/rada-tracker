"""The CostMeter contract against the real `alerts.sms_budget_*` procedures, as `rada_api`, on the test database.

Each case starts a clean operating day. The limits are set the way an operator sets them, through
`alerts.sms_budget_set` as the bootstrap staff actor. That setter keeps the day's spend on purpose, so the
superuser fixture also empties the day and its reservations (test set-up only; the meter itself reaches the
database through procedures).
"""

from uuid import UUID

import pytest

from rada.adapters.sms.meter import CostMeter
from rada.adapters.sms.pg_meter import PgCostMeter
from tests.adapters.sms.meter_contract import CostMeterContract

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")
TENANT_DAILY_CAP = 50
SEEDED = (50_000, 500, 70, 80)


class TestPgCostMeterContract(CostMeterContract):
    @pytest.fixture(autouse=True)
    async def _database(self, api_db, admin):
        self.db, self.admin = api_db, admin
        yield
        await self._fresh_day(*SEEDED)

    async def _fresh_day(self, budget_cents: int, message_cap: int, notice_share_pct: int, otp_share_pct: int) -> None:
        await self.admin.execute("delete from alerts.sms_reservations")
        await self.admin.execute("delete from alerts.sms_days")
        await self.db.call_value(
            "alerts.sms_budget_set",
            BOOTSTRAP,
            budget_cents,
            message_cap,
            TENANT_DAILY_CAP,
            notice_share_pct,
            otp_share_pct,
        )

    async def meter(
        self, budget_cents: int, message_cap: int, notice_share_pct: int = 70, otp_share_pct: int = 80
    ) -> CostMeter:
        await self._fresh_day(budget_cents, message_cap, notice_share_pct, otp_share_pct)
        return PgCostMeter(self.db)

    async def totals(self, meter: CostMeter) -> tuple[int, int]:
        row = await self.db.call_one("alerts.sms_budget_status")
        return int(row["spent_cents"]), int(row["messages"])

    async def test_health_reports_the_real_limits_and_the_notice_share(self):
        m = await self.meter(budget_cents=1000, message_cap=100, notice_share_pct=60)
        await m.reserve("notif:health", 80, "otp")
        await m.settle("notif:health", 80, "accepted")
        health = await m.healthcheck()
        assert health.ok and health.detail == (
            "spent 80 of 1000 cents (OTP 80), 1 of 100 messages (OTP 1), 0 refused, notices up to 60%, OTP up to 80%"
        ), "a settled OTP moves the OTP counters, so the split ops pages on is real"
