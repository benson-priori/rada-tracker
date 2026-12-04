"""Response shapes of the trip history. An allowlist over the procedure's row: the tenant, the tracker and the engine's
internals (far point, versions) stay out, and so does the route key from the list; only a trip's own page carries it,
to ask `GET /routes/{route_key}/norms` for the usual trip. Money is the procedure's, null, never 0, when the caller may
not see it."""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Literal, cast
from uuid import UUID

from pydantic import Field

from rada.api.security.models import ResponseModel
from rada.trips.models import (
    RulesPreview,
    RulesPreviewDay,
    RulesPreviewSummary,
    RulesPreviewTrip,
    Trip,
    TripCheckpoint,
    TripsPage,
)
from rada.trips.positions import Position
from rada.trips.track import TrackLine

TripStatus = Literal["live", "done", "short"]
CloseReason = Literal[
    "arrived",
    "short_turn",
    "turned_back",
    "long_stop",
    "gap",
    "returned_to_origin",
    "off_route_end",
    "timeout",
    "stale",
]
"""Every reason either engine version closes a trip for, and the stale job's, as `trips.trips` checks them, like the
nullable counters below. A live trip has no reason."""
TripReason = Literal[
    "low_checkpoints",
    "missing_last_checkpoint",
    "too_short",
    "too_long",
    "km_out_of_range",
    "returned_to_origin",
    "off_route_end",
    "timeout",
    "gap",
]
"""Each reason a version 2 trip is Partial for, as `trips.trips` checks them; a Completed trip has none."""


class TripOut(ResponseModel):
    id: UUID
    vehicle_id: UUID
    plate: str
    status: TripStatus
    started_at: datetime
    ended_at: datetime | None
    start_zone: str | None
    end_zone: str | None
    via: list[str]
    distance_m: int | None
    duration_s: int | None
    max_speed: int | None
    stops: int | None
    close_reason: CloseReason | None
    stale_close: bool
    expected_cents: int | None
    taken_cents: int | None

    @classmethod
    def of(cls, t: Trip) -> "TripOut":
        return cls(
            id=t.id,
            vehicle_id=t.vehicle_id,
            plate=t.plate,
            status=t.status,
            started_at=t.started_at,
            ended_at=t.ended_at,
            start_zone=t.start_zone,
            end_zone=t.end_zone,
            via=t.via or [],
            distance_m=t.distance_m,
            duration_s=t.duration_s,
            max_speed=t.max_speed,
            stops=t.stops,
            close_reason=t.close_reason,
            stale_close=t.stale_close,
            expected_cents=t.expected_cents,
            taken_cents=t.taken_cents,
        )


class CheckpointOut(ResponseModel):
    """`idx` is the checkpoint's place on the route from 1; `passed_at` is null if the trip never passed it, and
    `counted` says the passage is in the in-order run that `checkpoints_passed` counts."""

    idx: int
    lat: float
    lon: float
    passed_at: datetime | None
    counted: bool

    @classmethod
    def of(cls, c: TripCheckpoint) -> "CheckpointOut":
        return cls(idx=c.idx, lat=c.lat, lon=c.lon, passed_at=c.passed_at, counted=c.counted)


class TripDetailOut(TripOut):
    """One trip as its own page shows it: the list's fields and what judged it. `checkpoints` are the learned route's
    as the trip was judged against them, in route order; a live trip, or one no learned route judged, has none and
    null counts. `route_key` is null while the trip has no route yet."""

    route_key: str | None
    checkpoints_passed: int | None
    checkpoints_total: int | None
    reasons: list[TripReason]
    checkpoints: list[CheckpointOut]

    @classmethod
    def of_trip(cls, t: Trip, checkpoints: Sequence[TripCheckpoint]) -> "TripDetailOut":
        return cls(
            **TripOut.of(t).model_dump(),
            route_key=t.route_key,
            checkpoints_passed=t.checkpoints_passed,
            checkpoints_total=t.checkpoints_total,
            reasons=t.reasons,
            checkpoints=[CheckpointOut.of(c) for c in checkpoints],
        )


class TripsOut(ResponseModel):
    """Newest first. `before` is the next page's cursor, null on the last page."""

    items: list[TripOut]
    before: UUID | None

    @classmethod
    def of(cls, page: TripsPage) -> "TripsOut":
        return cls(items=[TripOut.of(t) for t in page.trips], before=page.before)


class TrackPointOut(ResponseModel):
    lat: float
    lon: float
    time: datetime

    @classmethod
    def of(cls, p: Position | None) -> "TrackPointOut | None":
        return None if p is None else cls(lat=p.lat, lon=p.lon, time=p.time)


COMPLETENESS: dict[TripStatus, Literal["live", "completed", "partial"]] = {
    "live": "live",
    "done": "completed",
    "short": "partial",
}


