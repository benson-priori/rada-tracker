"""The nightly rules preview: for each fleet, the last seven operating days replayed in memory twice on the zones in
force, once under the rules in force and once under the proposal, saved beside the trips as built. A proposal is its
rules plus any termini it adds for the fleet (`trips.rules_proposal_termini`), which only its own replay sees, so the
zones in force stay as published. The two replays differ only by the proposal, so the owner sees what it alone would
change; the trips as built may differ from both because they were judged on the zones of their own day.

The replay is the compare's (`rada.trips.evaluation.Setup`), which refuses to apply anything, and the save writes
only the preview's own tables (`trips.rules_preview_save`, which copies the built side from `trips.trips` in the same
transaction). Nothing here changes a fleet's trips, engine or thresholds."""

import asyncio
import json
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from rada.adapters.clock.port import Clock
from rada.core.errors import RadaError, error_code
from rada.core.opday import operating_day, operating_day_bounds
from rada.trips.engines import TripEngine
from rada.trips.evaluation import CompareSide, PgCompare, Setup, Window
from rada.trips.evaluation.rules import TRIED, candidate_engine, configs, in_force_engine
from rada.trips.runner import outage
from rada.trips.zones import Zone

log = logging.getLogger("rada.trips.rules_preview")

DAYS = 7
BUILT, SKIPPED, FAILED, TIMEOUT = "built", "skipped", "failed", "timeout"
OUTCOMES = (BUILT, SKIPPED, FAILED, TIMEOUT)
CURRENT, PROPOSED = "current", "proposed"
SAVED = ("vehicle_id", "started_at", "ended_at", "start_zone", "end_zone", "status", "distance_m")


@dataclass(frozen=True, slots=True)
class Proposal:
    """The rules on offer: an engine and the thresholds it changes on top of the version in force."""

    version: int
    engine_version: int
    overrides: Mapping[str, float]

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "Proposal":
        raw = row["overrides"]
        overrides = json.loads(raw) if isinstance(raw, str) else dict(raw)
        unknown = set(overrides) - set(TRIED)
        if unknown:
            raise ValueError(f"proposal_invalid: {sorted(unknown)}")
        return cls(row["version"], row["engine_version"], {k: float(v) for k, v in overrides.items()})

    def engine(self, thresholds: Mapping[str, Any]) -> TripEngine:
        _, candidate = configs(thresholds, **self.overrides)
        return candidate_engine(self.engine_version, candidate)


class PreviewStore(CompareSide, Protocol):
    async def tenants(self, since: datetime, limit: int) -> list[UUID]: ...

    async def proposal(self) -> Proposal: ...

    async def termini(self, tenant: UUID, version: int) -> tuple[Zone, ...]: ...

    async def thresholds(self) -> Mapping[str, Any]: ...

    async def engine_version(self, tenant: UUID) -> int: ...

    async def save(self, tenant: UUID, preview: "Preview") -> UUID: ...


@dataclass(frozen=True, slots=True)
class Preview:
    """One fleet's preview as the save takes it: what was compared, and the replayed trips, each marked `current`
    (the rules in force) or `proposed`."""

    window: Window
    zone_set_version: int
    live_engine: int
    live_threshold_version: int
    proposal: Proposal
    vehicles: Sequence[UUID]
    trips: Sequence[Mapping[str, Any]]

    def payload(self) -> str:
        return json.dumps(list(self.trips), separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True, slots=True)
class PreviewRun:
    listed: int
    built: int = 0
    skipped: int = 0
    failed: int = 0
    timed_out: int = 0
    more: bool = False

    @property
    def outcomes(self) -> dict[str, int]:
        counts = (self.built, self.skipped, self.failed, self.timed_out)
        return dict(zip(OUTCOMES, counts, strict=True))


