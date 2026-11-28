"""The office's vehicles, for a staff super with `vehicle_reassign`: every fleet's vehicles in one list, and the move
of a vehicle to the fleet it belongs to.

Both routes are gated on `vehicle_reassign`, a super's alone, and no new permission was added for the list: a vehicle
list that crosses fleets is only of use to the role that may move them, and this is the only screen that needs it.
The list is read-only and takes no step-up; the move does.

The vehicle's current state travels with the move - the vehicle itself, the open tracker link, the tracker, its
latest position, the trip engine's state and the learned night spots - and its history stays with the fleet that
earned it: trips, days, excursions, payments, invoices, alerts and install jobs. The open payment target is closed
rather than moved, because a till and a package belong to a fleet, so the new fleet sets its own, and the tracker's
queued and sent commands are cancelled.

An unknown destination answers 404 `tenant_not_found`, a suspended or closed one 403 `tenant_inactive`, an unknown
vehicle 404 `vehicle_not_found`, a vehicle already in that fleet 400 `same_tenant`, and a vehicle on a live trip 409
`trip_live` - close the trip first, because a trip that started in one fleet may not end in another."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from rada.api.models_staff_vehicles import (
    StaffVehicleOut,
    StaffVehiclesOut,
    VehicleReassignedOut,
    VehicleReassignIn,
)
from rada.api.paging import Offset, search
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up
from rada.api.services import Services, services
from rada.fleet.models import StaffVehicleFilter, VehicleStatus
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/staff/vehicles",
    tags=["staff"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("vehicle_reassign"))],
)
Limit = Annotated[int | None, Query(ge=1, le=500)]
VehicleSearch = search(60, "Any part of the plate or of the fleet's name, any case, spaces ignored.")


@router.get("", response_model=StaffVehiclesOut)
async def staff_vehicles_list(
    q: VehicleSearch = None,
    status: VehicleStatus | None = None,
    limit: Limit = None,
    offset: Offset = 0,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StaffVehiclesOut:
    """One page of every fleet's vehicles in plate order, 200 when `limit` is unset, with how many there are in all.
    Plate order holds still while the fleets report, so a page boundary never skips or repeats a vehicle. The page is
    cut in the database, not here."""
    chosen = StaffVehicleFilter(status=status, q=q)
    found = await svc.fleet.staff_vehicles_list(
        actor.user_id, StaffVehicleFilter(status=status, q=q, limit=limit, offset=offset)
    )
    return StaffVehiclesOut(
        items=[StaffVehicleOut.of(v) for v in found],
        total=await svc.fleet.staff_vehicles_count(actor.user_id, chosen),
    )


@router.post(
    "/{vehicle_id}/reassign",
    response_model=VehicleReassignedOut,
    dependencies=[Depends(requires_step_up)],
)
async def vehicle_reassign(
    vehicle_id: UUID,
    body: VehicleReassignIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> VehicleReassignedOut:
    """Moves the vehicle to `to_tenant`. `reason` is required and is kept on the audit row."""
    moved = await svc.fleet.vehicle_reassign(actor.user_id, vehicle_id, body.to_tenant, body.reason)
    return VehicleReassignedOut.of(moved)
