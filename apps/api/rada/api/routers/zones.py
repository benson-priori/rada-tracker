"""A fleet's zones, from inside the fleet (`X-Rada-Tenant` picks which). Every member reads the published set the trip
engine measures trips against. A member with `zones_edit` edits a draft, which starts as a copy of the published set,
and publishes it as the next version, or names one area, or
renames one, and publishes it alone. The procedures keep every published set
as history and decide each zone rule, so a zone of another fleet answers 404 `zone_not_found`, as if it did not
exist."""

from uuid import UUID

from fastapi import APIRouter, Depends, Response

from rada.api.models_zones import (
    AreaIn,
    ZoneDraftOut,
    ZoneIn,
    ZoneNamesIn,
    ZoneOut,
    ZonePublishIn,
    ZoneSetOut,
    ZonesOut,
    draft_tag,
)
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, tenant_scope
from rada.api.services import Services, services
from rada.core.errors import Conflict, NotFound
from rada.fleet.models import Zone, ZoneSet
from rada.identity.actor import Actor

router = APIRouter(prefix="/fleet/zones", tags=["fleet"], dependencies=[Depends(rate_limited("api"))])
EDIT = [Depends(requires("zones_edit"))]
PUBLISH = [*EDIT, Depends(requires_step_up)]
"""Publishing changes the geometry every trip of the fleet is recognised under from now on, so a stolen session alone
cannot redraw the fleet."""


async def open_draft(svc: Services, actor: Actor, tenant: UUID) -> tuple[ZoneSet | None, list[Zone]]:
    found = await svc.fleet.zone_set_current(actor.user_id, tenant, include_draft=True)
    if found is None or found.status != "draft":
        return None, []
    return found, await svc.fleet.zones_list(actor.user_id, tenant, found.id)


@router.get("", response_model=ZonesOut, dependencies=[Depends(requires("fleet_view"))])
async def zones_list(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> ZonesOut:
    """The published set; the draft is not shown. The zones are read from the set just returned, so a publish between
    the two reads cannot mix versions."""
    current = await svc.fleet.zone_set_current(actor.user_id, tenant)
    if current is None:
        return ZonesOut(zone_set=None, items=[])
    zones = await svc.fleet.zones_list(actor.user_id, tenant, current.id)
    return ZonesOut(zone_set=ZoneSetOut.of(current), items=[ZoneOut.of(z) for z in zones])


@router.post("", status_code=201, response_model=ZoneOut, dependencies=PUBLISH)
async def area_name(
    body: AreaIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> ZoneOut:
    """One area, live at once as the next version; a draft left open is not published and gains it too. Sending the
    same area again returns the one already there. 409 `zone_name_taken` when another zone keeps the name,
    `zone_set_too_large` past 200 zones, `main_zone_required` for overnight parking in a fleet with no terminus."""
    named = await svc.fleet.zone_publish_one(
        actor.user_id, tenant, body.name, body.lat, body.lon, body.radius_m, body.overnight
    )
    return ZoneOut.of(named)


@router.put("/{zone_id}/names", response_model=ZoneOut, dependencies=PUBLISH)
async def zone_names(
    zone_id: UUID,
    body: ZoneNamesIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> ZoneOut:
    """What one published place is called, live at once as the next version; where it is and what it does stay. Sending
    the same names again changes nothing. 409 `zone_names_changed` when somebody else renamed it since it was shown,
    `zone_name_taken` when another place goes by one of the names."""
    return ZoneOut.of(await svc.fleet.zone_names_set(actor.user_id, tenant, zone_id, body.name, body.aliases))


@router.get("/draft", response_model=ZoneDraftOut, dependencies=EDIT)
async def draft_get(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> ZoneDraftOut:
    return ZoneDraftOut.of(*await open_draft(svc, actor, tenant))


@router.post("/draft", response_model=ZoneDraftOut, dependencies=EDIT)
async def draft_open(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> ZoneDraftOut:
    """A copy of the published set, or the draft already open, so opening the editor twice is safe."""
    draft = await svc.fleet.zone_set_create(actor.user_id, tenant)
    return ZoneDraftOut.of(draft, await svc.fleet.zones_list(actor.user_id, tenant, draft.id))


@router.post("/draft/zones", status_code=201, response_model=ZoneOut, dependencies=EDIT)
async def zone_add(
    body: ZoneIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> ZoneOut:
    """Into the draft, opening one when none is (409 `zone_set_too_large` past 200 zones)."""
    added = await svc.fleet.zone_upsert(
        actor.user_id, tenant, None, body.name, body.lat, body.lon, body.radius_m, body.main
    )
    return ZoneOut.of(added)


@router.put("/draft/zones/{zone_id}", response_model=ZoneOut, dependencies=EDIT)
async def zone_replace(
    zone_id: UUID,
    body: ZoneIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> ZoneOut:
    """A zone of the draft. 409 `zone_set_published` for a zone of a published set: open the draft and use its id."""
    saved = await svc.fleet.zone_upsert(
        actor.user_id, tenant, zone_id, body.name, body.lat, body.lon, body.radius_m, body.main
    )
    return ZoneOut.of(saved)


@router.delete("/draft/zones/{zone_id}", status_code=204, dependencies=EDIT)
async def zone_remove(
    zone_id: UUID,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> Response:
    """404 `not_found` when the zone is not in the draft, so a repeat is safe to ignore."""
    if not await svc.fleet.zone_delete(actor.user_id, tenant, zone_id):
        raise NotFound()
    return Response(status_code=204)


@router.post("/draft/publish", response_model=ZoneSetOut, dependencies=PUBLISH)
async def draft_publish(
    body: ZonePublishIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> ZoneSetOut:
    """The draft as shown becomes the next version, which trips record from now on. 409 `draft_changed` when it was
    edited or replaced since its `tag` was read; 409 `zone_set_empty`, `zone_set_too_large` or `main_zone_required`
    when it cannot be published (1 to 200 zones, at least one main)."""
    draft, zones = await open_draft(svc, actor, tenant)
    if draft is not None and draft_tag(draft, zones) != body.tag:
        raise Conflict("the draft changed since it was shown", "draft_changed")
    return ZoneSetOut.of(await svc.fleet.zone_set_publish(actor.user_id, tenant))
