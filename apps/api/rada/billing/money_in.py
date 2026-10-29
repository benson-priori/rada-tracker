from datetime import date, datetime
from typing import Literal
from uuid import UUID

from rada.billing.models import Movement, MpesaDay, Receipt, Reconciliation, StatementDay
from rada.core.db import Db
from rada.core.records import from_row, from_rows


class MoneyIn:
    """Staff's hand on money paid to Rada (`customer_billing_edit`, the held list `customers_view`): cash and bank
    receipts, a missed M-Pesa confirmation, assigning and reassigning a receipt, refunds, and the daily M-Pesa
    reconciliation. Every movement goes through the approval engine and answers with a `Movement`. Payer-typed
    text comes back with control and bidi characters as `<U+XXXX>` marks: render it as text, never as HTML."""

    def __init__(self, db: Db):
        self.db = db

    async def receipt_record(
        self,
        actor: UUID,
        tenant: UUID,
        method: Literal["cash", "bank"],
        reference: str,
        amount_cents: int,
        paid_on: date,
        note: str | None,
    ) -> Movement:
        args = (actor, tenant, method, reference, amount_cents, paid_on, note)
        return from_row(Movement, await self.db.call_one("billing.receipt_record", *args))

    async def collection_record(
        self,
        actor: UUID,
        shortcode: str,
        trans_id: str,
        amount_cents: int,
        trans_time: datetime,
        account_ref: str | None,
        reason: str,
    ) -> Movement:
        """An M-Pesa payment into Rada's shortcode whose confirmation never arrived, from the statement."""
        args = (actor, shortcode, trans_id, amount_cents, trans_time, account_ref, reason)
        return from_row(Movement, await self.db.call_one("billing.collection_record", *args))

    async def receipt_assign(self, actor: UUID, receipt: UUID, tenant: UUID, version: int) -> Movement:
        row = await self.db.call_one("billing.receipt_assign", actor, receipt, tenant, version)
        return from_row(Movement, row)

    async def receipt_reassign(self, actor: UUID, receipt: UUID, tenant: UUID, reason: str, version: int) -> Movement:
        row = await self.db.call_one("billing.receipt_reassign", actor, receipt, tenant, reason, version)
        return from_row(Movement, row)

    async def receipt_verify(self, actor: UUID, receipt: UUID, reason: str, version: int) -> Movement:
        """Staff verification of an M-Pesa receipt the statement could not verify. It always waits for a second
        staff member, so the answer is `Movement(None, approval_id)`."""
        row = await self.db.call_one("billing.receipt_verify", actor, receipt, reason, version)
        return from_row(Movement, row)

    async def refund_record(self, actor: UUID, receipt: UUID, amount_cents: int, mpesa_reference: str) -> Movement:
        row = await self.db.call_one("billing.refund_record", actor, receipt, amount_cents, mpesa_reference)
        return from_row(Movement, row)

    async def mpesa_receipts_for_day(
        self, actor: UUID, day: date, after_trans_id: str | None = None, limit: int = 500
    ) -> list[MpesaDay]:
        """One Nairobi calendar day by TransID, for comparing with the statement line by line."""
        rows = await self.db.call("billing.mpesa_receipts_for_day", actor, day, after_trans_id, limit)
        return from_rows(MpesaDay, rows)

    async def statement_lines_for_day(
        self, actor: UUID, day: date, after_trans_id: str | None = None, limit: int = 500
    ) -> list[StatementDay]:
        """The same day of Rada's pulled paybill statement by TransID, to set beside `mpesa_receipts_for_day`."""
        rows = await self.db.call("billing.statement_lines_for_day", actor, day, after_trans_id, limit)
        return from_rows(StatementDay, rows)

    async def reconciliation_record(
        self,
        actor: UUID,
        day: date,
        statement_receipts: int,
        statement_amount_cents: int,
        note: str | None,
    ) -> Reconciliation:
        args = (actor, day, statement_receipts, statement_amount_cents, note)
        return from_row(Reconciliation, await self.db.call_one("billing.reconciliation_record", *args))

    async def receipts_held_list(
        self,
        actor: UUID,
        after_received_at: datetime | None = None,
        after_id: UUID | None = None,
        limit: int = 50,
    ) -> list[Receipt]:
        rows = await self.db.call("billing.receipts_held_list", actor, after_received_at, after_id, limit)
        return from_rows(Receipt, rows)
