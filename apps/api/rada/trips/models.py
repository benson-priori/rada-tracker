from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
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
class EngineWork:
    vehicle_id: UUID
    tenant_id: UUID
    imei: str
    after: datetime
    until: datetime | None
