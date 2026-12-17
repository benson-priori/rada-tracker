from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

MpesaState = Literal["received", "not_linked", "hidden"]


@dataclass(frozen=True, slots=True)
class VehicleDayRow:
    vehicle_id: UUID
    plate: str
    trips_done: int
    trip_distance_m: int
    trip_duration_s: int
    km_m: int
    mpesa_linked: bool | None
    mpesa_cents: int | None


@dataclass(frozen=True, slots=True)
class MpesaFigure:
    state: MpesaState
    received_cents: int | None = None
    per_trip_cents: int | None = None


@dataclass(frozen=True, slots=True)
class DayFigures:
    trips_done: int
    trip_distance_m: int
    average_trip_s: int | None
    km_m: int
    mpesa: MpesaFigure


@dataclass(frozen=True, slots=True)
class VehicleDayFigures:
    vehicle_id: UUID
    plate: str
    figures: DayFigures


@dataclass(frozen=True, slots=True)
class DaySummary:
    fleet: DayFigures
    vehicles: tuple[VehicleDayFigures, ...]


def _per(total: int, count: int) -> int | None:
    return (total + count // 2) // count if count > 0 else None


def _mpesa(linked: bool | None, cents: int | None, trips: int) -> MpesaFigure:
    if linked is None or cents is None:
        return MpesaFigure("hidden")
    if linked or cents > 0:
        return MpesaFigure("received", cents, _per(cents, trips))
    return MpesaFigure("not_linked")


def _figures(
    trips: int, distance_m: int, duration_s: int, km_m: int, linked: bool | None, cents: int | None
) -> DayFigures:
    return DayFigures(trips, distance_m, _per(duration_s, trips), km_m, _mpesa(linked, cents, trips))


def summarise(rows: Sequence[VehicleDayRow]) -> DaySummary:
    hidden = any(r.mpesa_linked is None or r.mpesa_cents is None for r in rows)
    fleet = _figures(
        sum(r.trips_done for r in rows),
        sum(r.trip_distance_m for r in rows),
        sum(r.trip_duration_s for r in rows),
        sum(r.km_m for r in rows),
        None if hidden else any(r.mpesa_linked for r in rows),
        None if hidden else sum(r.mpesa_cents or 0 for r in rows),
    )
    vehicles = tuple(
        VehicleDayFigures(
            r.vehicle_id,
            r.plate,
            _figures(r.trips_done, r.trip_distance_m, r.trip_duration_s, r.km_m, r.mpesa_linked, r.mpesa_cents),
        )
        for r in rows
    )
    return DaySummary(fleet, vehicles)
