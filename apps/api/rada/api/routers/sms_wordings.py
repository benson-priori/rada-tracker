"""The words of every SMS Rada sends, for staff with `platform_settings`: the list, a wording's history, a new text and
a return to the approved seed. Both writes need a step-up. A `guarded` wording (sign-in, invite, phone change, where
to pay) is refused with 403 `guarded_writes_off` while `sms_wording_guarded_writes` is off, because nothing yet tells
staff of such a change; it is also refused during the caller's cooling period here, and by the database to an account
in its first 72 hours. A refused text answers 400 `invalid` with the rule it breaks as the type of `body.text`, never
the text."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.exceptions import RequestValidationError

from rada.adapters.sms.wording import CATALOGUE, WordingRefused
from rada.api.models_sms_wordings import (
    HISTORY_MAX,
    RevertIn,
    Version,
    WordingHistoryOut,
    WordingIn,
    WordingOut,
    WordingsOut,
    WordingVersionOut,
)
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, runtime
from rada.api.services import Services, services
from rada.core.errors import Forbidden, NotFound
from rada.identity.actor import Actor

router = APIRouter(
    prefix="/staff/sms-wordings",
    tags=["staff"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("platform_settings"))],
)
Key = Annotated[str, Path(min_length=3, max_length=64, pattern=r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")]
WRITE = [Depends(requires_step_up)]


def editable(key: str, actor: Actor, request: Request) -> None:
    wording = CATALOGUE.get(key)
    if wording is None:
        raise NotFound("no SMS wording has this key", "wording_not_found")
    if not wording.guarded:
        return
    rt = runtime(request)
    if not rt.settings.sms_wording_guarded_writes:
        raise Forbidden(code="guarded_writes_off")
    if actor.in_cooling(rt.clock.now()):
        raise Forbidden(code="cooling_period")


def refused_text(e: WordingRefused) -> RequestValidationError:
    return RequestValidationError([{"loc": ("body", "text"), "type": e.code, "msg": "the wording is refused"}])


@router.get("", response_model=WordingsOut)
async def wordings_list(actor: Actor = Depends(current_actor), svc: Services = Depends(services)) -> WordingsOut:
    return WordingsOut(items=[WordingOut.of(w) for w in await svc.sms_wordings.all(actor.user_id)])


@router.get("/{key}/history", response_model=WordingHistoryOut)
async def wording_history(
    key: Key,
    before: Annotated[Version | None, Query(description="A version: the page holds the ones below it.")] = None,
    limit: Annotated[int, Query(ge=1, le=HISTORY_MAX)] = 50,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> WordingHistoryOut:
    """Newest first, down to the seed (version 1, with no author)."""
    found = await svc.sms_wordings.history(actor.user_id, key, before, limit + 1)
    page = found[:limit]
    next_before = page[-1].version if len(found) > limit else None
    return WordingHistoryOut(items=[WordingVersionOut.of(v) for v in page], next_before=next_before)


@router.put("/{key}", response_model=WordingOut, dependencies=WRITE)
async def wording_set(
    key: Key,
    body: WordingIn,
    request: Request,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> WordingOut:
    """Over the version read (409 `stale_version`). The text in force sent again changes nothing. A guarded key
    answers 403 `guarded_writes_off` until guarded writes are switched on."""
    editable(key, actor, request)
    try:
        saved = await svc.sms_wordings.set(actor.user_id, key, body.text, body.version)
    except WordingRefused as e:
        raise refused_text(e) from None
    return WordingOut.of(saved)


@router.post("/{key}/revert", response_model=WordingOut, dependencies=WRITE)
async def wording_revert(
    key: Key,
    body: RevertIn,
    request: Request,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> WordingOut:
    """The approved seed, as a new version over the one read; nothing changes when the seed is already in force. A
    guarded key answers 403 `guarded_writes_off` until guarded writes are switched on."""
    editable(key, actor, request)
    return WordingOut.of(await svc.sms_wordings.revert(actor.user_id, key, body.version))
