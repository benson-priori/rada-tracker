"""Staff onboarding: staff create users and fleets; there is no self sign-up. The procedures decide every permission
(an owner user needs `customers_edit`, a technician `technicians_edit`, staff `staff_manage`); the gates here stop a
non-staff caller early and ask for the step-up the policy names."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from rada.api.models import (
    FleetCreateIn,
    FleetOut,
    FleetsOut,
    FleetStatusIn,
    UserCreateIn,
    UserOut,
    UsersOut,
    UserStatusIn,
)
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, runtime
from rada.api.services import Services, services
from rada.core.errors import StepUpRequired
from rada.identity.actor import Actor
from rada.identity.users import UserFilter, UserKind, UserStatus
from rada.tenancy.models import TenantFilter, TenantKind, TenantStatus

router = APIRouter(
    prefix="/staff", tags=["staff"], dependencies=[Depends(rate_limited("api")), Depends(requires("customers_view"))]
)

Limit = Annotated[int | None, Query(ge=1, le=500)]
Search = Annotated[str | None, Query(min_length=1, max_length=120)]
NO_STEP_UP_KIND: UserKind = "owner_user"
"""The one kind created without a step-up (`customers_edit`); any other kind, a future one included, needs it."""


@router.post("/users", status_code=201, response_model=UserOut)
async def user_create(
    body: UserCreateIn,
    request: Request,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> UserOut:
    if body.kind != NO_STEP_UP_KIND and not actor.is_stepped_up(runtime(request).clock.now()):
        raise StepUpRequired()
    user = await svc.users.user_create(actor.user_id, body.kind, body.phone, body.email, body.name, body.role)
    return UserOut.of(await svc.users.user_get(actor.user_id, user))


@router.get("/users", response_model=UsersOut)
async def users_list(
    kind: UserKind | None = None,
    status: UserStatus | None = None,
    q: Search = None,
    limit: Limit = None,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> UsersOut:
    found = await svc.users.users_list(actor.user_id, UserFilter(kind=kind, status=status, q=q, limit=limit))
    return UsersOut(items=[UserOut.of(u) for u in found])


@router.get("/users/{user_id}", response_model=UserOut)
async def user_get(user_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)) -> UserOut:
    return UserOut.of(await svc.users.user_get(actor.user_id, user_id))


@router.post("/users/{user_id}/status", status_code=204, dependencies=[Depends(requires_step_up)])
async def user_set_status(
    user_id: UUID, body: UserStatusIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> Response:
    """Always behind a step-up: disabling signs a user out, and the route cannot tell the target's kind unread."""
    await svc.users.user_set_status(actor.user_id, user_id, body.status)
    return Response(status_code=204)


@router.post("/fleets", status_code=201, response_model=FleetOut, dependencies=[Depends(requires("customers_edit"))])
async def fleet_create(
    body: FleetCreateIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> FleetOut:
    """For an owner user staff created first; the owner's membership comes with the fleet."""
    return FleetOut.of(await svc.tenancy.tenant_create(actor.user_id, body.kind, body.name, body.owner_user_id))


@router.get("/fleets", response_model=FleetsOut)
async def fleets_list(
    kind: TenantKind | None = None,
    status: TenantStatus | None = None,
    q: Search = None,
    limit: Limit = None,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> FleetsOut:
    found = await svc.tenancy.tenants_list(actor.user_id, TenantFilter(kind=kind, status=status, q=q, limit=limit))
    return FleetsOut(items=[FleetOut.of(t) for t in found])


@router.get("/fleets/{tenant_id}", response_model=FleetOut)
async def fleet_get(
    tenant_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> FleetOut:
    return FleetOut.of(await svc.tenancy.tenant_get(actor.user_id, tenant_id))


@router.post(
    "/fleets/{tenant_id}/status",
    status_code=204,
    dependencies=[Depends(requires("customers_edit")), Depends(requires_step_up)],
)
async def fleet_set_status(
    tenant_id: UUID, body: FleetStatusIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> Response:
    """Behind a step-up: suspending locks every member out and stops the fleet's work. Members keep their rows;
    every tenant procedure refuses a fleet that is not active."""
    await svc.tenancy.tenant_set_status(actor.user_id, tenant_id, body.status)
    return Response(status_code=204)
