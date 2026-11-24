"""A fleet's noise runs, from inside the fleet (`X-Rada-Tenant` picks which): which kinds the fleet shows, the owner's
own choice per kind, and one vehicle's runs of the shown kinds on an operating day.

Every member with `fleet_view` reads; a member with `zones_edit`, who runs the fleet's places and holds no vehicle
scope, sets the fleet's own choice, which wins over the value the office set and falls back to it when cleared. The
choice is display only: a shown kind appears beside the day's trips and never inside a trip count, pay or report
total. The procedures decide membership and the vehicle scope, so a vehicle the member may not see is 404
`vehicle_not_found`, the same whether it is unknown, another fleet's or outside their scope."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from rada.api.models_noise import NoiseRunsOut, VisibilityIn, VisibilityOut
from rada.api.security.deps import current_actor, rate_limited, requires, tenant_scope
from rada.api.services import Services, services
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/fleet/noise-runs",
    tags=["fleet"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("fleet_view"))],
)
Day = Annotated[date, Query(description="An operating day, 03:00 to 03:00 Nairobi, so a 02:00 run is the night's.")]


@router.get("/visibility", response_model=VisibilityOut)
async def visibility_get(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> VisibilityOut:
    """All four kinds with what this fleet shows, whoever set it. Hidden is the answer for a kind nobody has set."""
    return VisibilityOut.of(await svc.noise.visible_kinds(actor.user_id, tenant))


@router.put("/visibility", response_model=VisibilityOut, dependencies=[Depends(requires("zones_edit"))])
async def visibility_set(
    body: VisibilityIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> VisibilityOut:
    """Shows or hides one kind for this fleet; `shown` null clears the fleet's own choice and follows the office's
    value again. The answer is every kind as it now stands, read back from the database."""
    await svc.noise.set_by_owner(actor.user_id, tenant, body.kind, body.shown)
    return VisibilityOut.of(await svc.noise.visible_kinds(actor.user_id, tenant))


@router.get("", response_model=NoiseRunsOut)
async def runs_list(
    day: Day,
    vehicle_id: UUID,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> NoiseRunsOut:
    """Newest first, of the shown kinds only, so a hidden kind has no rows. A vehicle the member may not see is 404
    `vehicle_not_found`, which tells them nothing about whose it is."""
    return NoiseRunsOut.of(vehicle_id, await svc.noise.runs_for_day(actor.user_id, tenant, vehicle_id, day))
