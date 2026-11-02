"""The trip state machine's thresholds, for staff with `engine_thresholds`: every version, newest first, and a change.
A change needs a step-up and is made over the version read, so a newer version answers 409 `thresholds_stale`; a value
out of its range, or a fraction for a whole-number threshold, answers 400 `thresholds_invalid`. Trips already built
keep the thresholds they were built with."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from rada.api.models_engine_thresholds import (
    HISTORY_MAX,
    ThresholdsHistoryOut,
    ThresholdsIn,
    ThresholdsOut,
    ThresholdsSetOut,
)
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up
from rada.api.security.models import Version
from rada.api.services import Services, services
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/staff/engine-thresholds",
    tags=["staff"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("engine_thresholds"))],
)


@router.get("", response_model=ThresholdsHistoryOut)
async def thresholds_list(
    before: Annotated[Version | None, Query(description="A version: the page holds the ones below it.")] = None,
    limit: Annotated[int, Query(ge=1, le=HISTORY_MAX)] = 50,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> ThresholdsHistoryOut:
    found = await svc.trips.thresholds_list(actor.user_id, before, limit + 1)
    page = found[:limit]
    next_before = page[-1].version if len(found) > limit else None
    return ThresholdsHistoryOut(items=[ThresholdsOut.of(t) for t in page], next_before=next_before)


@router.patch("", response_model=ThresholdsSetOut, dependencies=[Depends(requires_step_up)])
async def thresholds_set(
    body: ThresholdsIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> ThresholdsSetOut:
    """A new version over `expected_version`, with the named thresholds changed and the rest kept. On 409
    `thresholds_stale`, reload, show the caller the newer version and set again."""
    done = await svc.trips.thresholds_set(actor.user_id, body.expected_version, body.changes, body.note)
    return ThresholdsSetOut.of(done)
