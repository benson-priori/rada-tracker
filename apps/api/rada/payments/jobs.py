from datetime import date, timedelta

from rada.core.db import Db
from rada.core.records import from_row, from_rows
from rada.payments.models import InboxRun, Invariant


class PaymentsJobs:
    """The `rada_worker` money jobs: turn parsed inbox rows into payments, and report the day's invariants."""

    def __init__(self, db: Db):
        self.db = db

    async def process_inbox(self, limit: int = 200, settle: timedelta | None = None) -> InboxRun:
        args = (limit,) if settle is None else (limit, settle)
        return from_row(InboxRun, await self.db.call_one("payments.job_process_inbox", *args))

    async def invariants(self, day: date | None = None) -> list[Invariant]:
        return from_rows(Invariant, await self.db.call("payments.job_invariants", day))
