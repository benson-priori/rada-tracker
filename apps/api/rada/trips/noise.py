"""Noise runs: movements the engine recognised that are not trips, and which kinds of them a fleet shows.

A stage loop, a garage visit, a car wash, a fuel stop or a move to where the vehicle parks is recorded like any
other movement and then left out of everything that counts: no trip, no pay, no judgement, no input to route
learning. The office sets a platform default per kind and a value per fleet, and the owner overrides it for their own
fleet; the owner's value wins, then the fleet's, then the platform's, and a kind nothing has set is hidden. Showing a
kind changes only what a screen lists."""

import json
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_rows

NOISE_KINDS = ("loop", "garage", "car_wash", "fuel", "positioning")
"""The five kinds the engine records, in the order every screen lists them."""


@dataclass(frozen=True, slots=True)
class KindShown:
    """What a fleet shows of one kind. `source` is the layer that decided it: owner, fleet, platform or seed."""

    kind: str
    shown: bool
    source: str

    @property
    def own_choice(self) -> bool | None:
        """The fleet's own value, or null while it follows the office. It says nothing of which office layer decided."""
        return self.shown if self.source == "owner" else None


@dataclass(frozen=True, slots=True)
class KindLayers:
    """One kind across the layers for the office panel, with what the database resolved them to. A layer that has
    set nothing is null."""

    kind: str
    platform_shown: bool | None
    fleet_shown: bool | None
    owner_shown: bool | None
    shown: bool


@dataclass(frozen=True, slots=True)
class NoiseRun:
    kind: str
    zone: str
    exited_at: datetime
    returned_at: datetime | None
    distance_m: int | None
    loops: int


def _change(kind: str, shown: bool | None) -> str:
    return json.dumps({kind: shown}, separators=(",", ":"), allow_nan=False)


class NoiseStore:
    """The `rada_api` side of noise runs: which kinds a fleet shows, the layers behind that for the office, and one
    vehicle's runs of the shown kinds on a day. Every call passes the signed-in user, so the procedures decide
    membership, staff permission and the vehicle scope; nothing here takes a fleet from a caller's body. The
    database resolves the layers, so no rule of theirs lives here, and each setter changes one kind."""

    def __init__(self, db: Db):
        self.db = db

    async def visible_kinds(self, actor: UUID, tenant: UUID) -> list[KindShown]:
        """What `tenant` shows right now, one row per kind, for a member with `fleet_view`."""
        return from_rows(KindShown, await self.db.call("trips.noise_visibility_get", actor, tenant))

    async def layers(self, actor: UUID, tenant: UUID | None = None) -> list[KindLayers]:
        """Every kind across the layers, for staff: the platform's alone with no `tenant` named."""
        return from_rows(KindLayers, await self.db.call("trips.noise_visibility_detail", actor, tenant))

    async def set_platform(self, actor: UUID, kind: str, shown: bool) -> None:
        """The platform default for one kind, which every fleet that has set nothing follows. Staff only."""
        await self.db.call_value("trips.noise_visibility_platform_set", actor, _change(kind, shown))

    async def set_for_fleet(self, actor: UUID, tenant: UUID, kind: str, shown: bool | None) -> None:
        """One fleet's value for one kind, set by the office; null drops it back to the platform default."""
        await self.db.call_value("trips.noise_visibility_fleet_set", actor, tenant, _change(kind, shown))

    async def set_by_owner(self, actor: UUID, tenant: UUID, kind: str, shown: bool | None) -> None:
        """The fleet's own choice for one kind; null drops it back to the office's value."""
        await self.db.call_value("trips.noise_visibility_set", actor, tenant, _change(kind, shown))

    async def runs_for_day(self, actor: UUID, tenant: UUID, vehicle: UUID, day: date) -> list[NoiseRun]:
        """One vehicle's noise runs inside an operating day, newest first, of the kinds the fleet shows: a hidden kind
        has no rows. A vehicle the member may not see, whether unknown, another fleet's or outside their scope, is
        `vehicle_not_found`."""
        rows = await self.db.call("trips.noise_runs_for_day", actor, tenant, vehicle, day)
        return from_rows(NoiseRun, rows)
