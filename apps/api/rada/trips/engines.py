"""The trip engines a caller can run, behind one seam: version 1 (`engine.py`, visit and confirm) and version 2
(`machine.py`, the state machine). What an engine makes names its version, and the applies send that version to the
database, so trips are always written under the engine that made them."""

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from rada.trips import engine, machine
from rada.trips.engine import Batch, EngineConfig
from rada.trips.machine import MachineConfig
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


EngineChoice = Callable[[], Awaitable[TripEngine]]
"""The engine for one pass. A pass asks once, so every batch in it runs under the same engine and settings."""


def fixed(engine: TripEngine) -> EngineChoice:
    async def choose() -> TripEngine:
        return engine

    return choose


def tuned(thresholds: Callable[[], Awaitable[MachineConfig]]) -> EngineChoice:
    """Version 2 on the thresholds in force when the pass starts, so a staff change applies from the next pass."""

    async def choose() -> TripEngine:
        return V2(await thresholds())

    return choose
