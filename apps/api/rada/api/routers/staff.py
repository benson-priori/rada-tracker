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
    FleetUpdateIn,
    StaffAlertPhoneIn,
    StaffRoleIn,
    TransferOut,
    TransfersOut,
    UserCreateIn,
    UserOut,
    UserRoleGrantIn,
    UsersOut,
    UserStatusIn,
)
from rada.api.paging import Offset, search
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, runtime
from rada.api.security.models import PasswordLinkSentOut
from rada.api.services import Services, services
from rada.core.errors import StepUpRequired
from rada.identity.actor import Actor
from rada.identity.users import UserFilter, UserKind, UserStatus
from rada.tenancy.models import TenantFilter, TenantKind, TenantStatus

router = APIRouter(
    prefix="/staff", tags=["staff"], dependencies=[Depends(rate_limited("api")), Depends(requires("customers_view"))]
)

Limit = Annotated[int | None, Query(ge=1, le=500)]
Search = search(120, "Any part of the name, or of a user's phone or email.")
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
    offset: Offset = 0,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> UsersOut:
    """One page, newest first, with how many there are in all. Both reads leave an audit row."""
    chosen = UserFilter(kind=kind, status=status, q=q, limit=limit, offset=offset)
    found = await svc.users.users_list(actor.user_id, chosen)
    total = await svc.users.users_count(actor.user_id, chosen)
    return UsersOut(items=[UserOut.of(u) for u in found], total=total)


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


@router.put(
    "/users/{user_id}/role",
    status_code=204,
    dependencies=[Depends(requires("staff_manage")), Depends(requires_step_up)],
)
async def staff_role_set(
    user_id: UUID, body: StaffRoleIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> Response:
    await svc.users.staff_role_set(actor.user_id, user_id, body.role)
    return Response(status_code=204)


@router.post("/users/{user_id}/roles", status_code=204, dependencies=[Depends(requires_step_up)])
async def user_role_grant(
    user_id: UUID, body: UserRoleGrantIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> Response:
    """Adds a kind to an existing user, so one account can sign in to the office and the owner or fundi app. Always
    behind a step-up: it widens what an account can reach. The procedure picks the permission by kind
    (`customers_edit`, `technicians_edit`, `staff_manage`) and answers `400 phone_invalid` when an owner or technician
    kind is asked for an account with no phone, `400 email_invalid` when staff is asked for one with no email,
    `409 role_held` when the user already holds the kind."""
    await svc.users.user_role_grant(actor.user_id, user_id, body.kind, body.role)
    return Response(status_code=204)


@router.post(
    "/users/{user_id}/password-link",
    status_code=202,
    response_model=PasswordLinkSentOut,
    dependencies=[Depends(requires("staff_manage")), Depends(requires_step_up)],
)
async def staff_password_link_send(
    user_id: UUID, request: Request, actor: Actor = Depends(current_actor)
) -> PasswordLinkSentOut:
    """Emails a staff user who has no password a link to choose one, valid once for 24 hours; sending again voids the
    last link. `409 password_set` when they already have one, `404 user_unknown` for anyone but an active staff user,
    `400 email_undeliverable`/`503 email_unavailable` when the email cannot go, `503 office_app_url_unset` when the
    office address is not configured. The link itself never comes back to the sender."""
    sent = await runtime(request).identity.staff_password_link_send(actor, user_id)
    return PasswordLinkSentOut(sent_to=sent.sent_to, expires_at=sent.expires_at)


@router.put(
    "/users/{user_id}/alert-phone",
    status_code=204,
    dependencies=[Depends(requires("staff_manage")), Depends(requires_step_up)],
)
async def staff_alert_phone_set(
    user_id: UUID, body: StaffAlertPhoneIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> Response:
    await svc.users.staff_phone_set(actor.user_id, user_id, body.phone)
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
    offset: Offset = 0,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> FleetsOut:
    """One page, newest first, with how many there are in all."""
    chosen = TenantFilter(kind=kind, status=status, q=q, limit=limit, offset=offset)
    found = await svc.tenancy.tenants_list(actor.user_id, chosen)
    total = await svc.tenancy.tenants_count(actor.user_id, chosen)
    return FleetsOut(items=[FleetOut.of(t) for t in found], total=total)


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


@router.patch(
    "/fleets/{tenant_id}",
    response_model=FleetOut,
    dependencies=[Depends(requires("customers_edit")), Depends(requires_step_up)],
)
async def fleet_update(
    tenant_id: UUID, body: FleetUpdateIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> FleetOut:
    """Behind a step-up: the fleet name and the owner's name and email. The owner's phone is theirs to change."""
    return FleetOut.of(
        await svc.tenancy.customer_update(actor.user_id, tenant_id, body.name, body.owner_name, body.owner_email)
    )


@router.get("/fleets/{tenant_id}/ownership-transfers", response_model=TransfersOut)
async def fleet_transfers_list(
    tenant_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> TransfersOut:
    """Newest first. Staff see both parties' numbers for the identity check."""
    found = await svc.tenancy.ownership_transfers_list(actor.user_id, tenant_id)
    return TransfersOut(items=[TransferOut.of(t, viewer="staff") for t in found])


@router.post(
    "/ownership-transfers/{transfer_id}/confirm",
    response_model=TransferOut,
    dependencies=[Depends(requires("customers_edit")), Depends(requires_step_up)],
)
async def transfer_confirm(
    transfer_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> TransferOut:
    """Behind a step-up, after the office has verified both owners. It completes if the target already accepted,
    and then both parties are told ownership has moved."""
    transfer = await svc.transfers.confirm(actor.user_id, transfer_id)
    return TransferOut.of(transfer, viewer="staff")


@router.delete(
    "/ownership-transfers/{transfer_id}", status_code=204, dependencies=[Depends(requires("customers_edit"))]
)
async def transfer_cancel(
    transfer_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> Response:
    """Staff stop a transfer; cancelling a closed one is a no-op."""
    await svc.tenancy.ownership_transfer_cancel(actor.user_id, transfer_id)
    return Response(status_code=204)
