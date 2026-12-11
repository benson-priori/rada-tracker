from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Self
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Trip:
    id: UUID
    tenant_id: UUID
    vehicle_id: UUID
    plate: str
    imei: str | None
    status: str
    started_at: datetime
    ended_at: datetime | None
    start_zone: str | None
    end_zone: str | None
    via: list[str] | None
    far_point: dict[str, Any] | None
    distance_m: int
    duration_s: int
    max_speed: int
    stops: int
    route_key: str
    zone_set_version: int | None
    engine_version: int
    stale_close: bool
    expected_cents: int | None
    taken_cents: int | None
    close_reason: str | None
    reasons: list[str]
    threshold_version: int | None
    departure_odometer_m: int | None
    arrival_odometer_m: int | None
    km_source: str | None
    checkpoints_passed: int | None
    checkpoints_total: int | None


@dataclass(frozen=True, slots=True)
class TripsPage:
    """Up to `limit` trips, newest first with ties broken by id. `before` is the next page's cursor, the id of this
    page's last trip, and None on the last page."""

    trips: tuple[Trip, ...]
    before: UUID | None

    @classmethod
    def probed(cls, trips: Sequence[Trip], limit: int) -> Self:
        """`trips` is what the read gave when asked for `limit + 1`, in its order: a trip beyond `limit` says
        another page follows."""
        page = tuple(trips[:limit])
        return cls(page, page[-1].id if len(trips) > limit else None)


@dataclass(frozen=True, slots=True)
class TripCheckpoint:
    """One checkpoint of the learned route a closed trip was judged against, as the trip keeps it: `idx` is its place
    on the route from 1, `passed_at` when the trip first passed it (None if it never did), and `counted` whether that
    passage is in the in-order run behind the trip's `checkpoints_passed`."""

    idx: int
    lat: float
    lon: float
    passed_at: datetime | None
    counted: bool


@dataclass(frozen=True, slots=True)
class Expected:
    median_cents: int
    n: int
    hour_band: int


@dataclass(frozen=True, slots=True)
class EngineState:
    state: dict[str, Any]
    cursor_time: datetime | None
    cursor_seq: int | None
    engine_version: int
    live_trip: dict[str, Any] | None

    @property
    def cursor(self) -> tuple[datetime, int] | None:
        if self.cursor_time is None:
            return None
        return self.cursor_time, self.cursor_seq or 0


@dataclass(frozen=True, slots=True)
class Applied:
    trips_written: int
    events_written: int
    cursor_time: datetime | None


@dataclass(frozen=True, slots=True)
class Refreshed:
    cells: int
    stamped: int


@dataclass(frozen=True, slots=True)
class EngineBehind:
    """One engine-behind pass: new alerts, vehicles behind now, and vehicles caught up since their alert."""

    raised: int
    behind: int
    cleared: int


@dataclass(frozen=True, slots=True)
class EngineWork:
    vehicle_id: UUID
    tenant_id: UUID
    imei: str
    after: datetime
    until: datetime | None


@dataclass(frozen=True, slots=True)
class LearningTrip:
    """A version 2 trip closed as arrived, as the route learning reads it; its ends are zone names."""

    id: UUID
    vehicle_id: UUID
    started_at: datetime
    ended_at: datetime
    start_zone: str | None
    end_zone: str | None
    zone_set_version: int | None


@dataclass(frozen=True, slots=True)
class Thresholds:
    """One version of the state machine's thresholds (`trips.engine_thresholds`), as the staff screen lists it."""

    version: int
    zone_debounce_pings: int
    stopped_below_kmh: int
    first_checkpoint_window_s: int
    confirm_travel_m: Decimal
    timeout_fallback_s: int
    min_sats: int
    max_hdop: Decimal | None
    jump_kmh: Decimal
    jump_min_m: Decimal
    max_gap_s: int
    stop_min_s: int
    checkpoint_radius_m: int
    checkpoint_ratio_completed: Decimal
    duration_low_factor: Decimal
    duration_high_factor: Decimal
    km_range_fraction: Decimal
    timeout_factor: Decimal
    note: str | None
    created_by: UUID | None
    created_at: datetime
    loop_max_m: Decimal
    loop_merge_s: int
    norm_band_hours: tuple[int, ...]
    norm_min_trips: int
    arrive_min_stay_s: int
    arrive_stay_m: Decimal
    park_radius_m: Decimal
    edge_m: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "norm_band_hours", tuple(self.norm_band_hours))


THRESHOLD_NAMES = tuple(
    f.name for f in fields(Thresholds) if f.name not in {"version", "note", "created_by", "created_at"}
)
"""What a change may name: every column of a version but its bookkeeping, as `trips.thresholds_set` allows."""


@dataclass(frozen=True, slots=True)
class ThresholdsSet:
    version: int
    changed: bool


@dataclass(frozen=True, slots=True)
class RulesPreview:
    """What a fleet's newest rules preview compared: the seven operating days from `from_at` to `until_at`, the zone
    set, the engine and thresholds the fleet runs on, and the proposal replayed against them."""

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


@dataclass(frozen=True, slots=True)
class RulesPreviewDay:
    """One vehicle's operating day in a preview, each side counted: its trips, how many arrived, and the km driven.
    `built_zone_sets` are the zone sets the trips as built were judged on; both replays ran on the preview's own."""

    preview_id: UUID
    vehicle_id: UUID
    plate: str
    operating_day: date
    built_trips: int
    built_done: int
    built_km: Decimal
    built_zone_sets: Sequence[int]
    current_trips: int
    current_done: int
    current_km: Decimal
    proposed_trips: int
    proposed_done: int
    proposed_km: Decimal


@dataclass(frozen=True, slots=True)
class RulesPreviewTrip:
    """One trip of a preview: `side` is `built` (what the fleet has seen), `current` (what the rules in force build on
    the preview's zones) or `proposed` (what the proposal builds on them)."""

    preview_id: UUID
    side: str
    started_at: datetime
    ended_at: datetime | None
    start_zone: str | None
    end_zone: str | None
    status: str
    close_reason: str | None
    distance_m: int


@dataclass(frozen=True, slots=True)
class RulesPreviewSummary:
    """The newest preview and its days, the days kept only when they belong to that preview, so a save landing
    between the two reads cannot mix two previews. No preview yet is `preview=None` with no days."""

    preview: RulesPreview | None
    days: Sequence[RulesPreviewDay]

    @classmethod
    def of(cls, preview: RulesPreview | None, days: Sequence[RulesPreviewDay]) -> Self:
        if preview is None:
            return cls(None, [])
        return cls(preview, [d for d in days if d.preview_id == preview.preview_id])


@dataclass(frozen=True, slots=True)
class RulesAdoption:
    """One change to which rules build a fleet's trips: proposal `proposal_version` from `live_from`, or the rules in
    force again when it is None."""

    id: int
    tenant_id: UUID
    proposal_version: int | None
    live_from: datetime
    set_by: UUID
    set_at: datetime
