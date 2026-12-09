import json
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_row_or_none, from_rows
from rada.trips.engine import Batch
from rada.trips.evaluation.rules import Adoption, Proposal
from rada.trips.machine import MachineConfig
from rada.trips.models import Applied, EngineBehind, EngineState, EngineWork, LearningTrip, Refreshed
from rada.trips.outings import NoiseConfig
from rada.trips.zones import Zone


class EngineStore:
    """The `rada_worker` side of trips: the engine's durable state, the batch it writes, and the trip jobs."""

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
        """The state machine's thresholds in force, version 3's own among them. Read once per pass, so a staff change
        applies from the next."""
        return NoiseConfig.from_thresholds(await self.db.call_one("trips.thresholds_active"))

    async def engine_version(self, tenant: UUID) -> int:
        """Which engine builds this tenant's trips. A tenant nobody has switched is on version 2, so a deploy changes
        no tenant's engine."""
        return await self.db.call_value("trips.engine_version_for", tenant)

    async def rules_in_force(self, tenant: UUID, at: datetime) -> Adoption | None:
        """The proposal the fleet adopted for `at` (`trips.rules_in_force_for`) with the termini it adds, read together,
        or none while the rules in force build its trips."""
        row = await self.db.call_one("trips.rules_in_force_for", tenant, at)
        if row is None:
            return None
        proposal = Proposal.from_row(
            {"version": row["proposal_version"], "engine_version": row["engine_version"], "overrides": row["overrides"]}
        )
        termini = row["termini"]
        return Adoption(proposal, _termini(json.loads(termini) if isinstance(termini, str) else termini))

    async def refresh_expected_takings(self, days: int = 28, min_n: int = 5, limit: int = 10_000) -> Refreshed:
        """Republishes what each route usually takes and stamps at most `limit` trips with it, so call it again
        while `stamped` equals `limit`."""
        row = await self.db.call_one("trips.job_refresh_expected_takings", days, min_n, limit)
        return from_row(Refreshed, row)

    async def close_stale_trips(self, older_than: timedelta = timedelta(hours=6)) -> int:
        return await self.db.call_value("trips.job_close_stale_trips", older_than)

    async def engine_behind(self, behind_for: timedelta = timedelta(minutes=30), limit: int = 100) -> EngineBehind:
        """Alerts staff once per stall for each vehicle whose first unconsumed position came in over `behind_for` ago,
        at most `limit` alerts a call, so call it again while `raised` equals `limit`."""
        return from_row(EngineBehind, await self.db.call_one("trips.job_engine_behind", behind_for, limit))

    async def route_learning_trips(
        self,
        tenant: UUID,
        from_: datetime,
        to: datetime,
        after_started: datetime | None = None,
        after_id: UUID | None = None,
        limit: int = 500,
    ) -> list[LearningTrip]:
        """The tenant's version 2 and 3 trips that reached another terminus, on a learned route or off one, started in
        [`from_`, `to`), by start then id after the keyset of the page before (the last row's `started_at` and `id`);
        page while a full page comes back."""
        rows = await self.db.call("trips.route_learning_trips", tenant, from_, to, after_started, after_id, limit)
        return from_rows(LearningTrip, rows)


async def proposal_termini(db: Db, tenant: UUID, version: int) -> tuple[Zone, ...]:
    """The termini proposal `version` adds for the fleet (`trips.rules_proposal_termini`), seen only by its runs."""
    return _termini(await db.call("trips.rules_proposal_termini", tenant, version))


def _termini(rows: Iterable[Mapping[str, Any]]) -> tuple[Zone, ...]:
    return tuple(Zone(r["name"], r["lat"], r["lon"], r["radius_m"], True, r["kind"]) for r in rows)


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), allow_nan=False)
