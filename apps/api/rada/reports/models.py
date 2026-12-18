from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

KmSource = Literal["odometer", "gps", "mixed"]


PAGE_ROWS = 6200
"""`reports.vehicle_days` refuses a bigger page: 200 vehicles over 31 days."""


def page_vehicles(asked: int, days: int) -> int:
    """The vehicles one page holds over `days`: fewer on a longer range, and always one."""
    return min(asked, max(1, PAGE_ROWS // max(1, days)))


@dataclass(frozen=True, slots=True)
class FirstDays:
    """The first operating day with anything on it, for each kind of page. None when there is nothing yet, and for
    payments when the member may not see money."""

    trips_from: date | None
    payments_from: date | None
    reports_from: date | None


@dataclass(frozen=True, slots=True)
class FleetDay:
    """One operating day of the vehicles in the member's scope. The money fields are None, never 0, when the member
    may not see money; `km_source` is None on a day with no distance. `trip_km_m` is the paid runs' own distance, the
    one to divide by `trips`: `km_m` also counts the km driven between trips."""

    day: date
    vehicles: int
    trips: int
    km_m: int
    km_source: KmSource | None
    expected_cents: int | None
    taken_cents: int | None
    cash_cents: int | None
    cents_per_km: int | None
    trip_km_m: int


@dataclass(frozen=True, slots=True)
class VehicleDay:
    vehicle_id: UUID
    plate: str
    day: date
    trips: int
    km_m: int
    km_source: KmSource | None
    expected_cents: int | None
    taken_cents: int | None
    cash_cents: int | None
    cents_per_km: int | None


@dataclass(frozen=True, slots=True)
class VehicleDaysPage:
    """Up to `limit` vehicles, each with one row per day of the range, ordered by plate then day. `after_plate` is
    the next page's cursor, None on the last page."""

    rows: tuple[VehicleDay, ...]
    after_plate: str | None

    @classmethod
    def of(cls, rows: Sequence[VehicleDay], limit: int) -> Self:
        full = len({r.vehicle_id for r in rows}) >= limit
        return cls(tuple(rows), rows[-1].plate if full else None)


@dataclass(frozen=True, slots=True)
class ExportRow:
    trip_id: UUID
    day: date
    plate: str
    started_at: datetime
    ended_at: datetime | None
    start_zone: str | None
    end_zone: str | None
    distance_m: int | None
    duration_s: int | None
    expected_cents: int | None
    taken_cents: int | None
    payments: int | None


@dataclass(frozen=True, slots=True)
class ExportCursor:
    started_at: datetime
    trip_id: UUID


@dataclass(frozen=True, slots=True)
class ExportPage:
    """Trips in (started_at, trip_id) order; `after` is the next page's cursor, None on the last page."""

    rows: tuple[ExportRow, ...]
    after: ExportCursor | None

    @classmethod
    def of(cls, rows: Sequence[ExportRow], limit: int) -> Self:
        last = rows[-1] if len(rows) >= limit else None
        return cls(tuple(rows), ExportCursor(last.started_at, last.trip_id) if last else None)
