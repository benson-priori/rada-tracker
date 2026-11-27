"""Which members a vehicle belongs to, from inside the fleet (`X-Rada-Tenant` picks which). The member-first side of
the same setting is `PUT /team/members/{user_id}`, which writes one member's whole vehicle scope; this route writes
one vehicle across the whole team. The procedure decides membership, the vehicle scope and every rule, so a vehicle
of another fleet or outside the caller's own scope answers 404 `vehicle_not_found`, as if it did not exist."""

from uuid import UUID

from fastapi import APIRouter, Depends, Response

from rada.api.models_vehicle_members import VehicleMembersIn
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, tenant_scope
from rada.api.services import Services, services
from rada.identity.actor import Actor

router = APIRouter(prefix="/fleet/vehicles", tags=["fleet"], dependencies=[Depends(rate_limited("api"))])
MANAGE = [Depends(requires("team_manage")), Depends(requires_step_up)]
"""Saying who may see a vehicle is a team change, so it takes the same permission and step-up as the team routes."""


@router.put("/{vehicle_id}/members", status_code=204, dependencies=MANAGE)
async def vehicle_members_set(
    vehicle_id: UUID,
    body: VehicleMembersIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> Response:
    """The named members gain this vehicle's plate, the other members with a scope of their own lose it, and a member
    who sees every vehicle is left that way. An empty list means no member is scoped to this vehicle. A member id
    that is not in this fleet refuses the whole call (400 `member_unknown`)."""
    await svc.tenancy.vehicle_members_set(actor.user_id, tenant, vehicle_id, body.user_ids)
    return Response(status_code=204)
