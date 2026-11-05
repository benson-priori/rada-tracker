"""The trip engines a caller can run, behind one seam: version 1 (`engine.py`, visit and confirm), version 2
(`machine.py`, the state machine) and version 3 (`outings.py`, the state machine that also reads noise runs). What
an engine makes names its version, and the applies send that version to the database, so trips are always written
under the engine that made them."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from rada.trips import engine, machine, outings
from rada.trips.engine import Batch, EngineConfig
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
from rada.trips.zones import ZoneSet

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


EngineChoice = Callable[[UUID], Awaitable[TripEngine]]
"""The engine for one tenant. A caller asks once per tenant per pass, so every batch of that tenant in the pass runs
under the same engine and settings, and two tenants of one pass can be on different engines."""

OneEngine = Callable[[], Awaitable[TripEngine]]
"""One engine for a whole pass, for a caller whose work list does not say whose vehicle it is."""

Thresholds = Callable[[], Awaitable[MachineConfig]]
EngineVersion = Callable[[UUID], Awaitable[int]]


def fixed(engine: TripEngine) -> EngineChoice:
    """One engine for every tenant, for a replay or a test that names the engine itself."""

    async def choose(tenant: UUID) -> TripEngine:
        return engine

    return choose


def one(engine: TripEngine) -> OneEngine:
    async def choose() -> TripEngine:
        return engine

    return choose


def tuned(thresholds: Thresholds) -> OneEngine:
    """Version 2 on the thresholds in force when the pass starts, so a staff change applies from the next pass."""

    async def choose() -> TripEngine:
        return V2(await thresholds())

    return choose


def noise(config: MachineConfig) -> NoiseConfig:
    """Version 3 on version 2's thresholds, with its own seeded: until the thresholds row carries `loop_max_m` and
    the rest, a tenant switched to version 3 runs on the seeds in `outings`."""
    return NoiseConfig(**{f.name: getattr(config, f.name) for f in fields(MachineConfig)})


def per_tenant(version: EngineVersion, thresholds: Thresholds) -> EngineChoice:
    """The engine the tenant is switched to (`trips.engine_version_for`), on the thresholds in force. A tenant nobody
    has switched is on version 2, so a deploy moves no tenant: version 3 arrives switched off. The caller caches the
    answer for its pass, so a switch applies from the pass after it. The two reads go together, so they cost a
    vehicle one wait (`runner.CALLS_OUTSIDE_BUDGET`) and the worker's step timeout stays safe on its defaults."""

    async def choose(tenant: UUID) -> TripEngine:
        config, switched_to = await asyncio.gather(thresholds(), version(tenant))
        return V3(noise(config)) if switched_to == outings.OUTING_VERSION else V2(config)

    return choose
