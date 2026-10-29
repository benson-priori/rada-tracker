from datetime import timedelta

from rada.core.db import Db


class CoreJobs:
    """The `rada_worker` housekeeping of the core schema."""

    def __init__(self, db: Db):
        self.db = db

    async def prune_events(self, *, keep: timedelta, limit: int = 10_000) -> int:
        """Deletes at most `limit` delivered outbox events older than `keep`; unacked and parked events are kept.
        Returns the count, so the caller repeats while it equals `limit`."""
        return int(await self.db.call_value("core.job_prune_events", keep, limit))
