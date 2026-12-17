"""The owner app's day summary: what one operating day came to for the fleet and for each vehicle in it."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from rada.api.security.models import ResponseModel
from rada.reports.day_summary import DayFigures, DaySummary, MpesaFigure, VehicleDayFigures
from rada.reports.models import FirstDays


class FirstDaysOut(ResponseModel):
    """How far back each page can go: the first operating day with anything on it, null when there is nothing yet or,
    for `payments_from`, when the caller may not see money."""

    trips_from: date | None
    payments_from: date | None
    reports_from: date | None

    @classmethod
    def of(cls, f: FirstDays) -> "FirstDaysOut":
        return cls(trips_from=f.trips_from, payments_from=f.payments_from, reports_from=f.reports_from)


class MpesaReceivedOut(ResponseModel):
    state: Literal["received"]
    received_cents: int
    per_trip_cents: int | None


class MpesaNotLinkedOut(ResponseModel):
    state: Literal["not_linked"]


class MpesaHiddenOut(ResponseModel):
    """The caller may not see money, so the figure is withheld rather than shown as nothing."""

    state: Literal["hidden"]


MpesaOut = Annotated[MpesaReceivedOut | MpesaNotLinkedOut | MpesaHiddenOut, Field(discriminator="state")]


def _mpesa(m: MpesaFigure) -> MpesaReceivedOut | MpesaNotLinkedOut | MpesaHiddenOut:
    if m.state == "received":
        return MpesaReceivedOut(state="received", received_cents=m.received_cents or 0, per_trip_cents=m.per_trip_cents)
    if m.state == "not_linked":
        return MpesaNotLinkedOut(state="not_linked")
    return MpesaHiddenOut(state="hidden")


class DayFiguresOut(ResponseModel):
    trips_done: int
    trip_distance_m: int
    average_trip_s: int | None
    km_m: int
    mpesa: MpesaOut

    @classmethod
    def of(cls, f: DayFigures) -> "DayFiguresOut":
        return cls(
            trips_done=f.trips_done,
            trip_distance_m=f.trip_distance_m,
            average_trip_s=f.average_trip_s,
            km_m=f.km_m,
            mpesa=_mpesa(f.mpesa),
        )


class VehicleDayFiguresOut(DayFiguresOut):
    vehicle_id: UUID
    plate: str

    @classmethod
    def of_vehicle(cls, v: VehicleDayFigures) -> "VehicleDayFiguresOut":
        f = DayFiguresOut.of(v.figures)
        return cls(vehicle_id=v.vehicle_id, plate=v.plate, **f.model_dump(exclude={"mpesa"}), mpesa=f.mpesa)


class DaySummaryOut(ResponseModel):
    day: date
    fleet: DayFiguresOut
    vehicles: list[VehicleDayFiguresOut]

    @classmethod
    def of(cls, day: date, s: DaySummary) -> "DaySummaryOut":
        return cls(
            day=day,
            fleet=DayFiguresOut.of(s.fleet),
            vehicles=[VehicleDayFiguresOut.of_vehicle(v) for v in s.vehicles],
        )
