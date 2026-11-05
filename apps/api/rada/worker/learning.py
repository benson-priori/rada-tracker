"""The route learning pass's store, joined by the worker: trips does not import fleet."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from rada.fleet.jobs import FleetJobs
from rada.fleet.lookups import FleetLookups
from rada.fleet.models import EngineZones, LearningTenant, RoutesPublished
from rada.trips.engine_store import EngineStore
from rada.trips.machine import MachineConfig
from rada.trips.models import LearningTrip
from rada.trips.positions import Position
from rada.trips.rerun import PgRerun


@dataclass(frozen=True, slots=True)
class LearningSources:
    """`RouteLearningJob`'s `LearningStore`: the tenants and the publish from fleet's jobs, the zones as the engine
    reads them, the engine's thresholds and trips, and the re-run's positions read."""

    fleet: FleetJobs
    lookups: FleetLookups
    engine: EngineStore
    rerun: PgRerun

    async def tenants(self, after: UUID | None, limit: int) -> list[LearningTenant]:
        return await self.fleet.route_learning_tenants(after, limit)

    async def zones(self, tenant: UUID) -> EngineZones | None:
        return await self.lookups.zone_set_for_engine(tenant)

    async def thresholds(self) -> MachineConfig:
        return await self.engine.thresholds()

    async def engine_version(self, tenant: UUID) -> int:
        return await self.engine.engine_version(tenant)

    async def trips(
        self,
        tenant: UUID,
        from_: datetime,
        to: datetime,
        after_started: datetime | None,
        after_id: UUID | None,
        limit: int,
    ) -> list[LearningTrip]:
        return await self.engine.route_learning_trips(tenant, from_, to, after_started, after_id, limit)

    async def positions(self, vehicle: UUID, after: datetime, until: datetime, limit: int) -> list[Position]:
        return await self.rerun.positions(vehicle, after, until, limit)

    async def publish(self, tenant: UUID, version: int, routes: Sequence[Mapping[str, Any]]) -> RoutesPublished:
        return await self.fleet.zone_routes_auto_publish(tenant, version, routes)
