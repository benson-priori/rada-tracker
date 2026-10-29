from datetime import date, datetime, time
from uuid import UUID

from rada.billing.models import (
    Invoice,
    Movement,
    Package,
    PreviewLine,
    PreviewPage,
    SetAside,
    SetAsideKind,
    Settings,
    TenantPrice,
)
from rada.core.db import Db
from rada.core.records import from_row, from_rows


class BillingAdmin:
    """Rada staff's billing controls: packages and their terms, tenant prices, the settings row, invoice changes,
    set-aside work and the preview of the next issue. Each procedure checks its own staff permission
    (`packages_edit`, `customer_billing_edit`, `platform_settings`); money that moves goes through the approval
    engine and answers with a `Movement`."""

    def __init__(self, db: Db):
        self.db = db

    async def settings_get(self, actor: UUID) -> Settings:
        return from_row(Settings, await self.db.call_one("billing.settings_get", actor))

    async def settings_set(
        self,
        actor: UUID,
        *,
        trial_days: int,
        reminder_days: list[int],
        pause_after_days: int,
        reminder_at: time,
        mark_days: int,
        flag_bound_cents: int,
        new_lookback_days: int,
        version: int,
    ) -> int:
        """Every field is required, so an unsent field never resets; returns the new version."""
        return await self.db.call_value(
            "billing.settings_set",
            actor,
            trial_days,
            reminder_days,
            pause_after_days,
            reminder_at,
            mark_days,
            flag_bound_cents,
            new_lookback_days,
            version,
        )

    async def billing_from_set(self, actor: UUID, at: datetime, reason: str, version: int) -> int:
        """Go-live; once it is within `issue_settle` of now it never moves (`Conflict billing_started`)."""
        return await self.db.call_value("billing.billing_from_set", actor, at, reason, version)

    async def verify_mpesa_set(self, actor: UUID, on: bool, reason: str, version: int) -> int:
        return await self.db.call_value("billing.verify_mpesa_set", actor, on, reason, version)

    async def package_upsert(
        self,
        actor: UUID,
        code: str,
        name: str,
        rank: int,
        sort_order: int,
        active: bool,
        version: int | None = None,
    ) -> Package:
        """A None version creates the package. The rank is fixed once created: an update passes the rank it read."""
        row = await self.db.call_one("billing.package_upsert", actor, code, name, rank, sort_order, active, version)
        return from_row(Package, row)

    async def package_terms_set(
        self,
        actor: UUID,
        code: str,
        price_cents: int,
        period_days: int,
        due_days: int,
        from_at: datetime | None = None,
    ) -> datetime:
        """From `from_at` (None is now); returns the instant used. Tenants take new terms from their next period."""
        args = (actor, code, price_cents, period_days, due_days, from_at)
        return await self.db.call_value("billing.package_terms_set", *args)

    async def package_feature_set(self, actor: UUID, code: str, feature: str, on: bool) -> None:
        await self.db.call_value("billing.package_feature_set", actor, code, feature, on)

    async def tenant_price_set(
        self,
        actor: UUID,
        tenant: UUID,
        package: str,
        price_cents: int | None,
        reason: str,
        from_at: datetime | None = None,
    ) -> datetime:
        """A None price clears the override, so the package's terms apply again from `from_at`."""
        args = (actor, tenant, package, price_cents, reason, from_at)
        return await self.db.call_value("billing.tenant_price_set", *args)

    async def tenant_prices_list(self, actor: UUID, tenant: UUID) -> list[TenantPrice]:
        return from_rows(TenantPrice, await self.db.call("billing.tenant_prices_list", actor, tenant))

    async def invoice_extend(self, actor: UUID, invoice: UUID, due_on: date, reason: str, version: int) -> Invoice:
        """Later due dates only; settling the account afterwards can lift a pause."""
        row = await self.db.call_one("billing.invoice_extend", actor, invoice, due_on, reason, version)
        return from_row(Invoice, row)

    async def credit_note_create(self, actor: UUID, invoice: UUID, amount_cents: int, reason: str) -> Movement:
        row = await self.db.call_one("billing.credit_note_create", actor, invoice, amount_cents, reason)
        return from_row(Movement, row)

    async def set_aside_list(
        self, actor: UUID, after_kind: SetAsideKind | None = None, after_ref: str | None = None, limit: int = 50
    ) -> list[SetAside]:
        return from_rows(SetAside, await self.db.call("billing.set_aside_list", actor, after_kind, after_ref, limit))

    async def set_aside_clear(self, actor: UUID, kind: SetAsideKind, ref: str) -> None:
        """Retries a set-aside account or payment now, after a fix."""
        await self.db.call_value("billing.set_aside_clear", actor, kind, ref)

    async def preview_next(
        self,
        actor: UUID,
        from_: date,
        to: date,
        after_boundary_on: date | None = None,
        after_tenant: UUID | None = None,
        limit: int = 50,
    ) -> PreviewPage:
        """The lines each account would be issued at its next boundary in [from_, to), at most 31 days; `limit`
        counts accounts (1 to 100), and every line of an account taken comes back."""
        args = (actor, from_, to, after_boundary_on, after_tenant, limit)
        return PreviewPage.of(from_rows(PreviewLine, await self.db.call("billing.preview_next", *args)), limit)
