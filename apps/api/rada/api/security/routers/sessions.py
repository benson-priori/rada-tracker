from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, runtime
from rada.api.security.models import MembershipOut, MeOut, SessionOut, SessionsOut, SupportGrantOut
from rada.core.errors import NotFound
from rada.identity.actor import Actor

router = APIRouter(tags=["sessions"], dependencies=[Depends(rate_limited("api"))])


@router.get("/me", response_model=MeOut)
async def me(actor: Actor = Depends(current_actor)) -> MeOut:
    return MeOut(
        user_id=actor.user_id,
        kind=actor.kind,
        kinds=list(actor.kinds),
        role=actor.role,
        tenant_id=actor.tenant_id,
        memberships=[
            MembershipOut(
                tenant_id=m.tenant_id,
                role=m.role,
                vehicle_scope=sorted(m.vehicle_scope) if m.vehicle_scope is not None else None,
            )
            for m in actor.memberships
        ],
        permissions=sorted(actor.permissions),
        stepped_up_until=actor.stepped_up_until,
        cooling_until=actor.cooling_until,
        device_id=actor.device_id,
    )


@router.get("/sessions", response_model=SessionsOut)
async def list_sessions(request: Request, actor: Actor = Depends(current_actor)) -> SessionsOut:
    items = await runtime(request).identity.sessions_list(actor)
    return SessionsOut(
        items=[
            SessionOut(
                session_id=s.session_id,
                kind=s.kind,
                device_id=s.device_id,
                device_name=s.device_name,
                created_at=s.created_at,
                last_seen=s.last_seen,
                trusted_until=s.trusted_until,
                user_agent=s.user_agent,
                current=s.session_id == actor.session_id,
            )
            for s in items
        ]
    )


@router.delete("/sessions", status_code=204)
async def revoke_all(request: Request, actor: Actor = Depends(current_actor)) -> Response:
    await runtime(request).identity.revoke_all(actor)
    return Response(status_code=204)


@router.delete("/sessions/{session_id}", status_code=204)
async def revoke_one(session_id: UUID, request: Request, actor: Actor = Depends(current_actor)) -> Response:
    if not await runtime(request).identity.revoke(actor, session_id):
        raise NotFound()
    return Response(status_code=204)


@router.post(
    "/support-grants",
    response_model=SupportGrantOut,
    dependencies=[Depends(requires("support_grant")), Depends(requires_step_up)],
)
async def support_grant_create(request: Request, actor: Actor = Depends(current_actor)) -> SupportGrantOut:
    grant = await runtime(request).identity.support_grant_create(actor)
    return SupportGrantOut(grant_id=grant.grant_id, until=grant.until)


@router.delete("/support-grants/current", status_code=204, dependencies=[Depends(requires("support_grant"))])
async def support_grant_end(request: Request, actor: Actor = Depends(current_actor)) -> Response:
    await runtime(request).identity.support_grant_end(actor)
    return Response(status_code=204)
