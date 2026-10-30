"""Response shapes of the trip history. An allowlist over the procedure's row: the tenant, the tracker and the engine's
internals (route key, far point, versions) stay out. Money is the procedure's, null, never 0, when the caller may not
see it."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from rada.api.security.models import ResponseModel
from rada.trips.models import Trip, TripsPage

TripStatus = Literal["live", "done", "short"]
CloseReason = Literal["arrived", "short_turn", "turned_back", "long_stop", "gap", "stale"]
"""As `trips.trips` checks them, like the nullable counters below. A live trip has no reason."""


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


class TripsOut(ResponseModel):
    """Newest first. `before` is the next page's cursor, null on the last page."""

    items: list[TripOut]
    before: UUID | None

    @classmethod
    def of(cls, page: TripsPage) -> "TripsOut":
        return cls(items=[TripOut.of(t) for t in page.trips], before=page.before)
