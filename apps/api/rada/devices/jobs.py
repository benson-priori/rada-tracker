from dataclasses import dataclass
from datetime import datetime

from rada.core.db import Db
from rada.core.records import from_rows


@dataclass(frozen=True, slots=True)
class PartitionStatus:
    relation: str
    partitions: int
    months_ahead: int
    default_rows: int


class DeviceJobs:
    """The `rada_worker` housekeeping of what the listener writes: telemetry partitions, retention and the rejected
    connections log. Every window is the worker's schedule setting, stated at the call."""

    def __init__(self, db: Db):
        self.db = db

    async def ensure_partitions(self, *, months_ahead: int) -> int:
        """Creates the monthly partitions still missing; returns how many it created."""
        return int(await self.db.call_value("telemetry.job_ensure_partitions", months_ahead))

    async def apply_retention(self, *, keep_months: int, keep_raw_months: int) -> int:
        """Drops whole partitions past retention; returns how many it dropped. Device events go by
        `prune_device_events`."""
        return int(await self.db.call_value("telemetry.job_apply_retention", keep_months, keep_raw_months))

    async def prune_device_events(self, *, keep_months: int, limit: int = 10_000) -> int:
        """Deletes at most `limit` device events older than the positions' retention; returns the count, so the
        caller repeats while it equals `limit`."""
        return int(await self.db.call_value("telemetry.job_prune_device_events", keep_months, limit))

    async def partition_status(self) -> list[PartitionStatus]:
        """Per partitioned relation: how far ahead partitions exist, and rows that fell into the default partition,
        which means a month was not created in time."""
        return from_rows(PartitionStatus, await self.db.call("telemetry.partition_status"))

    async def prune_rejected(self, *, older_than: datetime, limit: int = 10_000) -> int:
        """Deletes at most `limit` rejected-connection rows not seen since `older_than`, oldest first; returns the
        count, so the caller repeats while it equals `limit`."""
        return int(await self.db.call_value("devices.job_prune_rejected", older_than, limit))