class TripTrackOut(ResponseModel):
    """The trip's own cleaned GPS track, oldest first, never a routed line. No points means no trip data yet."""

    trip_id: UUID
    completeness: Literal["live", "completed", "partial"]
    started_at: datetime
    ended_at: datetime | None
    points: list[TrackPointOut] = Field(max_length=500)
    start: TrackPointOut | None
    end: TrackPointOut | None
    fixes_read: int = Field(ge=0)
    fixes_dropped: int = Field(ge=0, description="Fixes left out as invalid, duplicate or an impossible jump.")

    @classmethod
    def of(cls, t: Trip, line: TrackLine) -> "TripTrackOut":
        return cls(
            trip_id=t.id,
            completeness=COMPLETENESS[cast(TripStatus, t.status)],
            started_at=t.started_at,
            ended_at=t.ended_at,
            points=[TrackPointOut(lat=p.lat, lon=p.lon, time=p.time) for p in line.points],
            start=TrackPointOut.of(line.start),
            end=TrackPointOut.of(line.end),
            fixes_read=line.fixes_read,
            fixes_dropped=line.fixes_dropped,
        )


class RulesPreviewOut(ResponseModel):
    """What the newest preview compared: the operating days from `from_at` to `until_at`, the zone set, the engine and
    thresholds the fleet runs on now, and the proposal replayed on the same positions. Nothing in it is in force."""

    preview_id: UUID
    built_at: datetime
    from_at: datetime
    until_at: datetime
    zone_set_version: int
    live_engine: int
    live_threshold_version: int
    proposal_version: int
    proposed_engine: int
    proposal_note: str

    @classmethod
    def of(cls, p: RulesPreview) -> "RulesPreviewOut":
        return cls(
            preview_id=p.preview_id,
            built_at=p.built_at,
            from_at=p.from_at,
            until_at=p.until_at,
            zone_set_version=p.zone_set_version,
            live_engine=p.live_engine,
            live_threshold_version=p.live_threshold_version,
            proposal_version=p.proposal_version,
            proposed_engine=p.proposed_engine,
            proposal_note=p.proposal_note,
        )


class RulesPreviewSideOut(ResponseModel):
    """One side of a vehicle day: its trips, how many of them arrived, and the km they covered."""

    trips: int
    done: int
    km: float


class RulesPreviewDayOut(ResponseModel):
    """One vehicle's operating day: `built` is what the fleet has seen, judged on the zone sets in `built_zone_sets`;
    `current` is what the rules in force build on the preview's zone set and `proposed` what the proposal builds on
    it, so `current` against `proposed` is the proposal's change alone."""

    vehicle_id: UUID
    plate: str
    day: date
    built: RulesPreviewSideOut
    built_zone_sets: list[int]
    current: RulesPreviewSideOut
    proposed: RulesPreviewSideOut

    @classmethod
    def of(cls, d: RulesPreviewDay) -> "RulesPreviewDayOut":
        return cls(
            vehicle_id=d.vehicle_id,
            plate=d.plate,
            day=d.operating_day,
            built=RulesPreviewSideOut(trips=d.built_trips, done=d.built_done, km=float(d.built_km)),
            built_zone_sets=list(d.built_zone_sets),
            current=RulesPreviewSideOut(trips=d.current_trips, done=d.current_done, km=float(d.current_km)),
            proposed=RulesPreviewSideOut(trips=d.proposed_trips, done=d.proposed_done, km=float(d.proposed_km)),
        )


class RulesPreviewSummaryOut(ResponseModel):
    """The newest preview and its vehicle days, by plate then the newest day first. `preview` is null and `days` empty
    until the first preview is built."""

    preview: RulesPreviewOut | None
    days: list[RulesPreviewDayOut]

    @classmethod
    def of(cls, s: RulesPreviewSummary) -> "RulesPreviewSummaryOut":
        preview = None if s.preview is None else RulesPreviewOut.of(s.preview)
        return cls(preview=preview, days=[RulesPreviewDayOut.of(d) for d in s.days])


class RulesPreviewTripOut(ResponseModel):
    """A trip as one side built it. `close_reason` says how it ended: arrived, returned_to_origin, off_route_end,
    timeout, gap or stale."""

    started_at: datetime
    ended_at: datetime | None
    start_zone: str | None
    end_zone: str | None
    status: str
    close_reason: str | None
    distance_m: int

    @classmethod
    def of(cls, t: RulesPreviewTrip) -> "RulesPreviewTripOut":
        return cls(
            started_at=t.started_at,
            ended_at=t.ended_at,
            start_zone=t.start_zone,
            end_zone=t.end_zone,
            status=t.status,
            close_reason=t.close_reason,
            distance_m=t.distance_m,
        )


class RulesPreviewDayTripsOut(ResponseModel):
    """Every side of one vehicle day, each by start time. All empty for a vehicle the caller cannot see."""

    built: list[RulesPreviewTripOut]
    current: list[RulesPreviewTripOut]
    proposed: list[RulesPreviewTripOut]

    @classmethod
    def of(cls, trips: Sequence[RulesPreviewTrip]) -> "RulesPreviewDayTripsOut":
        def side(name: str) -> list[RulesPreviewTripOut]:
            return [RulesPreviewTripOut.of(t) for t in trips if t.side == name]

        return cls(built=side("built"), current=side("current"), proposed=side("proposed"))
