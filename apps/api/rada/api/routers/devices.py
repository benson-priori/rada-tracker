"""Staff's tracker inventory: what is in stock and fitted, the trackers refused at connect, one tracker's commands, and
the four inventory decisions (add to stock, assign to a fleet, commissioned, quarantine cleared). Staff see every
tracker; the procedures check `inventory_view` and `inventory_edit` again and audit every change."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Response

from rada.api.models_devices import (
    IMEI_PATTERN,
    CommandOut,
    CommandsOut,
    DeviceStatus,
    QuarantineClearIn,
    RejectedListOut,
    RejectedOut,
    StockIn,
    TrackerAssignIn,
    TrackerOut,
    TrackersOut,
)
from rada.api.paging import Offset, TrackerSearch
from rada.api.security.deps import current_actor, object_or_404, rate_limited, requires, requires_step_up
from rada.api.services import Services, services
from rada.devices.admin import DeviceAdmin
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/staff/devices",
    tags=["devices"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("inventory_view"))],
)
EDIT = [Depends(requires("inventory_edit"))]
ImeiPath = Annotated[str, Path(pattern=IMEI_PATTERN)]
Limit = Annotated[int | None, Query(ge=1, le=500)]


def device_admin(actor: Actor = Depends(current_actor), svc: Services = Depends(services)) -> DeviceAdmin:
    return svc.devices(actor.user_id)


@router.get("", response_model=TrackersOut)
async def devices_list(
    status: DeviceStatus | None = None,
    tenant_id: UUID | None = None,
    online: bool | None = None,
    imei: Annotated[str | None, Query(pattern=r"^[0-9]{1,15}$")] = None,
    plate: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9 -]{1,16}$")] = None,
    q: TrackerSearch = None,
    limit: Limit = None,
    offset: Offset = 0,
    adm: DeviceAdmin = Depends(device_admin),
) -> TrackersOut:
    """One page in IMEI order, the one order that holds still while trackers report, 200 when `limit` is unset, with
    how many there are in all. `imei` and `plate` are prefixes."""
    chosen = {"status": status, "tenant_id": tenant_id, "online": online, "imei": imei, "plate": plate, "q": q}
    found = await adm.list_devices(**chosen, limit=limit, offset=offset)
    return TrackersOut(items=[TrackerOut.of(d) for d in found], total=await adm.devices_count(**chosen))


@router.post("", status_code=201, response_model=TrackerOut, dependencies=EDIT)
async def stock_add(body: StockIn, adm: DeviceAdmin = Depends(device_admin)) -> TrackerOut:
    """Adds a tracker to stock, or updates one still in stock: the model is replaced, a SIM or plate left out is
    kept. A fitted tracker is refused (409 `device_not_in_stock`), and a mistyped IMEI fails its check digit."""
    return TrackerOut.of(await adm.add_to_stock(body.imei, body.model, body.sim_iccid, body.plate))


@router.get("/rejected", response_model=RejectedListOut)
async def rejected_list(adm: DeviceAdmin = Depends(device_admin)) -> RejectedListOut:
    """Unknown trackers that tried to connect, most recent first, at most 500; adding one to stock removes it."""
    return RejectedListOut(items=[RejectedOut.of(r) for r in await adm.list_rejected()])


@router.get("/{imei}", response_model=TrackerOut)
async def device_get(imei: ImeiPath, adm: DeviceAdmin = Depends(device_admin)) -> TrackerOut:
    return TrackerOut.of(await object_or_404(adm.device(imei)))


@router.get("/{imei}/commands", response_model=CommandsOut)
async def commands_list(imei: ImeiPath, limit: Limit = None, adm: DeviceAdmin = Depends(device_admin)) -> CommandsOut:
    """Newest first, 20 when `limit` is unset. SMS login, SMS password and Bluetooth PIN values read as ***."""
    found = await adm.list_commands(imei, limit or 20)
    return CommandsOut(items=[CommandOut.of(c) for c in found])


@router.post("/{imei}/assign", response_model=TrackerOut, dependencies=EDIT)
async def assign(imei: ImeiPath, body: TrackerAssignIn, adm: DeviceAdmin = Depends(device_admin)) -> TrackerOut:
    """Moves a tracker from stock into a fleet's inventory, where its owner can link it to a vehicle; it reads
    `online` if connected now, else `assigned`. Only a tracker in stock and in no fleet moves (409
    `device_not_in_stock`), and only into an active fleet (403 `tenant_inactive`, 404 `tenant_not_found`)."""
    return TrackerOut.of(await adm.assign_to_fleet(imei, body.tenant_id))


@router.post("/{imei}/commissioned", status_code=204, dependencies=EDIT)
async def commissioned(imei: ImeiPath, adm: DeviceAdmin = Depends(device_admin)) -> Response:
    """Records that the tracker passed commissioning; a repeat moves the time to now."""
    await adm.mark_commissioned(imei)
    return Response(status_code=204)


@router.post("/{imei}/quarantine/clear", status_code=204, dependencies=[*EDIT, Depends(requires_step_up)])
async def quarantine_clear(
    imei: ImeiPath, body: QuarantineClearIn, adm: DeviceAdmin = Depends(device_admin)
) -> Response:
    """Behind a step-up: the tracker's positions count again from now. Positions stored while it was quarantined
    stay flagged. Accepting the reported SIM names it in `expected_iccid` (422 without it), and is refused with 409
    `attestation_changed` when the tracker has reported another SIM since the clerk read it."""
    await adm.clear_quarantine(imei, body.accept_iccid, body.expected_iccid)
    return Response(status_code=204)
