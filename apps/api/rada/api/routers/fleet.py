"""A fleet's vehicles, from inside the fleet (`X-Rada-Tenant` picks which): the list, adding and editing a vehicle,
its status and the tracker on it. The procedures decide membership, the vehicle scope and every rule, so a vehicle of
another fleet or outside the member's scope answers 404 `vehicle_not_found`, as if it did not exist."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from rada.api.models_fleet import TrackerIn, VehicleCreateIn, VehicleOut, VehiclesOut, VehicleStatusIn, VehicleUpdateIn
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, tenant_scope
from rada.api.services import Services, services
from rada.core.errors import NotFound
from rada.fleet.models import VehicleFilter, VehicleStatus
from rada.identity.actor import Actor

router = APIRouter(prefix="/fleet/vehicles", tags=["fleet"], dependencies=[Depends(rate_limited("api"))])
VIEW = [Depends(requires("fleet_view"))]
EDIT = [Depends(requires("vehicles_edit"))]
TRACKING = [*EDIT, Depends(requires_step_up)]
"""Each of these stops tracking a vehicle or moves it to another unit as of now, so a stolen session alone cannot
take a vehicle off the live map."""
LIMIT_MAX = 1000
"""`fleet.vehicles_list` refuses more too; the bound here puts it in the schema the frontend reads."""
OFFSET_MAX = 999_999_999
"""`fleet.vehicle_filter_check` refuses more digits than this, so a huge offset is a 422 and never a failed cast."""


@router.get("", response_model=VehiclesOut, dependencies=VIEW)
async def vehicles_list(
    status: VehicleStatus | None = None,
    q: Annotated[
        str | None, Query(min_length=1, max_length=16, description="Any part of the plate, any case, spaces ignored.")
    ] = None,
    with_device: bool | None = None,
    limit: Annotated[int | None, Query(ge=1, le=LIMIT_MAX, description="200 when left out.")] = None,
    offset: Annotated[int, Query(ge=0, le=OFFSET_MAX, description="Vehicles to skip, for a later page.")] = 0,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> VehiclesOut:
    """One page by plate, with how many there are in all. A member with a vehicle scope sees only those plates."""
    chosen = VehicleFilter(status=status, q=q, with_device=with_device, limit=limit, offset=offset)
    found = await svc.fleet.vehicles_list(actor.user_id, tenant, chosen)
    total = await svc.fleet.vehicles_count(actor.user_id, tenant, chosen)
    return VehiclesOut(items=[VehicleOut.of(v) for v in found], total=total)


@router.post("", status_code=201, response_model=VehicleOut, dependencies=EDIT)
async def vehicle_create(
    body: VehicleCreateIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> VehicleOut:
    """`active`, with no tracker and no payment target. A plate is one vehicle's across Rada (409 `plate_in_use`)."""
    return VehicleOut.of(await svc.fleet.vehicle_create(actor.user_id, tenant, body.plate, body.model))


@router.get("/{vehicle_id}", response_model=VehicleOut, dependencies=VIEW)
async def vehicle_get(
    vehicle_id: UUID,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> VehicleOut:
    return VehicleOut.of(await svc.fleet.vehicle_get(actor.user_id, tenant, vehicle_id))


@router.patch("/{vehicle_id}", response_model=VehicleOut, dependencies=EDIT)
async def vehicle_update(
    vehicle_id: UUID,
    body: VehicleUpdateIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> VehicleOut:
    """The plate never changes: a new plate is a new vehicle, because trips and payments point at the old one."""
    updated = await svc.fleet.vehicle_update(
        actor.user_id, tenant, vehicle_id, body.model, body.seats, clear=body.clear()
    )
    return VehicleOut.of(updated)


@router.post("/{vehicle_id}/status", status_code=204, dependencies=TRACKING)
async def vehicle_set_status(
    vehicle_id: UUID,
    body: VehicleStatusIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> Response:
    await svc.fleet.vehicle_set_status(actor.user_id, tenant, vehicle_id, body.status)
    return Response(status_code=204)


@router.put("/{vehicle_id}/tracker", response_model=VehicleOut, dependencies=TRACKING)
async def tracker_link(
    vehicle_id: UUID,
    body: TrackerIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> VehicleOut:
    """From now; the tracker that was on the vehicle comes off. 404 `device_not_found` for a unit outside the
    fleet's inventory, 409 `device_in_use` for one on another vehicle."""
    await svc.fleet.vehicle_link_device(actor.user_id, tenant, vehicle_id, body.imei)
    return VehicleOut.of(await svc.fleet.vehicle_get(actor.user_id, tenant, vehicle_id))


@router.delete("/{vehicle_id}/tracker", status_code=204, dependencies=TRACKING)
async def tracker_unlink(
    vehicle_id: UUID,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> Response:
    """404 `not_found` when the vehicle has no tracker on it."""
    if not await svc.fleet.vehicle_unlink_device(actor.user_id, tenant, vehicle_id):
        raise NotFound()
    return Response(status_code=204)
