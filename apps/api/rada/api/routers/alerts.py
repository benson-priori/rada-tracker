"""Expose the existing tenant alert reads and idempotent acknowledgement.

Paging is performed by the stored procedure, using its (raised_at, id) keyset.
No alert policy, persistence rule or notification delivery is implemented here.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query

from rada.alerts.models import AlertFilter
from rada.api.models_alerts import AcknowledgeIn, AlertCursor, AlertOut, AlertsOut, AlertsQuery
from rada.api.security.deps import current_actor, rate_limited, requires, tenant_scope
from rada.api.services import Services, services
from rada.identity.actor import Actor

router = APIRouter(prefix="/alerts", tags=["alerts"], dependencies=[Depends(rate_limited("api"))])


@router.get("", response_model=AlertsOut, dependencies=[Depends(requires("fleet_view"))])
async def alerts_list(
    query: Annotated[AlertsQuery, Query()],
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> AlertsOut:
    cursor = AlertCursor.read(query.cursor)
    rows = await svc.alerts.list_for_tenant(
        actor.user_id,
        tenant,
        AlertFilter(
            status=query.status,
            kind=query.kind,
            vehicle=query.vehicle,
            since=query.since,
            before_at=cursor.at if cursor else None,
            before_id=cursor.id if cursor else None,
            limit=query.limit + 1,
        ),
    )
    page = rows[: query.limit]
    next_cursor = None
    if len(rows) > query.limit:
        last = page[-1]
        next_cursor = AlertCursor(at=last.raised_at, id=last.id).encoded()
    return AlertsOut(items=[AlertOut.of(alert) for alert in page], next_cursor=next_cursor)


@router.post("/{alert_id}/acknowledge", response_model=AlertOut, dependencies=[Depends(requires("alerts_manage"))])
async def acknowledge(
    alert_id: UUID,
    body: Annotated[AcknowledgeIn, Body(default_factory=AcknowledgeIn)],
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> AlertOut:
    return AlertOut.of(await svc.alerts.acknowledge(actor.user_id, tenant, alert_id))
