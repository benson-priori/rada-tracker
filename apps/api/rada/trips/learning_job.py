"""The route learning pass: each tenant with a published zone set learns its routes again from the zones the engine
runs on and publishes the plan through `fleet.zone_routes_auto_publish`, which publishes nothing while the routes are
unchanged and re-runs the tenant's last 28 days when they change."""

import asyncio
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from rada.adapters.clock.port import Clock
from rada.core.errors import RadaError, error_code
from rada.trips import outings
from rada.trips.machine import MachineConfig
from rada.trips.norms import NormConfig, NormsSide, NormTrip, learn as learn_norms
from rada.trips.outings import NoiseConfig
from rada.trips.route_learning import WINDOW, Layout, LearningSide, gather, plan
from rada.trips.runner import outage

log = logging.getLogger("rada.trips.learning")

PUBLISHED, UNCHANGED, STALE, FAILED, TIMEOUT = "published", "unchanged", "stale", "failed", "timeout"
OUTCOMES = (PUBLISHED, UNCHANGED, STALE, FAILED, TIMEOUT)
NORM_PAGE = 1000


class Listed(Protocol):
    @property
    def tenant_id(self) -> UUID: ...


class PublishedZones(Protocol):
    @property
    def version(self) -> int: ...

    @property
    def zones(self) -> Sequence[Mapping[str, Any]]: ...

    @property
    def routes(self) -> Sequence[Mapping[str, Any]]: ...


class PublishResult(Protocol):
    @property
    def version(self) -> int: ...

    @property
    def published(self) -> bool: ...

    @property
    def requeued(self) -> int: ...


class LearningStore(LearningSide, NormsSide, Protocol):
    """`FleetJobs.route_learning_tenants`, `FleetLookups.zone_set_for_engine`, `EngineStore.thresholds`,
    `EngineStore.engine_version`, `EngineStore.route_learning_trips`, the re-run's positions read,
    `FleetJobs.zone_routes_auto_publish` and the norms' `PgNorms`, joined by the worker, since trips does not import
    fleet."""

    async def tenants(self, after: UUID | None, limit: int) -> Sequence[Listed]: ...

    async def zones(self, tenant: UUID) -> PublishedZones | None: ...

    async def thresholds(self) -> MachineConfig: ...

    async def engine_version(self, tenant: UUID) -> int: ...

    async def publish(self, tenant: UUID, version: int, routes: Sequence[Mapping[str, Any]]) -> PublishResult: ...


@dataclass(frozen=True, slots=True)
class LearningRun:
    listed: int
    published: int = 0
    unchanged: int = 0
    stale: int = 0
    failed: int = 0
    timed_out: int = 0
    requeued: int = 0
    more: bool = False

    @property
    def outcomes(self) -> dict[str, int]:
        """The call's tenants by outcome, keyed as `OUTCOMES`; each tenant learned has one."""
        counts = (self.published, self.unchanged, self.stale, self.failed, self.timed_out)
        return dict(zip(OUTCOMES, counts, strict=True))


