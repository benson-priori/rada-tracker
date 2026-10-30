from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_row_or_none, from_rows


@dataclass(frozen=True, slots=True)
class CountersPruned:
    hits: int
    budgets: int


@dataclass(frozen=True, slots=True)
class PhoneChangeNotice:
    """Full numbers: keep them out of logs and events."""

    old_phone: str
    new_phone: str
    completed_at: datetime


@dataclass(frozen=True, slots=True)
class AlertRecipient:
    """Full numbers: keep them out of logs and events. `phone` is None for a staff member with none on file."""

    user_id: UUID
    phone: str | None


class IdentityJobs:
    """The `rada_worker` housekeeping of the identity schema."""

    def __init__(self, db: Db):
        self.db = db

    async def prune_rate_limits(self, *, keep: timedelta = timedelta(days=1), limit: int = 10_000) -> CountersPruned:
        """Deletes at most `limit` rate-limit hits older than `keep` and as many per-day budgets of days that ended
        before it; `keep` is 1 to 30 days, since a shorter one would reopen a live daily limit. The caller repeats
        while either count equals `limit`."""
        return from_row(CountersPruned, await self.db.call_one("identity.job_prune_rate_limits", keep, limit))

    async def prune_login_events(self, *, keep: timedelta, limit: int = 10_000) -> int:
        """Deletes at most `limit` login events older than `keep` (30 to 730 days) and returns the count, so the
        caller repeats while it equals `limit`."""
        return int(await self.db.call_value("identity.job_prune_login_events", keep, limit))

    async def phone_change_notice(self, user: UUID) -> PhoneChangeNotice | None:
        """The user's last completed phone change: the number it replaced and the one in use now. None when there is
        none on file."""
        return from_row_or_none(PhoneChangeNotice, await self.db.call_one("identity.phone_change_notice", user))

    async def security_alert_recipients(self, users: Sequence[UUID] | None) -> list[AlertRecipient]:
        """The active staff among `users`, or every active super when None, by user id. Other ids are dropped."""
        rows = await self.db.call("identity.security_alert_recipients", None if users is None else list(users))
        return from_rows(AlertRecipient, rows)
