from fastapi import APIRouter, BackgroundTasks, Depends, Request

from rada.api.security.deps import (
    current_actor,
    rate_limited,
    requires,
    requires_no_cooling,
    requires_step_up,
    runtime,
)
from rada.api.security.models import PhoneChangeIn, PhoneChangeOut, PhoneVerifyIn, ProfileOut
from rada.identity.actor import Actor
from rada.identity.store import Profile

router = APIRouter(tags=["account"])


def _profile_out(p: Profile) -> ProfileOut:
    return ProfileOut(
        user_id=p.user_id,
        kind=p.kind,
        kinds=list(p.kinds),
        name=p.name,
        phone=p.phone,
        email=p.email,
        has_password=p.has_password,
        has_totp=p.has_totp,
        cooling_until=p.cooling_until,
        created_at=p.created_at,
    )


@router.get("/me/profile", response_model=ProfileOut, dependencies=[Depends(rate_limited("api"))])
async def profile(request: Request, actor: Actor = Depends(current_actor)) -> ProfileOut:
    return _profile_out(await runtime(request).identity.profile(actor))


@router.post(
    "/me/phone",
    status_code=202,
    response_model=PhoneChangeOut,
    dependencies=[
        Depends(rate_limited("phone_change")),
        Depends(requires("phone_change")),
        Depends(requires_step_up),
        Depends(requires_no_cooling),
    ],
)
async def phone_change(
    body: PhoneChangeIn, request: Request, background: BackgroundTasks, actor: Actor = Depends(current_actor)
) -> PhoneChangeOut:
    started = await runtime(request).identity.phone_change_begin(actor, body.phone)
    if started.send is not None:
        background.add_task(started.send)
    return PhoneChangeOut()


@router.post(
    "/me/phone/verify",
    response_model=ProfileOut,
    dependencies=[Depends(rate_limited("phone_verify")), Depends(requires("phone_change"))],
)
async def phone_verify(body: PhoneVerifyIn, request: Request, actor: Actor = Depends(current_actor)) -> ProfileOut:
    return _profile_out(await runtime(request).identity.phone_change_complete(actor, body.code))
