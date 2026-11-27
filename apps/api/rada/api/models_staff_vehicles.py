"""Request and response shapes of the staff routes over vehicles: the office's list across every fleet, and the move
of one vehicle to another fleet. The move's request names the destination fleet and the reason and nothing else: no
other field of the vehicle may be set on this path."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from rada.api.security.models import ResponseModel, ShortText, StrictModel
from rada.fleet.models import StaffVehicle, Vehicle


class StaffVehicleOut(ResponseModel):
    """One vehicle in the office's list. `tenant_id` and `tenant_name` are the fleet that holds it today; everything
    else is the vehicle as its own fleet sees it."""

    id: UUID
    tenant_id: UUID
    tenant_name: str
    plate: str
    model: str | None
    seats: int | None
    status: Literal["active", "sold", "retired"]
    current_imei: str | None
    device_since: datetime | None
    payment_target_kind: Literal["till", "paybill"] | None
    payment_target_ref: str | None
    created_at: datetime

    @classmethod
    def of(cls, v: StaffVehicle) -> "StaffVehicleOut":
        return cls(
            id=v.id,
            tenant_id=v.tenant_id,
            tenant_name=v.tenant_name,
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


class StaffVehiclesOut(ResponseModel):
    """`total` counts every vehicle the filter reaches across all fleets, not just this page."""

    items: list[StaffVehicleOut]
    total: int


class VehicleReassignIn(StrictModel):
    """`reason` is kept on the audit row, so a move can be explained months later; it is required."""

    to_tenant: UUID
    reason: ShortText


class VehicleReassignedOut(ResponseModel):
    """The vehicle as it stands in the destination fleet. `payment_target_kind` and `payment_target_ref` are absent
    because the move closes the open payment target: the new fleet sets its own."""

    vehicle_id: UUID
    tenant_id: UUID
    plate: str
    current_imei: str | None

    @classmethod
    def of(cls, v: Vehicle) -> "VehicleReassignedOut":
        return cls(vehicle_id=v.id, tenant_id=v.tenant_id, plate=v.plate, current_imei=v.current_imei)
