from datetime import date
from uuid import UUID

from rada.billing.models import Account, Allocation, CreditNote, Invoice, InvoiceLine, Package, SubscriptionChange
from rada.core.db import Db
from rada.core.records import from_row, from_rows


class BillingStore:
    """The billing reads an owner (`billing_manage`) and staff (`customers_view`) share, and the owner's one change:
    the package. Each procedure decides who may call it; another tenant's invoice is `NotFound`, never `Forbidden`."""

    def __init__(self, db: Db):
        self.db = db

    async def features_for(self, actor: UUID, tenant: UUID) -> list[str]:
        """The keys on now, so a screen can hide what the procedures would refuse anyway."""
        return list(await self.db.call_value("billing.features_for", actor, tenant))

    async def packages_list(self, actor: UUID) -> list[Package]:
        return from_rows(Package, await self.db.call("billing.packages_list", actor))

    async def account_get(self, actor: UUID, tenant: UUID) -> Account:
        return from_row(Account, await self.db.call_one("billing.account_get", actor, tenant))

    async def invoices_list(
        self, actor: UUID, tenant: UUID, before_boundary_on: date | None = None, limit: int = 24
    ) -> list[Invoice]:
        """Newest first; the next page is before the last row's `boundary_on`."""
        rows = await self.db.call("billing.invoices_list", actor, tenant, before_boundary_on, limit)
        return from_rows(Invoice, rows)

    async def invoice_get(self, actor: UUID, tenant: UUID, invoice: UUID) -> Invoice:
        return from_row(Invoice, await self.db.call_one("billing.invoice_get", actor, tenant, invoice))

    async def invoice_lines(self, actor: UUID, tenant: UUID, invoice: UUID) -> list[InvoiceLine]:
        return from_rows(InvoiceLine, await self.db.call("billing.invoice_lines", actor, tenant, invoice))

    async def invoice_allocations(self, actor: UUID, tenant: UUID, invoice: UUID) -> list[Allocation]:
        return from_rows(Allocation, await self.db.call("billing.invoice_allocations", actor, tenant, invoice))

    async def invoice_credit_notes(self, actor: UUID, tenant: UUID, invoice: UUID) -> list[CreditNote]:
        return from_rows(CreditNote, await self.db.call("billing.invoice_credit_notes", actor, tenant, invoice))

    async def subscription_change(self, actor: UUID, tenant: UUID, package: str, version: int) -> SubscriptionChange:
        """From the tenant's next period, or at once during the trial; a repeat replaces the pending choice. The API
        asks the owner for a step-up first."""
        row = await self.db.call_one("billing.subscription_change", actor, tenant, package, version)
        return from_row(SubscriptionChange, row)
