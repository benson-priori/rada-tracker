"""Shapes of the noise-run routes: which kinds of run a fleet shows, and the runs themselves.

A noise run is a movement that is not a trip (a stage loop, a garage, car wash or fuel visit, a move to the yard).
It is never counted, paid, judged or learned from; whether a fleet shows it is a display choice and nothing more, so
no trip, pay or report total reads any of this. Requests forbid unknown fields and name no fleet: the fleet comes from
the session, through `X-Rada-Tenant`, and the kind from a closed list."""

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from rada.api.security.models import ResponseModel, StrictModel
from rada.trips.noise import NOISE_KINDS, KindLayers, KindShown, NoiseRun

NoiseKind = Literal[NOISE_KINDS]
RUNS_MAX = 200
"""One vehicle's day cannot hold more noise runs than this; `trips.noise_runs_for_day` returns at most 500."""


class KindShownOut(ResponseModel):
    """`shown` is what is in force. `owner` is the fleet's own choice, null while the fleet follows the office, and
    which office layer it follows stays inside."""

    kind: NoiseKind
    shown: bool
    owner: bool | None


class VisibilityOut(ResponseModel):
    """Every kind, always all five, in the order the screens list them: what this fleet shows right now."""

    items: Annotated[list[KindShownOut], Field(max_length=len(NOISE_KINDS))]

    @classmethod
    def of(cls, resolved: Sequence[KindShown]) -> "VisibilityOut":
        return cls(items=[KindShownOut(kind=k.kind, shown=k.shown, owner=k.own_choice) for k in resolved])


class VisibilityIn(StrictModel):
    """One kind at a time, so a half-written form can never turn a kind on by omission. `shown` null, on the owner's
    and the per-fleet write, drops that layer's value and falls back to the layer below."""

    kind: NoiseKind
    shown: bool | None


class PlatformVisibilityIn(StrictModel):
    """The platform default always has a value: there is no layer below it to fall back to."""

    kind: NoiseKind
    shown: bool


class LayerOut(ResponseModel):
    """One kind across the three layers, for the office panel. `fleet` and `owner` are null where that layer has set
    nothing; `shown` is what is in force, as the database resolved it."""

    kind: NoiseKind
    platform: bool | None
    fleet: bool | None
    owner: bool | None
    shown: bool


class LayersOut(ResponseModel):
    items: Annotated[list[LayerOut], Field(max_length=len(NOISE_KINDS))]

    @classmethod
    def of(cls, rows: Sequence[KindLayers]) -> "LayersOut":
        return cls(
            items=[
                LayerOut(
                    kind=r.kind,
                    platform=r.platform_shown,
                    fleet=r.fleet_shown,
                    owner=r.owner_shown,
                    shown=r.shown,
                )
                for r in rows
            ]
        )


class NoiseRunOut(ResponseModel):
    """One run shown on a vehicle's day beside its trips, never among them. `loops` is 1 for anything but a stage
    loop, and the count of turns for one. `distance_m` is null where neither the odometer nor the track could say."""

    kind: NoiseKind
    place: str
    started_at: datetime
    ended_at: datetime | None
    distance_m: int | None
    loops: int

    @classmethod
    def of(cls, run: NoiseRun) -> "NoiseRunOut":
        return cls(
            kind=run.kind,
            place=run.zone,
            started_at=run.exited_at,
            ended_at=run.returned_at,
            distance_m=run.distance_m,
            loops=run.loops,
        )


class NoiseRunsOut(ResponseModel):
    """Newest first. A kind this fleet hides has no rows here, so a screen that shows the list shows only what the
    fleet asked for; the vehicle's trips are read as they always were."""

    vehicle_id: UUID
    items: Annotated[list[NoiseRunOut], Field(max_length=RUNS_MAX)]

    @classmethod
    def of(cls, vehicle: UUID, runs: Sequence[NoiseRun]) -> "NoiseRunsOut":
        return cls(vehicle_id=vehicle, items=[NoiseRunOut.of(r) for r in runs[:RUNS_MAX]])
