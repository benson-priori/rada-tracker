from collections.abc import Mapping
from datetime import date, datetime, time
from uuid import UUID

from rada.alerts.models import Alert, AlertFilter, AlertRules, AlertSwitch, BudgetStatus, Notification
from rada.core.db import Db
from rada.core.records import from_row, from_row_or_none, from_rows, jsonb


class AlertsStore:
    """The `rada_api` alerts procedures: a tenant's alerts and what was sent about them, the two human actions on
    an alert, and the staff settings that bound SMS (quiet hours, caps, the daily budget). Reserving and settling
    the budget is the SMS meter's (`rada.adapters.sms`), not this store's."""

    def __init__(self, db: Db):
        self.db = db

    async def list_for_tenant(self, actor: UUID, tenant: UUID, filter: AlertFilter | None = None) -> list[Alert]:
        return from_rows(Alert, await self.db.call("alerts.list_for_tenant", actor, tenant, jsonb(filter)))

    async def alert_get(self, actor: UUID, tenant: UUID, alert: UUID) -> Alert:
        return from_row(Alert, await self.db.call_one("alerts.alert_get", actor, tenant, alert))

    async def acknowledge(self, actor: UUID, tenant: UUID, alert: UUID) -> Alert:
        return from_row(Alert, await self.db.call_one("alerts.acknowledge", actor, tenant, alert))

    async def resolve(self, actor: UUID, tenant: UUID, alert: UUID, note: str | None = None) -> Alert:
        return from_row(Alert, await self.db.call_one("alerts.resolve", actor, tenant, alert, note))

    async def preferences(self, actor: UUID, tenant: UUID) -> list[AlertSwitch]:
        """The caller's own switches in this fleet, one per kind a member may turn off; on unless turned off."""
        return from_rows(AlertSwitch, await self.db.call("alerts.preferences_get", actor, tenant))

    async def preferences_set(self, actor: UUID, tenant: UUID, switches: Mapping[str, bool]) -> list[AlertSwitch]:
        """Sets the named switches of the caller's own membership and returns them all."""
        rows = await self.db.call("alerts.preferences_set", actor, tenant, jsonb(dict(switches)))
        return from_rows(AlertSwitch, rows)

    async def rules(self, actor: UUID) -> AlertRules:
        return from_row(AlertRules, await self.db.call_one("alerts.rules_get", actor))

    async def rules_set(self, actor: UUID, expected_version: int, rules: Mapping[str, object]) -> AlertRules:
        """Staff with `platform_settings`. Every threshold is named; a newer version answers 409 `rules_stale`."""
        row = await self.db.call_one("alerts.rules_set", actor, expected_version, jsonb(dict(rules)))
        return from_row(AlertRules, row)

    async def notifications_list(
        self,
        actor: UUID,
        tenant: UUID,
        since: datetime | None = None,
        limit: int = 100,
        before: int | None = None,
    ) -> list[Notification]:
        rows = await self.db.call("alerts.notifications_list", actor, tenant, since, limit, before)
        return from_rows(Notification, rows)

    async def quiet_hours_set(self, actor: UUID, start: time, end: time) -> None:
        """Nairobi local times; equal times switch quiet hours off."""
        await self.db.call_value("alerts.quiet_hours_set", actor, start, end)

    async def tenant_cap_set(self, actor: UUID, tenant: UUID, sms_daily_cap: int | None) -> None:
        """0 silences SMS for the tenant; None removes the override."""
        await self.db.call_value("alerts.tenant_cap_set", actor, tenant, sms_daily_cap)

    async def auto_zones_hold_set(self, actor: UUID, days: int) -> None:
        """Staff with `platform_settings`. Days (0..30) a tenant's payment alerts notify nobody after its first
        automatic zones; 0 switches the hold off."""
        await self.db.call_value("alerts.auto_zones_hold_set", actor, days)

    async def sms_budget_set(
        self,
        actor: UUID,
        *,
        budget_cents: int,
        message_cap: int,
        tenant_daily_cap: int,
        notice_share_pct: int,
        otp_share_pct: int,
        security_reserve_pct: int | None = None,
    ) -> None:
        """Staff with `platform_settings`. `otp_share_pct` (50..90) caps OTP's share of the day's cents and messages.
        `security_reserve_pct` (1..20, below the notice share) is the slice of it only security texts may use; None
        keeps the current reserve."""
        args = (actor, budget_cents, message_cap, tenant_daily_cap, notice_share_pct, otp_share_pct)
        if security_reserve_pct is None:
            await self.db.call_value("alerts.sms_budget_set", *args)
        else:
            await self.db.call_value("alerts.sms_budget_set_v2", *args, security_reserve_pct)

    async def sms_budget_status(self, day: date | None = None) -> BudgetStatus | None:
        return from_row_or_none(BudgetStatus, await self.db.call_one("alerts.sms_budget_status", day))
