"""Request and response shapes of the vehicle routes. Requests forbid unknown fields, so a caller cannot set what the
route does not name: the plate never changes, and a payment target or tracker changes only through its own route."""

from datetime import datetime
from typing import Annotated, Literal, Self, get_args
from uuid import UUID

from pydantic import Field, model_validator

from rada.api.security.models import Plate, ResponseModel, StrictModel
from rada.fleet.models import Vehicle, VehicleField, VehicleStatus

Model = Annotated[str, Field(min_length=1, max_length=60)]
Seats = Annotated[int, Field(ge=1, le=80)]
Imei = Annotated[str, Field(pattern=r"^\d{15}$")]


class VehicleCreateIn(StrictModel):
    plate: Plate
    model: Model | None = None


class VehicleUpdateIn(StrictModel):
    """A merge patch: a field left out is kept, and `null` empties it."""

    model: Model | None = None
    seats: Seats | None = None

    @model_validator(mode="after")
    def names_a_field(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("nothing_to_change")
        return self

    def clear(self) -> list[VehicleField]:
        return [f for f in get_args(VehicleField) if f in self.model_fields_set and getattr(self, f) is None]


class VehicleStatusIn(StrictModel):
    """Leaving `active` ends the tracker link and the payment target as of now; coming back restores neither."""

    status: VehicleStatus


class TrackerIn(StrictModel):
    """A unit in the fleet's own inventory; linking the one already on the vehicle changes nothing."""

    imei: Imei


class VehicleOut(ResponseModel):
    id: UUID
    plate: str
    model: str | None
    seats: int | None
    status: VehicleStatus
    current_imei: str | None
    device_since: datetime | None
    payment_target_kind: Literal["till", "paybill"] | None
    payment_target_ref: str | None
    created_at: datetime

    @classmethod
    def of(cls, v: Vehicle) -> "VehicleOut":
        return cls(
            id=v.id,
            plate=v.plate,
            model=v.model,
            seats=v.seats,
            status=v.status,
            current_imei=v.current_imei,
            device_since=v.device_since,
            payment_target_kind=v.payment_target_kind,
            payment_target_ref=v.payment_target_ref,
            created_at=v.created_at,
        )


class VehiclesOut(ResponseModel):
    """One page, by plate. `total` counts every vehicle the filter reaches, across all pages."""

    items: list[VehicleOut]
    total: int
