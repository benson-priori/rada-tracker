"""Request and response shapes of the staff routes over the trip state machine's thresholds. A change names only the
thresholds it changes, over the version read; the database checks each value's range."""

from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictFloat, StrictInt, field_validator

from rada.api.security.models import ResponseModel, StrictModel, Version
from rada.trips.models import THRESHOLD_NAMES, Thresholds, ThresholdsSet

HISTORY_MAX = 100
"""Under the 200 `trips.thresholds_list` takes, so the route's one extra row to see a next page always fits."""
NOTE_MAX = 500

ThresholdName = Literal[THRESHOLD_NAMES]
Value = StrictInt | Annotated[StrictFloat, Field(allow_inf_nan=False)]
Hours = Annotated[list[StrictInt], Field(min_length=1, max_length=8)]
HOURS = "norm_band_hours"


class ThresholdsIn(StrictModel):
    """A whole-number threshold takes a whole number. Only `max_hdop` takes null, which turns the HDOP check off.
    `norm_band_hours` takes a list of whole hours; the database checks each is 0..23 and strictly ascending."""

    expected_version: Version
    changes: Annotated[dict[ThresholdName, Value | Hours | None], Field(min_length=1)]
    note: Annotated[str | None, Field(min_length=1, max_length=NOTE_MAX)] = None

    @field_validator("changes")
    @classmethod
    def hours_only_for_the_bands(cls, changes: dict) -> dict:
        wrong = sorted(n for n, v in changes.items() if v is not None and isinstance(v, list) != (n == HOURS))
        if wrong:
            raise ValueError(f"only {HOURS} takes a list of hours, and it takes nothing else: {', '.join(wrong)}")
        return changes


class ThresholdsOut(ResponseModel):
    version: int
    zone_debounce_pings: int
    stopped_below_kmh: int
    first_checkpoint_window_s: int
    confirm_travel_m: float
    timeout_fallback_s: int
    min_sats: int
    max_hdop: float | None
    jump_kmh: float
    jump_min_m: float
    max_gap_s: int
    stop_min_s: int
    checkpoint_radius_m: int
    checkpoint_ratio_completed: float
    duration_low_factor: float
    duration_high_factor: float
    km_range_fraction: float
    timeout_factor: float
    loop_max_m: float | None = None
    loop_merge_s: int | None = None
    """Engine v3's two: how far a run may go from its origin and still be a holding loop, and how long after a
    return the next loop from the same zone merges into it. Null on a version written before they existed. They are
    set on this same screen, through the same change, so v3 needs no screen of its own."""
    norm_band_hours: list[int] | None = None
    norm_min_trips: int | None = None
    """The usual-trip bands' start hours (Nairobi) and the fewest trips before a band's usual trip is shown."""
    arrive_min_stay_s: int
    arrive_stay_m: float
    """How long a vehicle must stay at a terminus, within how many metres, before entering it is an arrival; a stay
    of 0 arrives on entry. Every version carries them: the versions written before they existed were given 0 and 50."""
    park_radius_m: float
    """Engine v3: how far from its terminus a run that times out parked may have gone and still be a yard move, not a
    trip; 0 is off. The versions written before it existed were given 0."""
    edge_m: float
    """Engine v3: how far outside a terminus's circle a trip may stand for the stay, then turn back the way it came,
    and still have arrived there; 0 is off, and it acts only while the stay is set. The versions written before it
    existed were given 0."""
    note: str | None
    created_by: UUID | None
    created_at: datetime

    @classmethod
    def of(cls, t: Thresholds) -> "ThresholdsOut":
        return cls.model_validate(asdict(t))


class ThresholdsHistoryOut(ResponseModel):
    """Newest first, so without `before` the first is the version in force. `next_before` asks for the versions below
    this page, or is null on the last page."""

    items: Annotated[list[ThresholdsOut], Field(max_length=HISTORY_MAX)]
    next_before: int | None


class ThresholdsSetOut(ResponseModel):
    """The version in force. `changed` is false when every value sent was already in force, so nothing was written."""

    version: int
    changed: bool

    @classmethod
    def of(cls, s: ThresholdsSet) -> "ThresholdsSetOut":
        return cls(version=s.version, changed=s.changed)
