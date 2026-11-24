"""A fleet's routes as the owner reads them: the usual trip per time-of-day band. Display only; a norm never changes a
trip, its judgement, pay or counts."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path

from rada.api.models_routes import RouteNormsOut
from rada.api.security.deps import current_actor, rate_limited, requires, tenant_scope
from rada.api.services import Services, services
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/routes",
    tags=["routes"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("fleet_view"))],
)
RouteKey = Annotated[str, Path(pattern=r"^[a-z0-9-]{1,60}$", description="1 to 60 lowercase letters, digits, hyphens.")]


@router.get("/{route_key}/norms", response_model=RouteNormsOut)
async def route_norms(
    route_key: RouteKey,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> RouteNormsOut:
    """The usual trip on one route of the fleet. A route the fleet has never driven, like one with too few trips, has
    no bands rather than a 404."""
    return RouteNormsOut.of(await svc.trips.route_norms(actor.user_id, tenant, route_key))
