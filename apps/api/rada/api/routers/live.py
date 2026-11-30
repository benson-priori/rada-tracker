"""A fleet's live map, from inside the fleet (`X-Rada-Tenant` picks which): where each active vehicle is now, the
trips under way, and the map style to draw them on. Membership and the vehicle scope are decided by the procedures,
so a scoped member's map holds only their plates. Maps refresh on a timer, so these reads are charged to the "live"
daily pool rather than the member's own allowance: a map left open never locks them out of sign-in or other screens."""

from uuid import UUID

from fastapi import APIRouter, Depends

from rada.api.models_live import FleetStatusOut, LiveTripOut, LiveTripsOut, MapOut, PositionOut, PositionsOut
from rada.api.models_zones import MapLayersOut, MapRouteOut, ZoneOut
from rada.api.security.deps import current_actor, daily_pool, rate_limited, requires, tenant_scope
from rada.api.services import Services, services
from rada.fleet.status import fleet_status
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/live",
    tags=["live"],
    dependencies=[Depends(rate_limited("api")), Depends(daily_pool("live")), Depends(requires("fleet_view"))],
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


@router.get("/status", response_model=FleetStatusOut)
async def status(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> FleetStatusOut:
    """Each vehicle the member may see as live, stopped, offline or unknown, with the counts. Not paged: the fleet's
    size bounds it, like `/live/positions`."""
    return FleetStatusOut.of(fleet_status(await svc.fleet.vehicle_statuses(actor.user_id, tenant)))


@router.get("/trips", response_model=LiveTripsOut)
async def trips(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> LiveTripsOut:
    found = await svc.trips.live_for_tenant(actor.user_id, tenant)
    return LiveTripsOut(items=[LiveTripOut.of(t) for t in found])


@router.get("/layers", response_model=MapLayersOut)
async def layers(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> MapLayersOut:
    """The published zones and their learned routes, both read from the set returned first, so a publish between the
    reads cannot mix versions. Null version and empty lists until the fleet first publishes."""
    current = await svc.fleet.zone_set_current(actor.user_id, tenant)
    if current is None:
        return MapLayersOut(zone_set_version=None, zones=[], routes=[])
    zones = await svc.fleet.zones_list(actor.user_id, tenant, current.id)
    routes = await svc.fleet.zone_routes_list(actor.user_id, tenant, current.id)
    return MapLayersOut(
        zone_set_version=current.version,
        zones=[ZoneOut.of(z) for z in zones],
        routes=[MapRouteOut.of(r) for r in routes],
    )


@router.get("/map", response_model=MapOut, dependencies=[Depends(current_actor), Depends(tenant_scope)])
async def map_style(svc: Services = Depends(services)) -> MapOut:
    """The same for every fleet; asked from inside one so the route answers only a member."""
    return MapOut(style_url=svc.map_style_url)
