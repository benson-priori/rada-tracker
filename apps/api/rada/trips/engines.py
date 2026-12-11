"""The trip engines a caller can run, behind one seam: version 1 (`engine.py`, visit and confirm), version 2
(`machine.py`, the state machine) and version 3 (`outings.py`, the state machine that also reads noise runs). What
an engine makes names its version, and the applies send that version to the database, so trips are always written
under the engine that made them."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field, fields
from datetime import date, datetime
from typing import Any, Protocol
from uuid import UUID

from rada.core.opday import operating_day_bounds
from rada.trips import engine, machine, outings
from rada.trips.engine import Batch, EngineConfig
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
from rada.trips.zones import Zone, ZoneSet

Records = list[dict[str, Any]]


class TripEngine(Protocol):
    @property
    def version(self) -> int: ...

    def run(
        self,
        state: dict[str, Any] | None,
        positions: Iterable[Position],
        zones: ZoneSet,
        cursor: tuple[datetime, int] | None = None,
    ) -> Batch: ...

    def cut(self, state: dict[str, Any] | None) -> tuple[Records, Records]:
        """What `state` still holds open, ended at its last position: the trips it closes and the excursions."""
        ...


@dataclass(frozen=True, slots=True)
class V1:
    """Records no excursions, so its cut returns none."""

    config: EngineConfig = field(default_factory=EngineConfig)

    @property
    def version(self) -> int:
        return engine.ENGINE_VERSION

    def run(
        self,
        state: dict[str, Any] | None,
        positions: Iterable[Position],
        zones: ZoneSet,
        cursor: tuple[datetime, int] | None = None,
    ) -> Batch:
        return engine.run(state, positions, zones, self.config, cursor)

    def cut(self, state: dict[str, Any] | None) -> tuple[Records, Records]:
        return engine.cut(state, self.config), []


@dataclass(frozen=True, slots=True)
class V2:
    config: MachineConfig = field(default_factory=MachineConfig)

    @property
    def version(self) -> int:
        return machine.MACHINE_VERSION

    def run(
        self,
        state: dict[str, Any] | None,
        positions: Iterable[Position],
        zones: ZoneSet,
        cursor: tuple[datetime, int] | None = None,
    ) -> Batch:
        return machine.run(state, positions, zones, self.config, cursor)

    def cut(self, state: dict[str, Any] | None) -> tuple[Records, Records]:
        return machine.cut(state, self.config)


@dataclass(frozen=True, slots=True)
class V3:
    """Version 2 plus the noise runs: holding loops and service visits are excursions, not trips."""

    config: NoiseConfig = field(default_factory=NoiseConfig)

    @property
    def version(self) -> int:
        return outings.OUTING_VERSION

    def run(
        self,
        state: dict[str, Any] | None,
        positions: Iterable[Position],
        zones: ZoneSet,
        cursor: tuple[datetime, int] | None = None,
    ) -> Batch:
        return outings.run(state, positions, zones, self.config, cursor)

    def cut(self, state: dict[str, Any] | None) -> tuple[Records, Records]:
        return outings.cut(state, self.config)


@dataclass(frozen=True, slots=True)
class WithTermini:
    """An engine that also sees termini the zones in force do not carry, as a proposal in force adds them for its
    fleet. The published zones stay as they are; only this engine's runs see the termini."""

    inner: TripEngine
    termini: tuple[Zone, ...]

    @property
    def version(self) -> int:
        return self.inner.version

    def run(
        self,
        state: dict[str, Any] | None,
        positions: Iterable[Position],
        zones: ZoneSet,
        cursor: tuple[datetime, int] | None = None,
    ) -> Batch:
        return self.inner.run(state, positions, zones.with_termini(self.termini), cursor)

    def cut(self, state: dict[str, Any] | None) -> tuple[Records, Records]:
        return self.inner.cut(state)


class EngineChoice(Protocol):
    """The engine for one tenant's positions of operating day `day`. A caller asks once per tenant and day in a pass,
    so every batch of that tenant and day in the pass runs under the same engine and settings, and two tenants of one
    pass can be on different engines."""

    async def __call__(self, tenant: UUID, day: date) -> TripEngine: ...


class Adopted(Protocol):
    """Rules a fleet adopted (`trips.rules_in_force_for`): the engine they were adopted for, and that engine on the
    thresholds in force with the rules' own changes and termini."""

    @property
    def engine_version(self) -> int: ...

    def engine(self, config: NoiseConfig) -> TripEngine: ...


Thresholds = Callable[[], Awaitable[MachineConfig]]
EngineVersion = Callable[[UUID], Awaitable[int]]
RulesInForce = Callable[[UUID, datetime], Awaitable[Adopted | None]]


def fixed(engine: TripEngine) -> EngineChoice:
    """One engine for every tenant and day, for a replay or a test that names the engine itself."""

    async def choose(tenant: UUID, day: date) -> TripEngine:
        return engine

    return choose


def noise(config: MachineConfig) -> NoiseConfig:
    """Version 3's thresholds: the row's own when `config` was read as version 3's, otherwise version 2's with
    version 3's seeded."""
    if isinstance(config, NoiseConfig):
        return config
    return NoiseConfig(**{f.name: getattr(config, f.name) for f in fields(MachineConfig)})


def per_tenant(version: EngineVersion, thresholds: Thresholds, in_force: RulesInForce) -> EngineChoice:
    """The engine the tenant is switched to (`trips.engine_version_for`), on the thresholds in force, under the rules
    the fleet adopted for that engine if any are in force at the start of operating day `day`. Rules go live only at
    a day's start, so they hold for the whole day: the trip runner builds a batch by the rules of its positions' day
    and a re-run rebuilds a day by the rules it was built by. A tenant nobody has switched is on version 2 with no rules
    adopted, so a deploy moves no tenant. Rules adopted for another engine than the tenant's are not used, so adopting
    rules never changes the engine. The caller caches the answer for its pass, so a change applies from the pass after
    it. The three reads go together, the rules with their termini, so they cost a vehicle one wait
    (`runner.CALLS_OUTSIDE_BUDGET`) and the worker's step timeout stays safe on its defaults."""

    async def choose(tenant: UUID, day: date) -> TripEngine:
        start = operating_day_bounds(day)[0]
        config, switched_to, adopted = await asyncio.gather(thresholds(), version(tenant), in_force(tenant, start))
        if adopted is not None and adopted.engine_version == switched_to:
            return adopted.engine(noise(config))
        return V3(noise(config)) if switched_to == outings.OUTING_VERSION else V2(config)

    return choose
