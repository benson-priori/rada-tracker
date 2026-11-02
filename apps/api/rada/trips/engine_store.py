import json
from datetime import timedelta
from typing import Any
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_row_or_none, from_rows
from rada.trips.engine import Batch
from rada.trips.machine import MachineConfig
from rada.trips.models import Applied, EngineState, EngineWork, Refreshed


class EngineStore:
    """The `rada_worker` side of trips: the engine's durable state, the batch it writes, and the two trip jobs."""

    def __init__(self, db: Db):
        self.db = db

    async def work_list(self, limit: int = 100) -> list[EngineWork]:
        return from_rows(EngineWork, await self.db.call("trips.engine_work_list", limit))

    async def attempt_failed(self, vehicle: UUID) -> None:
        """Sends a vehicle whose batch failed to the back of the work list; its state and cursor stay as they were."""
        await self.db.call_value("trips.engine_attempt_failed", vehicle)

    async def state(self, vehicle: UUID) -> EngineState | None:
        return from_row_or_none(EngineState, await self.db.call_one("trips.engine_state_get", vehicle))

    async def apply(self, vehicle: UUID, batch: Batch) -> Applied:
        row = await self.db.call_one(
            "trips.engine_apply",
            vehicle,
            _json(batch.state),
            batch.cursor_time,
            batch.cursor_seq,
            batch.engine_version,
            _json(batch.trips),
            _json(batch.events),
            _json(batch.excursions),
        )
        return from_row(Applied, row)

    async def thresholds(self) -> MachineConfig:
        """The state machine's thresholds in force. Read once per pass, so a staff change applies from the next."""
        return MachineConfig.from_thresholds(await self.db.call_one("trips.thresholds_active"))

    async def refresh_expected_takings(self, days: int = 28, min_n: int = 5, limit: int = 10_000) -> Refreshed:
        """Republishes what each route usually takes and stamps at most `limit` trips with it, so call it again
        while `stamped` equals `limit`."""
        row = await self.db.call_one("trips.job_refresh_expected_takings", days, min_n, limit)
        return from_row(Refreshed, row)

    async def close_stale_trips(self, older_than: timedelta = timedelta(hours=6)) -> int:
        return await self.db.call_value("trips.job_close_stale_trips", older_than)


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), allow_nan=False)
