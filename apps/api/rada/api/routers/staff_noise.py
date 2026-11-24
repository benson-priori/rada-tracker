"""Noise-run visibility from the office, for staff with `platform_settings`: the platform default per kind, a value
per fleet, and what each fleet shows in force.

A write needs the permission and no step-up: it only decides what a fleet sees listed, never what counts as a trip,
and every write is audited. The owner's own choice is shown here but never written here: the office sets the platform
and the per-fleet layers, and an owner who has chosen keeps their choice. A fleet id names a fleet the procedures must
know, so an unknown one answers 404 `tenant_not_found`."""

from uuid import UUID

from fastapi import APIRouter, Depends

from rada.api.models_noise import LayersOut, PlatformVisibilityIn, VisibilityIn
from rada.api.security.deps import current_actor, rate_limited, requires
from rada.api.services import Services, services
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/staff/noise-visibility",
    tags=["staff"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("platform_settings"))],
)


@router.get("", response_model=LayersOut)
async def platform_get(
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> LayersOut:
    """The platform default per kind. `fleet` and `owner` are null here: no fleet is named."""
    return LayersOut.of(await svc.noise.layers(actor.user_id))


@router.patch("", response_model=LayersOut)
async def platform_set(
    body: PlatformVisibilityIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> LayersOut:
    """Sets the platform default for one kind. It always has a value, so there is nothing to clear."""
    await svc.noise.set_platform(actor.user_id, body.kind, body.shown)
    return LayersOut.of(await svc.noise.layers(actor.user_id))


@router.get("/fleets/{tenant_id}", response_model=LayersOut)
async def fleet_get(
    tenant_id: UUID,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> LayersOut:
    """One fleet across the three layers: the platform default, the value the office set for this fleet, the owner's
    own choice, and which of them is in force."""
    return LayersOut.of(await svc.noise.layers(actor.user_id, tenant_id))


@router.patch("/fleets/{tenant_id}", response_model=LayersOut)
async def fleet_set(
    tenant_id: UUID,
    body: VisibilityIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> LayersOut:
    """Sets this fleet's value for one kind; `shown` null clears it and the fleet follows the platform default again.
    An owner who has chosen for themselves keeps their choice, which the answer shows."""
    await svc.noise.set_for_fleet(actor.user_id, tenant_id, body.kind, body.shown)
    return LayersOut.of(await svc.noise.layers(actor.user_id, tenant_id))
