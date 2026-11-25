"""Expose the tenant alert reads, idempotent acknowledgement, the member's own alert switches, and the staff
thresholds of the alert rules.

Paging is performed by the stored procedure, using its (raised_at, id) keyset. The switches belong to the caller's
own membership in the fleet of the session: no route takes a user or a tenant, so one member can neither read nor
change another's. No alert policy, persistence rule or notification delivery is implemented here.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query

from rada.alerts.models import AlertFilter
from rada.api.models_alerts import (
    AcknowledgeIn,
    AlertCursor,
    AlertOut,
    AlertPreferencesIn,
    AlertPreferencesOut,
    AlertRulesIn,
    AlertRulesOut,
    AlertsOut,
    AlertsQuery,
)
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, tenant_scope
from rada.api.services import Services, services
from rada.identity.actor import Actor

router = APIRouter(prefix="/alerts", tags=["alerts"], dependencies=[Depends(rate_limited("api"))])
me_router = APIRouter(
    prefix="/me/alert-preferences",
    tags=["alerts"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("fleet_view"))],
)
staff_router = APIRouter(
    prefix="/staff/alert-rules",
    tags=["staff"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("platform_settings"))],
)


@router.get("", response_model=AlertsOut, dependencies=[Depends(requires("fleet_view"))])
async def alerts_list(
    query: Annotated[AlertsQuery, Query()],
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> AlertsOut:
    """Newest first. Kinds the caller turned off for themselves are left out."""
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


@router.get("/{alert_id}", response_model=AlertOut, dependencies=[Depends(requires("fleet_view"))])
async def alert_get(
    alert_id: UUID,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> AlertOut:
    """One alert, as a push tap opens it (the push carries only `alert_id`). Another fleet's alert, or one outside
    the caller's vehicle scope, answers 404 `alert_not_found`, the same as an unknown id."""
    return AlertOut.of(await svc.alerts.alert_get(actor.user_id, tenant, alert_id))


@router.post("/{alert_id}/acknowledge", response_model=AlertOut, dependencies=[Depends(requires("alerts_manage"))])
async def acknowledge(
    alert_id: UUID,
    body: Annotated[AcknowledgeIn, Body(default_factory=AcknowledgeIn)],
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> AlertOut:
    return AlertOut.of(await svc.alerts.acknowledge(actor.user_id, tenant, alert_id))


@me_router.get("", response_model=AlertPreferencesOut)
async def preferences_get(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> AlertPreferencesOut:
    """Every switch is on until the member turns it off."""
    return AlertPreferencesOut.of(await svc.alerts.preferences(actor.user_id, tenant))


@me_router.put("", response_model=AlertPreferencesOut)
async def preferences_put(
    body: AlertPreferencesIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> AlertPreferencesOut:
    """Sets every switch; repeating the same body changes nothing. A notice already queued for a kind turned off
    is dropped when the worker claims it."""
    switches = await svc.alerts.preferences_set(actor.user_id, tenant, body.model_dump())
    return AlertPreferencesOut.of(switches)


@staff_router.get("", response_model=AlertRulesOut)
async def rules_get(actor: Actor = Depends(current_actor), svc: Services = Depends(services)) -> AlertRulesOut:
    return AlertRulesOut.of(await svc.alerts.rules(actor.user_id))


@staff_router.put("", response_model=AlertRulesOut, dependencies=[Depends(requires_step_up)])
async def rules_put(
    body: AlertRulesIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> AlertRulesOut:
    """Every threshold over `expected_version`. On 409 `rules_stale`, reload, show the newer values and set again.
    The worker reads them on its next run."""
    return AlertRulesOut.of(await svc.alerts.rules_set(actor.user_id, body.expected_version, body.rules()))
