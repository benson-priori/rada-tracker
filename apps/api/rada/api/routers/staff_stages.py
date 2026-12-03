"""The office's named stages, for staff with `stage_catalogue` (super and ops, the roles that keep the catalogue).

Staff work the queue of every fleet's open suggestions: approve one as a new stage or onto a stage already there,
correcting the name if need be, or reject it with a reason the fleet sees. They enter names collected from customers,
drivers and conductors directly, edit, retire and restore stages, and read each stage's history. Every write carries
the version it was read at, so two staff editing one stage never overwrite each other (409 `version_conflict`), and
the database writes a version row and an audit row with each change. The settings (how far the forms look for names,
a new stage's default radius) are `platform_settings` and take a step-up to change."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from rada.api.models_stages import (
    StageApproveIn,
    StageCandidateOut,
    StageCandidatesOut,
    StageCreateIn,
    StageHistoryOut,
    StageOut,
    StageRejectIn,
    StageSettingsIn,
    StageSettingsOut,
    StagesOut,
    StageStatusIn,
    StageSuggestionOut,
    StageSuggestionsOut,
    StageUpdateIn,
    StageVersionOut,
)
from rada.api.paging import Offset, search
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up
from rada.api.services import Services, services
from rada.core.errors import Invalid
from rada.fleet.named_stages import StageFilter, StageStatus, SuggestionFilter, SuggestionStatus
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/staff",
    tags=["staff"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("stage_catalogue"))],
)
SuggestionLimit = Annotated[int | None, Query(ge=1, le=200)]
StageLimit = Annotated[int | None, Query(ge=1, le=500)]
StageSearch = search(60, "Any part of the name or of another name, any case.")
Lat = Annotated[float | None, Query(ge=-90, le=90, allow_inf_nan=False)]
Lon = Annotated[float | None, Query(ge=-180, le=180, allow_inf_nan=False)]
Within = Annotated[int | None, Query(ge=50, le=5000)]


@router.get("/stage-suggestions", response_model=StageSuggestionsOut)
async def staff_stage_suggestions_list(
    status: SuggestionStatus | None = None,
    limit: SuggestionLimit = None,
    offset: Offset = 0,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageSuggestionsOut:
    """Every fleet's suggestions of one status, `open` when unset: open ones oldest first, so the queue is worked in
    order; decided ones newest first."""
    found = await svc.stages.staff_stage_suggestions_list(
        actor.user_id, SuggestionFilter(status=status, limit=limit, offset=offset)
    )
    total = await svc.stages.staff_stage_suggestions_count(actor.user_id, SuggestionFilter(status=status))
    return StageSuggestionsOut(items=[StageSuggestionOut.of(s) for s in found], total=total)


@router.post("/stage-suggestions/{suggestion_id}/approve", response_model=StageSuggestionOut)
async def stage_suggestion_approve(
    suggestion_id: UUID,
    body: StageApproveIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageSuggestionOut:
    """The stage and the suggestion change together. 409 `suggestion_state` when already decided or withdrawn,
    `stage_exists` when an active stage of that name is already there (approve onto it instead), `stage_retired`, or
    `version_conflict`."""
    if (body.stage_id is None) != (body.version is None):
        raise Invalid("stage_id and version go together", "version_required")
    approved = await svc.stages.stage_suggestion_approve(
        actor.user_id, suggestion_id, body.stage_id, body.version, body.name, body.aliases, body.radius_m, body.note
    )
    return StageSuggestionOut.of(approved)


@router.post("/stage-suggestions/{suggestion_id}/reject", response_model=StageSuggestionOut)
async def stage_suggestion_reject(
    suggestion_id: UUID,
    body: StageRejectIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageSuggestionOut:
    """The reason is shown to the fleet. The same reason again is a no-op."""
    return StageSuggestionOut.of(await svc.stages.stage_suggestion_reject(actor.user_id, suggestion_id, body.reason))


@router.get("/stages", response_model=StagesOut)
async def named_stages_list(
    status: StageStatus | None = None,
    q: StageSearch = None,
    near_lat: Lat = None,
    near_lon: Lon = None,
    within_m: Within = None,
    limit: StageLimit = None,
    offset: Offset = 0,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StagesOut:
    """One page of the stages, 100 when `limit` is unset: nearest first when `near_lat` and `near_lon` are given
    (within `within_m`, default the staff-set distance), else by name."""
    if (near_lat is None) != (near_lon is None) or (within_m is not None and near_lat is None):
        raise Invalid("near_lat and near_lon go together, and within_m needs them", "filter_invalid")
    near = None if near_lat is None or near_lon is None else (near_lat, near_lon)
    chosen = StageFilter(status=status, q=q, near=near, within_m=within_m)
    found = await svc.stages.named_stages_list(
        actor.user_id, StageFilter(status=status, q=q, near=near, within_m=within_m, limit=limit, offset=offset)
    )
    return StagesOut(
        items=[StageOut.of(s) for s in found], total=await svc.stages.named_stages_count(actor.user_id, chosen)
    )


@router.post("/stages", status_code=201, response_model=StageOut)
async def named_stage_create(
    body: StageCreateIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageOut:
    """A stage with a name collected from customers, or a catalogue stop's name confirmed. 409 `stage_exists` when
    an active stage of that name already covers the place."""
    made = await svc.stages.named_stage_create(
        actor.user_id,
        body.name,
        body.aliases,
        body.lat,
        body.lon,
        body.radius_m,
        body.source,
        body.catalogue,
        body.stop_id,
        body.reason,
    )
    return StageOut.of(made)


@router.get("/stages/{stage_id}", response_model=StageOut)
async def named_stage_get(
    stage_id: UUID,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageOut:
    return StageOut.of(await svc.stages.named_stage_get(actor.user_id, stage_id))


@router.put("/stages/{stage_id}", response_model=StageOut)
async def named_stage_update(
    stage_id: UUID,
    body: StageUpdateIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageOut:
    """A full replace at the next version. 409 `version_conflict` when it changed since `version` was read,
    `stage_retired` (restore it first) or `stage_exists`."""
    saved = await svc.stages.named_stage_update(
        actor.user_id, stage_id, body.version, body.name, body.aliases, body.lat, body.lon, body.radius_m, body.reason
    )
    return StageOut.of(saved)


@router.post("/stages/{stage_id}/status", response_model=StageOut)
async def named_stage_set_status(
    stage_id: UUID,
    body: StageStatusIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageOut:
    """Retire or restore; the status it already has is a no-op. Nothing is ever deleted."""
    saved = await svc.stages.named_stage_set_status(actor.user_id, stage_id, body.version, body.status, body.reason)
    return StageOut.of(saved)


@router.get("/stages/{stage_id}/history", response_model=StageHistoryOut)
async def named_stage_history(
    stage_id: UUID,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageHistoryOut:
    """Every version, newest first: who changed what, when and why, and whose suggestion an approval was."""
    found = await svc.stages.named_stage_history(actor.user_id, stage_id, limit)
    return StageHistoryOut(items=[StageVersionOut.of(v) for v in found])


@router.get("/stage-candidates", response_model=StageCandidatesOut)
async def staff_stage_candidates(
    lat: Annotated[float, Query(ge=-90, le=90, allow_inf_nan=False)],
    lon: Annotated[float, Query(ge=-180, le=180, allow_inf_nan=False)],
    within_m: Within = None,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageCandidatesOut:
    """The names known near any point: approved stages, then catalogue stops, nearest first, at most 20."""
    found = await svc.stages.staff_stage_candidates(actor.user_id, lat, lon, within_m)
    return StageCandidatesOut(items=[StageCandidateOut.of(c) for c in found])


@router.get("/stage-settings", response_model=StageSettingsOut)
async def stage_name_settings_get(
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageSettingsOut:
    return StageSettingsOut.of(await svc.stages.stage_name_settings_get(actor.user_id))


@router.put(
    "/stage-settings",
    response_model=StageSettingsOut,
    dependencies=[Depends(requires("platform_settings")), Depends(requires_step_up)],
)
async def stage_name_settings_set(
    body: StageSettingsIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StageSettingsOut:
    await svc.stages.stage_name_settings_set(actor.user_id, body.candidates_within_m, body.radius_default_m)
    return StageSettingsOut.of(await svc.stages.stage_name_settings_get(actor.user_id))
