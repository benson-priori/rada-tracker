"""The CostMeter contract against the real `alerts.sms_budget_*` procedures, on the test database.

OTP and notices reserve as `rada_api`. Security texts reserve as `rada_worker`, the only role granted
`alerts.sms_budget_reserve_security`, the way the worker sends them. Each case starts a clean operating day. The
limits and the security reserve are set the way an operator sets them, through `alerts.sms_budget_set_v2` as the
bootstrap staff actor. That setter keeps the day's spend on purpose, so the superuser fixture also empties the day
and its reservations (test set-up only; the meter itself reaches the database through procedures).
"""

from uuid import UUID

import pytest

from rada.adapters.sms.meter import CostMeter, MeterUnavailable, Outcome, Purpose
from rada.adapters.sms.pg_meter import PgCostMeter
from rada.core.errors import GrantMissing, Invalid
from tests.adapters.sms.meter_contract import CostMeterContract, SecurityReserveContract

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")
TENANT_DAILY_CAP = 50
SEEDED = (50_000, 500, 70, 80, 5)


class ByRole:
    """Each purpose reserves through the role that sends it: security as the worker, the rest as the API."""

    def __init__(self, api: PgCostMeter, worker: PgCostMeter):
        self.api, self.worker = api, worker

    async def reserve(self, key: str, estimated_cents: int, purpose: Purpose) -> None:
        await (self.worker if purpose == "security" else self.api).reserve(key, estimated_cents, purpose)

    async def settle(self, key: str, actual_cents: int | None, outcome: Outcome) -> None:
        await self.api.settle(key, actual_cents, outcome)

    async def healthcheck(self):
        return await self.api.healthcheck()


class TestPgCostMeterContract(CostMeterContract, SecurityReserveContract):
    @pytest.fixture(autouse=True)
    async def _database(self, api_db, worker_db, admin):
        self.db, self.worker_db, self.admin = api_db, worker_db, admin
        yield
        await self._fresh_day(*SEEDED)

    async def _fresh_day(
        self,
        budget_cents: int,
        message_cap: int,
        notice_share_pct: int,
        otp_share_pct: int,
        security_reserve_pct: int = 5,
    ) -> None:
        await self.admin.execute("delete from alerts.sms_reservations")
        await self.admin.execute("delete from alerts.sms_days")
        await self.db.call_value(
            "alerts.sms_budget_set_v2",
            BOOTSTRAP,
            budget_cents,
            message_cap,
            TENANT_DAILY_CAP,
            notice_share_pct,
            otp_share_pct,
            security_reserve_pct,
        )

    async def meter(
        self, budget_cents: int, message_cap: int, notice_share_pct: int = 70, otp_share_pct: int = 80
    ) -> CostMeter:
        await self._fresh_day(budget_cents, message_cap, notice_share_pct, otp_share_pct)
        return PgCostMeter(self.db)

    async def security_meter(
        self, budget_cents: int, message_cap: int, notice_share_pct: int, security_reserve_pct: int
    ) -> CostMeter:
        await self._fresh_day(budget_cents, message_cap, notice_share_pct, 80, security_reserve_pct)
        return ByRole(PgCostMeter(self.db), PgCostMeter(self.worker_db))

    async def totals(self, meter: CostMeter) -> tuple[int, int]:
        row = await self.db.call_one("alerts.sms_budget_status")
        return int(row["spent_cents"]), int(row["messages"])

    async def test_health_reports_the_real_limits_the_notice_share_and_the_security_reserve(self):
        await self._fresh_day(1000, 100, 60, 80, 10)
        m = PgCostMeter(self.db)
        await m.reserve("notif:health", 80, "otp")
        await m.settle("notif:health", 80, "accepted")
        health = await m.healthcheck()
        assert health.ok and health.detail == (
            "spent 80 of 1000 cents (OTP 80), 1 of 100 messages (OTP 1), 0 refused, notices up to 60%, OTP up to 80%, "
            "security reserve 10% (10 messages)"
        ), "a settled OTP moves the OTP counters, so the split ops pages on is real"

    async def test_only_the_workers_role_can_spend_the_security_reserve(self):
        await self._fresh_day(*SEEDED)
        with pytest.raises(GrantMissing):
            await self.db.call_one("alerts.sms_budget_reserve_security", "sec:api", 50)
        with pytest.raises(Invalid) as e:
            await self.db.call_one("alerts.sms_budget_reserve", "sec:api", 50, "security")
        assert e.value.code == "class_invalid"
        with pytest.raises(MeterUnavailable):
            await PgCostMeter(self.db).reserve("sec:api", 50, "security")
        assert (await self.db.call_one("alerts.sms_budget_status"))["reserved_count"] == 0

        await PgCostMeter(self.worker_db).reserve("sec:worker", 50, "security")
        assert (await self.db.call_one("alerts.sms_budget_status"))["reserved_count"] == 1
