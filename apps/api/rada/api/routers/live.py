"""A fleet's live map, from inside the fleet (`X-Rada-Tenant` picks which): where each active vehicle is now, the
trips under way, and the map style to draw them on. Membership and the vehicle scope are decided by the procedures,
so a scoped member's map holds only their plates."""

from uuid import UUID

from fastapi import APIRouter, Depends

from rada.api.models_live import LiveTripOut, LiveTripsOut, MapOut, PositionOut, PositionsOut
from rada.api.security.deps import current_actor, rate_limited, requires, tenant_scope
from rada.api.services import Services, services
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/live",
    tags=["live"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("fleet_view"))],
)


@router.get("/positions", response_model=PositionsOut)
async def positions(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> PositionsOut:
    """Not paged: one row per active vehicle, which the fleet's size bounds."""
    found = await svc.fleet.latest_positions(actor.user_id, tenant)
    return PositionsOut(items=[PositionOut.of(p) for p in found])


@router.get("/trips", response_model=LiveTripsOut)
async def trips(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> LiveTripsOut:
    found = await svc.trips.live_for_tenant(actor.user_id, tenant)
    return LiveTripsOut(items=[LiveTripOut.of(t) for t in found])


@router.get("/map", response_model=MapOut, dependencies=[Depends(current_actor), Depends(tenant_scope)])
async def map_style(svc: Services = Depends(services)) -> MapOut:
    """The same for every fleet; asked from inside one so the route answers only a member."""
    return MapOut(style_url=svc.map_style_url)
