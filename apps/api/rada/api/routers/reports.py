"""A fleet's reports, from inside the fleet (`X-Rada-Tenant` picks which): its figures per operating day, each
vehicle's under them, and the trips CSV. Membership, vehicle scope, the package and who may see money are decided by
the procedures; the routes only shape what comes back."""

from collections.abc import AsyncIterator
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from rada.api.models import FleetDayOut, FleetDaysOut, VehicleDaysOut
from rada.api.models_reports import DaySummaryOut, FirstDaysOut
from rada.api.security.deps import current_actor, rate_limited, requires, tenant_scope
from rada.api.services import Services, services
from rada.core.errors import NotFound
from rada.core.opday import operating_day
from rada.identity.actor import Actor

router = APIRouter(prefix="/reports", tags=["reports"], dependencies=[Depends(rate_limited("api"))])
DAYS_MAX = 3660
"""`reports.day_range` refuses a longer range too; the bound here puts it in the schema the frontend reads."""
Days = Annotated[int, Query(ge=1, le=DAYS_MAX)]
To = Annotated[date | None, Query(description="The last operating day; today when left out.")]


@router.get("/first-days", response_model=FirstDaysOut, dependencies=[Depends(requires("fleet_view"))])
async def first_days(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> FirstDaysOut:
    """The earliest day each dated page can go back to, for the vehicles the caller may see."""
    return FirstDaysOut.of(await svc.reports.first_days(actor.user_id, tenant))


@router.get("/fleet-days", response_model=FleetDaysOut, dependencies=[Depends(requires("fleet_view"))])
async def fleet_days(
    to: To = None,
    days: Days = 1,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> FleetDaysOut:
    """One row per operating day of the range ending on `to`, zeros on a day with nothing."""
    found = await svc.reports.fleet_days(actor.user_id, tenant, to, days)
    return FleetDaysOut(items=[FleetDayOut.of(d) for d in found])


@router.get("/day-summary", response_model=DaySummaryOut, dependencies=[Depends(requires("fleet_view"))])
async def day_summary(
    day: Annotated[date | None, Query(description="An operating day; today when left out.")] = None,
    vehicle_id: UUID | None = None,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> DaySummaryOut:
    """The home screen's day: trips done (paid runs, counted before their money arrives), trip distance, average trip
    and M-Pesa, for the fleet and per vehicle. With `vehicle_id`, that vehicle alone; one outside the caller's scope
    is 404, like one that does not exist."""
    day = day or operating_day(svc.clock.now())
    found = await svc.reports.day_summary(actor.user_id, tenant, day, vehicle_id)
    if found is None:
        raise NotFound("no vehicle in your fleet has this id", "vehicle_not_found")
    return DaySummaryOut.of(day, found)


@router.get("/vehicle-days", response_model=VehicleDaysOut, dependencies=[Depends(requires("fleet_view"))])
async def vehicle_days(
    to: To = None,
    days: Days = 1,
    after_plate: Annotated[str | None, Query(min_length=1, max_length=16)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> VehicleDaysOut:
    """`limit` counts vehicles, not rows; a long range returns fewer per page, so follow `after_plate` to the end."""
    return VehicleDaysOut.of(await svc.reports.vehicle_days(actor.user_id, tenant, to, days, after_plate, limit))


@router.get(
    "/trips.csv",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}}},
    dependencies=[Depends(rate_limited("export")), Depends(requires("fleet_view")), Depends(requires("export"))],
)
async def trips_csv(
    to: date,
    days: Days = 1,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> StreamingResponse:
    """`to` is required, so a range read over several pages cannot move at midnight. The first page is read before
    the 200 goes out, so a refusal is an error answer, not a broken file."""
    chunks = svc.export.chunks(actor.user_id, tenant, to, days)
    first = await anext(chunks)
    return StreamingResponse(
        _then(first, chunks),
        media_type="text/csv; charset=utf-8",
        headers={"content-disposition": f'attachment; filename="trips-{to.isoformat()}-{days}d.csv"'},
    )


async def _then(first: str, rest: AsyncIterator[str]) -> AsyncIterator[str]:
    yield first
    async for chunk in rest:
        yield chunk
