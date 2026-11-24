"""A fleet's trip history, from inside the fleet (`X-Rada-Tenant` picks which): one operating day's trips and one
trip with its checkpoints. The procedures decide membership, the vehicle scope and who sees money, so a trip of
another fleet or on a vehicle outside the member's scope answers 404 `trip_not_found`, as if it did not exist."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from rada.api.models_trips import TripDetailOut, TripsOut, TripTrackOut
from rada.api.security.deps import current_actor, rate_limited, requires, tenant_scope
from rada.api.services import Services, services
from rada.identity.actor import Actor
from rada.trips.track import draw

router = APIRouter(
    prefix="/trips",
    tags=["trips"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("fleet_view"))],
)
LIMIT_MAX = 200
Day = Annotated[date, Query(description="An operating day, 03:00 to 03:00 Nairobi, so a 02:00 trip is the night's.")]


@router.get("", response_model=TripsOut)
async def trips_list(
    day: Day,
    vehicle_id: UUID | None = None,
    before: Annotated[UUID | None, Query(description="The previous page's `before`.")] = None,
    limit: Annotated[int, Query(ge=1, le=LIMIT_MAX)] = 50,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> TripsOut:
    """Newest first. A vehicle outside the member's scope, like an unknown one, has no trips rather than a 404."""
    return TripsOut.of(await svc.trips.day_page(actor.user_id, tenant, day, vehicle_id, before, limit))


@router.get("/{trip_id}", response_model=TripDetailOut)
async def trip_get(
    trip_id: UUID,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> TripDetailOut:
    """The trip and the checkpoints it was judged against. The checkpoints are read only once the trip is."""
    trip = await svc.trips.trip_get(actor.user_id, tenant, trip_id)
    return TripDetailOut.of_trip(trip, await svc.trips.checkpoints(actor.user_id, tenant, trip_id))


@router.get("/{trip_id}/track", response_model=TripTrackOut)
async def trip_track(
    trip_id: UUID,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> TripTrackOut:
    """The trip's own GPS line with invalid fixes, duplicates and impossible jumps left out, simplified to about 10 m
    and at most 500 points. A trip still under way returns what it has so far. The fixes are read only once the trip
    is, so a trip the member may not see is `trip_not_found`."""
    trip = await svc.trips.trip_get(actor.user_id, tenant, trip_id)
    return TripTrackOut.of(trip, draw(await svc.trips.track(actor.user_id, tenant, trip_id)))
