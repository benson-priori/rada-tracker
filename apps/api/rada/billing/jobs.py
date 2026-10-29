import json
from collections.abc import Sequence
from datetime import datetime

from rada.adapters.payments import StatementLine
from rada.billing.models import (
    InvariantCheck,
    IssueRun,
    PullRange,
    ReceiptsRun,
    RemindersRun,
    StatementStored,
    VerifyRun,
)
from rada.core.db import Db
from rada.core.records import from_row, from_rows

STATEMENT_PAGE_MAX = 1000


class BillingJobs:
    """The `rada_worker` billing jobs. Each is bounded by `limit` and safe to repeat; the database decides what is
    due, so a late or doubled run issues nothing twice. `as_of` is None for the database's now."""

    def __init__(self, db: Db):
        self.db = db

    async def issue_invoices(self, limit: int = 50, as_of: datetime | None = None) -> IssueRun:
        args = (limit,) if as_of is None else (limit, as_of)
        return from_row(IssueRun, await self.db.call_one("billing.job_issue_invoices", *args))

    async def apply_receipts(self, limit: int = 50) -> ReceiptsRun:
        return from_row(ReceiptsRun, await self.db.call_one("billing.job_apply_receipts", limit))

    async def invoice_reminders(self, limit: int = 50, as_of: datetime | None = None) -> RemindersRun:
        args = (limit,) if as_of is None else (limit, as_of)
        return from_row(RemindersRun, await self.db.call_one("billing.job_invoice_reminders", *args))

    async def invariants(self) -> list[InvariantCheck]:
        return from_rows(InvariantCheck, await self.db.call("billing.job_invariants"))

    async def pull_window(self, as_of: datetime | None = None) -> list[PullRange]:
        """One range per paybill to pull, none while M-Pesa verification is off."""
        args = () if as_of is None else (as_of,)
        return from_rows(PullRange, await self.db.call("billing.pull_window", *args))

    async def statement_record(self, shortcode: str, lines: Sequence[StatementLine]) -> StatementStored:
        """Stores one page of at most `STATEMENT_PAGE_MAX` pulled lines, all or nothing."""
        page = json.dumps([_line(line) for line in lines], separators=(",", ":"))
        return from_row(StatementStored, await self.db.call_one("billing.statement_record", shortcode, page))

    async def statement_pulled(self, shortcode: str, through: datetime) -> datetime:
        """Marks the paybill pulled whole up to `through`, only after every page of the range is stored."""
        return await self.db.call_value("billing.statement_pulled", shortcode, through)

    async def verify_receipts(self, limit: int = 50, as_of: datetime | None = None) -> VerifyRun:
        args = (limit,) if as_of is None else (limit, as_of)
        return from_row(VerifyRun, await self.db.call_one("billing.job_verify_receipts", *args))


def _line(line: StatementLine) -> dict[str, object]:
    return {
        "trans_id": line.trans_id,
        "amount_cents": line.amount_cents,
        "trx_at": line.trx_at.isoformat(),
        "bill_ref": line.bill_ref,
        "kind": line.kind,
    }
