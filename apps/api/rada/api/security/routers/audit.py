"""The whole audit log for Rada staff holding `audit_view_all` (super only). The procedure checks the permission and
the filter again, and writes one `audit.viewed` row for every page it answers, so a fleet's own audit view shows that
staff read its log."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from rada.api.security.deps import current_actor, rate_limited, requires
from rada.api.security.models import AuditEntryOut, AuditPageOut
from rada.api.services import Services, services
from rada.identity.actor import Actor
from rada.identity.audit import PAGE_MAX, WHAT_PATTERN, AuditFilter

router = APIRouter(
    prefix="/staff/audit",
    tags=["audit"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("audit_view_all"))],
)


@router.get("", response_model=AuditPageOut)
async def audit_list(
    tenant: UUID | None = None,
    actor_id: Annotated[UUID | None, Query(alias="actor")] = None,
    what: Annotated[str | None, Query(pattern=WHAT_PATTERN)] = None,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 100,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> AuditPageOut:
    """Newest first. `what` is an action or a prefix ending in a dot. `before` in the answer is the id to pass for
    the next page, null when this page is not full."""
    rows = await svc.audit.list_all(
        actor.user_id, AuditFilter(tenant=tenant, actor=actor_id, what=what, before=before, limit=limit)
    )
    return AuditPageOut(
        items=[AuditEntryOut(id=r.id, at=r.at, actor=r.actor, tenant=r.tenant, what=r.what, meta=r.meta) for r in rows],
        before=rows[-1].id if len(rows) == limit else None,
    )
