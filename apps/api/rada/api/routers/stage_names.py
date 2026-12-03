"""A fleet's suggestions of the names passengers use for its places (`X-Rada-Tenant` picks the fleet).

An owner or manager with `zones_edit` and no vehicle scope suggests a name for a zone of the fleet's published set,
sees the names already known near it, follows what staff decided, and withdraws a suggestion still open. Nobody
outside the fleet sees a suggestion until staff approve it (`rada.api.routers.staff_stages`); from then on the name
is a stage that names every fleet's automatic zones at that place. A zone of another fleet, a draft zone and a
scoped member all answer 404 `zone_not_found`, as if the zone did not exist."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from rada.api.models_stages import (
    StageCandidateOut,
    StageCandidatesOut,
    StageSuggestIn,
    StageSuggestionOut,
    StageSuggestionsOut,
)
from rada.api.paging import Offset
from rada.api.security.deps import current_actor, rate_limited, requires, tenant_scope
from rada.api.services import Services, services
from rada.fleet.named_stages import SuggestionFilter, SuggestionStatus
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/fleet",
    tags=["fleet"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("zones_edit"))],
)
Limit = Annotated[int | None, Query(ge=1, le=200)]


@router.get("/stage-suggestions", response_model=StageSuggestionsOut)
async def stage_suggestions_list(
    status: SuggestionStatus | None = None,
    limit: Limit = None,
    offset: Offset = 0,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> StageSuggestionsOut:
    """The fleet's own suggestions, newest first, 50 when `limit` is unset, with what staff decided and why."""
    found = await svc.stages.stage_suggestions_list(
        actor.user_id, tenant, SuggestionFilter(status=status, limit=limit, offset=offset)
    )
    total = await svc.stages.stage_suggestions_count(actor.user_id, tenant, SuggestionFilter(status=status))
    return StageSuggestionsOut(items=[StageSuggestionOut.of(s) for s in found], total=total)


@router.post("/stage-suggestions", status_code=201, response_model=StageSuggestionOut)
async def stage_suggest(
    body: StageSuggestIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> StageSuggestionOut:
    """Opens a suggestion for the zone. The same name and note again returns the open one; another name for a place
    with an open suggestion is 409 `suggestion_open` (withdraw it first), and 50 open ones are 409
    `suggestions_full`."""
    made = await svc.stages.stage_suggest(actor.user_id, tenant, body.zone_id, body.name, body.note)
    return StageSuggestionOut.of(made)


@router.post("/stage-suggestions/{suggestion_id}/withdraw", response_model=StageSuggestionOut)
async def stage_suggestion_withdraw(
    suggestion_id: UUID,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> StageSuggestionOut:
    """An open suggestion is withdrawn; again is a no-op. A decided one is 409 `suggestion_state`."""
    return StageSuggestionOut.of(await svc.stages.stage_suggestion_withdraw(actor.user_id, tenant, suggestion_id))


@router.get("/zones/{zone_id}/stage-candidates", response_model=StageCandidatesOut)
async def stage_candidates(
    zone_id: UUID,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> StageCandidatesOut:
    """Approved stages, then catalogue stops (Digital Matatus 2019), within the staff-set distance of the zone,
    nearest first, at most 20; `covers` marks a stage whose radius holds the zone's centre."""
    found = await svc.stages.stage_candidates(actor.user_id, tenant, zone_id)
    return StageCandidatesOut(items=[StageCandidateOut.of(c) for c in found])