class RouteLearningJob:
    """Learns one page of tenants, by id and one at a time, checking `stop` between them. The job remembers the last
    tenant done, so the next call takes the page after it and a pass ends with a page it finishes short; a pass cut
    off by `stop` or an outage carries on from that tenant.

    The input is the engine's arrived trips alone (`trips.route_learning_trips`), so a holding loop, a garage, car
    wash or fuel visit and a positioning run, which the engine records as excursions and never as trips, cannot feed a
    route. The thresholds' `loop_max_m` keeps the checkpoints beyond the reach of the origin's loops as well, so even
    a loop that an older engine closed as a trip confirms nothing.

    A tenant learns from the newest published version as the engine reads it, so a version published since the
    listing is the one learned. A version published while it learns makes the publish `routes_stale`, and a set gone
    since the listing is skipped too: either way the next pass learns it. A plan the database refuses as
    `zone_routes_invalid` is logged as an error, since the learning and the database disagree, which is a defect. An
    outage raises, as the trip runner's does, so the loop backs off. The thresholds are read once per page, and the
    plan is worked out on the job's own thread, as it costs seconds of CPU per pair of termini.

    Each tenant has `budget` to learn in. One over it counts as timed out, not failed, so ops can alert on it, and
    the pass moves on to the next: were it left to the scheduler's timeout on the whole call, the job would stay on
    that tenant and time out on it every pass. The budget stops the wait, not a plan already running, which runs on
    to its end and is discarded. While it does, the plans after it wait for the thread inside their own budgets, and
    one whose budget ends first never starts: at most one plan computes at a time, and none takes up the event loop's
    shared pool, which the heartbeat pings from.

    After the publish, published or unchanged, the tenant's route norms are replaced with those of its completed
    trips over the same window (`rada.trips.norms`), inside the same budget. They are display only: a norms fault is
    logged as `trips.norms_failed` and leaves the routes' outcome as it was, and their settings are read once per page
    beside the thresholds."""

    def __init__(
        self, store: LearningStore, clock: Clock, *, limit: int, budget: timedelta, window: timedelta = WINDOW
    ):
        self.store, self.clock, self.limit, self.budget, self.window = store, clock, limit, budget, window
        self._after: UUID | None = None
        self._planner = ThreadPoolExecutor(max_workers=1, thread_name_prefix="route-learning")

    async def run_once(self, stop: asyncio.Event) -> LearningRun:
        page = await self.store.tenants(self._after, self.limit)
        if not page:
            self._after = None
            return LearningRun(0)
        config = await self.store.thresholds()
        norms = await self._norm_config()
        outcomes: Counter[str] = Counter()
        requeued = 0
        for listed in page:
            if stop.is_set():
                break
            tenant = listed.tenant_id
            try:
                async with asyncio.timeout(self.budget.total_seconds()) as within:
                    outcome, queued = await self._learn(tenant, config, norms)
            except Exception as e:
                fields = {"tenant_id": str(tenant)}
                if within.expired():
                    outcome, queued = _over_budget(self.budget, fields), 0
                elif outage(e):
                    raise
                else:
                    outcome, queued = _failed(e, fields), 0
            outcomes[outcome] += 1
            requeued += queued
            self._after = tenant
        done = sum(outcomes.values()) == len(page)
        more = done and len(page) >= self.limit
        if done and not more:
            self._after = None
        return LearningRun(len(page), *(outcomes[o] for o in OUTCOMES), requeued=requeued, more=more)

    async def _learn(self, tenant: UUID, config: MachineConfig, norms: NormConfig | None) -> tuple[str, int]:
        fields: dict[str, object] = {"tenant_id": str(tenant)}
        zones = await self.store.zones(tenant)
        if zones is None:
            _log(logging.INFO, "trips.routes_stale", **fields, error="zones_unpublished")
            return STALE, 0
        layout = Layout.from_engine(zones.version, zones.zones, zones.routes)
        clearance = await self._clearance(tenant, config)
        found, tracks = await gather(self.store, tenant, layout, self.clock.now(), config, self.window)
        learned = await asyncio.get_running_loop().run_in_executor(
            self._planner, plan, layout, found, tracks, clearance
        )
        fields |= {"version": layout.version, "runs": len(found), "routes": len(learned.routes)}
        result = await self.store.publish(tenant, learned.version, learned.payload())
        if result.published:
            _log(
                logging.INFO,
                "trips.routes_published",
                **fields,
                skipped=learned.skipped,
                published_version=result.version,
                requeued=result.requeued,
            )
            outcome = PUBLISHED, result.requeued
        else:
            _log(logging.INFO, "trips.routes_unchanged", **fields, skipped=learned.skipped)
            outcome = UNCHANGED, 0
        if norms is not None:
            await self._norms(tenant, norms)
        return outcome

    async def _norms(self, tenant: UUID, config: NormConfig) -> None:
        """Replaces the tenant's route norms with those of its completed trips over the window. They are display
        only, so a failure is logged and leaves the routes' outcome as it was; an outage still raises."""
        fields = {"tenant_id": str(tenant)}
        try:
            found = learn_norms(await self._norm_trips(tenant), config)
            stored = await self.store.norms_apply(tenant, found.payload())
        except Exception as e:
            if outage(e):
                raise
            _norms_failed(e, fields)
            return
        _log(logging.INFO, "trips.norms_published", **fields, norms=stored, trips=found.counted, thin=found.thin)

    async def _norm_trips(self, tenant: UUID) -> list[NormTrip]:
        now = self.clock.now()
        trips: list[NormTrip] = []
        after: tuple[datetime | None, UUID | None] = (None, None)
        while True:
            page = await self.store.norm_trips(tenant, now - self.window, now, *after, NORM_PAGE)
            trips += page
            if len(page) < NORM_PAGE:
                return trips
            after = (page[-1].started_at, page[-1].id)

    async def _norm_config(self) -> NormConfig | None:
        """The norm settings for this page, or none when they cannot be read, so a fault in the norms never stops
        the routes being learned."""
        try:
            return await self.store.norm_config()
        except Exception as e:
            if outage(e):
                raise
            _norms_failed(e, {})
            return None

    async def _clearance(self, tenant: UUID, config: MachineConfig) -> float:
        """How far from a route's origin terminus this tenant's checkpoints must stay. A tenant on version 3 keeps
        them beyond the reach of its holding loops, so no loop can confirm a run. One on version 2 records no loops
        and clears nothing, so its published routes still fit and a deploy republishes none of them. Version 3's
        radius is the engine's seed until the thresholds carry a column for it; nothing else of `config` differs."""
        if await self.store.engine_version(tenant) < outings.OUTING_VERSION:
            return config.loop_max_m
        return NoiseConfig().loop_max_m


def _failed(e: Exception, fields: dict[str, str]) -> str:
    code = error_code(e)
    if code == "routes_stale":
        _log(logging.INFO, "trips.routes_stale", **fields, error=code)
        return STALE
    if code == "zone_routes_invalid":
        _log(logging.ERROR, "trips.routes_invalid", **fields, error=code)
    else:
        _log(logging.WARNING, "trips.routes_failed", exc_info=not isinstance(e, RadaError), **fields, error=code)
    return FAILED


def _norms_failed(e: Exception, fields: dict[str, str]) -> None:
    _log(logging.WARNING, "trips.norms_failed", exc_info=not isinstance(e, RadaError), **fields, error=error_code(e))


def _over_budget(budget: timedelta, fields: dict[str, str]) -> str:
    _log(logging.WARNING, "trips.routes_failed", **fields, error="learning_timeout", budget_s=budget.total_seconds())
    return TIMEOUT


def _log(level: int, event: str, *, exc_info: bool = False, **fields: object) -> None:
    log.log(level, event, extra={"event": event, **fields}, exc_info=exc_info)
