"""A fleet's team, from inside the fleet (`X-Rada-Tenant` picks which): its members and the invites into it, and the
invitee's accept. Every path id is checked inside the actor's fleet by the procedures, so another fleet's member or
invite answers as if it did not exist."""

import asyncio
import logging
from functools import partial
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from rada.api.models import (
    InviteAcceptIn,
    InviteIn,
    InviteOut,
    InviteSentOut,
    InvitesOut,
    MemberOut,
    MemberSetIn,
    MembersOut,
)
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, tenant_scope
from rada.api.security.models import MembershipOut
from rada.api.services import Services, services
from rada.core.errors import NotFound
from rada.identity.actor import Actor

log = logging.getLogger("rada.api.team")
router = APIRouter(tags=["team"], dependencies=[Depends(rate_limited("api"))])
MANAGE = [Depends(requires("team_manage")), Depends(requires_step_up)]
SMS_WAIT_S = 8.0
"""How long an invite waits on its SMS before answering `pending`, inside Caddy's 10 s read timeout; the send
goes on, so a retry does not replace an invite whose SMS is still on its way."""
_sending: set[asyncio.Task] = set()


@router.get("/team/members", response_model=MembersOut, dependencies=[Depends(requires("fleet_view"))])
async def members_list(
    actor: Actor = Depends(current_actor), tenant: UUID = Depends(tenant_scope), svc: Services = Depends(services)
) -> MembersOut:
    """Owner first."""
    phones = actor.can("team_manage")
    found = await svc.tenancy.members_list(actor.user_id, tenant)
    return MembersOut(items=[MemberOut.of(m, phone=phones) for m in found])


@router.put("/team/members/{user_id}", status_code=204, dependencies=MANAGE)
async def member_set(
    user_id: UUID,
    body: MemberSetIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> Response:
    """The owner's own row changes only by an ownership transfer (409 `owner_immutable`)."""
    await svc.tenancy.member_set_role(actor.user_id, tenant, user_id, body.role, body.vehicle_scope)
    return Response(status_code=204)


@router.delete("/team/members/{user_id}", status_code=204, dependencies=MANAGE)
async def member_remove(
    user_id: UUID,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> Response:
    """A user left with no fleet is signed out everywhere."""
    if not await svc.tenancy.member_remove(actor.user_id, tenant, user_id):
        raise NotFound()
    return Response(status_code=204)


@router.get("/team/invites", response_model=InvitesOut, dependencies=[Depends(requires("team_manage"))])
async def invites_list(actor: Actor = Depends(current_actor), svc: Services = Depends(services)) -> InvitesOut:
    """Open invites, newest first."""
    return InvitesOut(items=[InviteOut.of(i) for i in await svc.invites.list(actor)])


@router.post("/team/invites", status_code=201, response_model=InviteSentOut, dependencies=MANAGE)
async def invite_create(
    body: InviteIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> InviteSentOut:
    """The invite commits before its SMS goes; the answer says how the SMS went. Inviting the same number again
    replaces the open invite, which is how an owner resends one."""
    result = await svc.invites.create(actor, body.phone, body.role, body.vehicle_scope)
    task = asyncio.ensure_future(result.send())
    _sending.add(task)
    task.add_done_callback(_sending.discard)
    try:
        sms = await asyncio.wait_for(asyncio.shield(task), SMS_WAIT_S)
    except TimeoutError:
        task.add_done_callback(partial(_late_failure, result.invite.id))
        sms = "pending"
    return InviteSentOut(invite=InviteOut.of(result.invite), sms=sms)


def _late_failure(invite_id: UUID, task: asyncio.Task) -> None:
    """A send answered `pending` has no request left to fail, so its failure is logged here or nowhere."""
    if not task.cancelled() and task.exception() is not None:
        log.error("invite_sms_failed invite=%s", invite_id, exc_info=task.exception())


@router.delete("/team/invites/{invite_id}", status_code=204, dependencies=[Depends(requires("team_manage"))])
async def invite_revoke(
    invite_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> Response:
    if not await svc.invites.revoke(actor, invite_id):
        raise NotFound()
    return Response(status_code=204)


@router.post("/invites/accept", response_model=MembershipOut)
async def invite_accept(
    body: InviteAcceptIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> MembershipOut:
    """The signed-in invitee joins; every refusal is 404 `invite_not_found`. The token comes in the body because the
    link carries it in the fragment, which never reaches a server."""
    m = await svc.invites.accept(actor, body.token)
    scope = sorted(m.vehicle_scope) if m.vehicle_scope is not None else None
    return MembershipOut(tenant_id=m.tenant_id, role=m.role, vehicle_scope=scope)
