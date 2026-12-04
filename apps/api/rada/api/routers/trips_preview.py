"""The rules preview, from inside the fleet (`X-Rada-Tenant` picks which): the trips as built beside the trips the
rules in force and the proposed rules would build from the same positions on the same zones, over the last seven whole
operating days. Read-only: nothing here
changes a trip, an engine or a threshold. The procedures decide membership and the vehicle scope, so a vehicle of
another fleet or outside the member's scope has no trips, as in `GET /trips`.

Included before the trips router, whose `/trips/{trip_id}` would otherwise take `rules-preview` as a trip id."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from rada.api.models_trips import RulesPreviewDayTripsOut, RulesPreviewSummaryOut
from rada.api.security.deps import current_actor, rate_limited, requires, tenant_scope
from rada.api.services import Services, services
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/trips/rules-preview",
    tags=["trips"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("fleet_view"))],
)
Day = Annotated[date, Query(description="An operating day, 03:00 to 03:00 Nairobi, so a 02:00 trip is the night's.")]


@router.get("", response_model=RulesPreviewSummaryOut)
async def rules_preview(
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> RulesPreviewSummaryOut:
    """The newest preview and, per vehicle and operating day, each side's trips, arrivals and km."""
    return RulesPreviewSummaryOut.of(await svc.trips.rules_preview(actor.user_id, tenant))


@router.get("/day", response_model=RulesPreviewDayTripsOut)
async def rules_preview_day(
    vehicle_id: UUID,
    day: Day,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> RulesPreviewDayTripsOut:
    """One vehicle day's trips on every side, each by start time."""
    return RulesPreviewDayTripsOut.of(await svc.trips.rules_preview_day(actor.user_id, tenant, vehicle_id, day))
