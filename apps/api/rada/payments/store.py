from datetime import date
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_row_or_none, from_rows
from rada.payments.models import CashHandin, Hesabu, Payment


class PaymentsStore:
    """The `rada_api` money reads and the three human corrections: assign, reverse, cash hand-in."""

    def __init__(self, db: Db):
        self.db = db

    async def list_for_day(self, actor: UUID, tenant: UUID, day: date, vehicle: UUID | None = None) -> list[Payment]:
        return from_rows(Payment, await self.db.call("payments.list_for_day", actor, tenant, day, vehicle))

    async def unmatched_list(
        self, actor: UUID, tenant: UUID | None = None, limit: int = 100, offset: int = 0, q: str | None = None
    ) -> list[Payment]:
        return from_rows(Payment, await self.db.call("payments.unmatched_list", actor, tenant, limit, offset, q))

    async def unmatched_count(self, actor: UUID, tenant: UUID | None = None, q: str | None = None) -> int:
        return int(await self.db.call_value("payments.unmatched_count", actor, tenant, q))

    async def assign_unmatched(self, actor: UUID, tenant: UUID, payment: UUID, trip: UUID, reason: str) -> Payment:
        row = await self.db.call_one("payments.assign_unmatched", actor, tenant, payment, trip, reason)
        return from_row(Payment, row)

    async def mark_reversed(self, actor: UUID, payment: UUID, reason: str) -> Payment:
        return from_row(Payment, await self.db.call_one("payments.mark_reversed", actor, payment, reason))

    async def cash_handin_get(self, actor: UUID, tenant: UUID, vehicle: UUID, day: date) -> CashHandin | None:
        row = await self.db.call_one("payments.cash_handin_get", actor, tenant, vehicle, day)
        return from_row_or_none(CashHandin, row)

    async def cash_handin_set(
        self,
        actor: UUID,
        tenant: UUID,
        vehicle: UUID,
        day: date,
        amount_cents: int,
        *,
        note: str | None,
        expected_version: int | None,
    ) -> CashHandin:
        """Replaces the day's hand-in, stating the version read with `cash_handin_get` (None when it found no row),
        so a second person's correction is refused (`Conflict cash_handin_version`) rather than overwritten."""
        row = await self.db.call_one(
            "payments.cash_handin_set", actor, tenant, vehicle, day, amount_cents, note, expected_version
        )
        return from_row(CashHandin, row)

    async def hesabu(
        self,
        actor: UUID,
        tenant: UUID,
        day: date,
        limit: int | None = None,
        offset: int = 0,
        q: str | None = None,
    ) -> list[Hesabu]:
        return from_rows(Hesabu, await self.db.call("payments.hesabu", actor, tenant, day, limit, offset, q))

    async def hesabu_count(self, actor: UUID, tenant: UUID, day: date, q: str | None = None) -> int:
        return int(await self.db.call_value("payments.hesabu_count", actor, tenant, day, q))