class RulesPreviewJob:
    """Builds the previews of one page of fleets that have none since the operating day began, one fleet at a time,
    checking `stop` between them. The window is the seven operating days before today's, so each night compares
    whole days that are over.

    A fleet that cannot be previewed (no zone set yet, a fault, its budget spent) is passed over for the rest of the
    operating day, so it never holds up the fleets after it; the next night tries it again. An outage raises, as the
    trip runner's does, so the loop backs off. The proposal and the thresholds are read once per page."""

    def __init__(self, store: PreviewStore, clock: Clock, *, limit: int, budget: timedelta, days: int = DAYS):
        self.store, self.clock, self.limit, self.budget, self.days = store, clock, limit, budget, days
        self._day: date | None = None
        self._passed: set[UUID] = set()

    async def run_once(self, stop: asyncio.Event) -> PreviewRun:
        day = operating_day(self.clock.now())
        if day != self._day:
            self._day, self._passed = day, set()
        since, _ = operating_day_bounds(day)
        listed = await self.store.tenants(since, self.limit + len(self._passed) + 1)
        due = [t for t in listed if t not in self._passed]
        page = due[: self.limit]
        if not page:
            return PreviewRun(0)
        proposal = await self.store.proposal()
        thresholds = await self.store.thresholds()
        window = Window(since - timedelta(days=self.days), since, self.days)
        outcomes: Counter[str] = Counter()
        for tenant in page:
            if stop.is_set():
                break
            fields = {"tenant_id": str(tenant)}
            try:
                async with asyncio.timeout(self.budget.total_seconds()) as within:
                    outcome = await self._build(tenant, proposal, thresholds, window)
            except Exception as e:
                if within.expired():
                    outcome = _over_budget(self.budget, fields)
                elif outage(e):
                    raise
                else:
                    outcome = _failed(e, fields)
            if outcome != BUILT:
                self._passed.add(tenant)
            outcomes[outcome] += 1
        done = sum(outcomes.values()) == len(page)
        return PreviewRun(len(page), *(outcomes[o] for o in OUTCOMES), more=done and len(due) > len(page))

    async def _build(self, tenant: UUID, proposal: Proposal, thresholds: Mapping[str, Any], window: Window) -> str:
        fields: dict[str, object] = {"tenant_id": str(tenant), "proposal": proposal.version}
        try:
            zones = await self.store.zones(tenant)
        except ValueError as e:
            if str(e) != "zones_unpublished":
                raise
            _log(logging.INFO, "trips.rules_preview_skipped", **fields, error="zones_unpublished")
            return SKIPPED
        live_engine = await self.store.engine_version(tenant)
        termini = await self.store.termini(tenant, proposal.version)
        setups = {
            CURRENT: Setup("in force", in_force_engine(live_engine, thresholds), zones),
            PROPOSED: Setup(f"proposal {proposal.version}", proposal.engine(thresholds), zones.with_termini(termini)),
        }
        vehicles, trips = [], []
        for vehicle, _plate, imei in await self.store.vehicles(tenant):
            vehicles.append(vehicle)
            for side, setup in setups.items():
                replayed = await setup.replayed(self.store, vehicle, imei, window)
                trips += [_saved(side, vehicle, t) for t in replayed.trips]
        preview = Preview(
            window,
            zones.version,
            live_engine,
            int(thresholds["version"]),
            proposal,
            vehicles,
            trips,
        )
        saved = await self.store.save(tenant, preview)
        _log(
            logging.INFO,
            "trips.rules_preview_built",
            **fields,
            preview_id=str(saved),
            vehicles=len(vehicles),
            trips=len(trips),
        )
        return BUILT


class PgRulesPreview(PgCompare):
    """The preview's store as `rada_worker`: the compare's reads, the proposal and its termini, the thresholds and the
    tenant's engine, and the one save."""

    async def tenants(self, since: datetime, limit: int) -> list[UUID]:
        return [r["tenant_id"] for r in await self.db.call("trips.rules_preview_tenants", since, limit)]

    async def proposal(self) -> Proposal:
        return Proposal.from_row(await self.db.call_one("trips.rules_proposal_active"))

    async def termini(self, tenant: UUID, version: int) -> tuple[Zone, ...]:
        rows = await self.db.call("trips.rules_proposal_termini", tenant, version)
        return tuple(Zone(r["name"], r["lat"], r["lon"], r["radius_m"], True, r["kind"]) for r in rows)

    async def thresholds(self) -> Mapping[str, Any]:
        return dict(await self.db.call_one("trips.thresholds_active"))

    async def engine_version(self, tenant: UUID) -> int:
        return int(await self.db.call_value("trips.engine_version_for", tenant))

    async def save(self, tenant: UUID, preview: Preview) -> UUID:
        return await self.db.call_value(
            "trips.rules_preview_save",
            tenant,
            preview.window.from_at,
            preview.window.until,
            preview.zone_set_version,
            preview.live_engine,
            preview.live_threshold_version,
            preview.proposal.version,
            preview.proposal.engine_version,
            list(preview.vehicles),
            preview.payload(),
        )


def _saved(side: str, vehicle: UUID, trip: Mapping[str, Any]) -> dict[str, Any]:
    fields = {k: trip.get(k) for k in SAVED[1:]}
    return {"side": side, "vehicle_id": str(vehicle), **fields, "close_reason": trip.get("reason")}


def _failed(e: Exception, fields: dict[str, str]) -> str:
    _log(
        logging.WARNING,
        "trips.rules_preview_failed",
        exc_info=not isinstance(e, RadaError),
        **fields,
        error=error_code(e),
    )
    return FAILED


def _over_budget(budget: timedelta, fields: dict[str, str]) -> str:
    _log(
        logging.WARNING,
        "trips.rules_preview_failed",
        **fields,
        error="preview_timeout",
        budget_s=budget.total_seconds(),
    )
    return TIMEOUT


def _log(level: int, event: str, *, exc_info: bool = False, **fields: object) -> None:
    log.log(level, event, extra={"event": event, **fields}, exc_info=exc_info)
