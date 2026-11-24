from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response

from rada.api.security.deps import client_ip, current_actor, rate_limited, runtime
from rada.api.security.models import (
    AcceptedOut,
    DeviceOut,
    DeviceRegisterIn,
    OtpSendIn,
    OtpSentOut,
    OtpVerifyIn,
    PendingLoginOut,
    PinLockoutIn,
    PushTokenIn,
    RefreshIn,
    StaffLoginIn,
    StaffSignedInOut,
    StaffTotpIn,
    StepUpIn,
    StepUpOut,
    TokenPairOut,
)
from rada.identity.actor import Actor
from rada.identity.sessions import ACCESS_SECONDS, TokenPair
from rada.identity.tokens import key_hash

router = APIRouter(tags=["auth"])


def _pair_out(pair: TokenPair) -> TokenPairOut:
    return TokenPairOut(
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=ACCESS_SECONDS,
        session_id=pair.session_id,
        kind=pair.kind,
        new_device=pair.new_device,
    )


def _ua(request: Request) -> str:
    return request.headers.get("user-agent", "")[:200]


@router.post(
    "/auth/otp/send",
    status_code=202,
    response_model=OtpSentOut,
    response_model_exclude_none=True,
    dependencies=[Depends(rate_limited("otp_send"))],
)
async def otp_send(body: OtpSendIn, request: Request, background: BackgroundTasks) -> OtpSentOut:
    rt = runtime(request)
    await rt.limiter.enforce("otp_send", {"phone": body.phone}, dimensions=frozenset({"phone"}))
    result = await rt.identity.otp_send(body.phone, client_ip(request, rt.settings))
    if result.send is not None:
        background.add_task(result.send)
    return OtpSentOut(code=result.code)


@router.post("/auth/otp/verify", response_model=TokenPairOut, dependencies=[Depends(rate_limited("otp_verify"))])
async def otp_verify(body: OtpVerifyIn, request: Request) -> TokenPairOut:
    """Checks the code and opens a session; a wrong or expired code answers `401 invalid_code`. A mobile sign-in also
    proves the phone with its device id and secret. An unknown phone, another person's phone or a wrong secret
    answers `401 invalid_device`. To the phone's own user holding its own secret, a phone still waiting for the
    office answers `401 phone_pending`, and a locked one (declined by the office, retired when another phone was
    approved, or a PIN lockout) `401 phone_locked`, so the app can keep the first and forget the second. A correct
    code is spent even when the phone is refused."""
    rt = runtime(request)
    await rt.limiter.enforce("otp_verify", {"phone": body.phone}, dimensions=frozenset({"phone"}))
    pair = await rt.identity.otp_verify(
        body.phone,
        body.code,
        body.client,
        ip=client_ip(request, rt.settings),
        user_agent=_ua(request),
        device_id=body.device_id,
        device_secret=body.device_secret,
        trusted=body.trusted,
    )
    return _pair_out(pair)


@router.post(
    "/auth/staff/login",
    response_model=PendingLoginOut | StaffSignedInOut,
    dependencies=[Depends(rate_limited("login"))],
)
async def staff_login(body: StaffLoginIn, request: Request) -> PendingLoginOut | StaffSignedInOut:
    rt = runtime(request)
    await rt.limiter.enforce("login", {"email": body.email}, dimensions=frozenset({"email"}))
    pending = await rt.identity.staff_login(
        body.email, body.password, ip=client_ip(request, rt.settings), user_agent=_ua(request)
    )
    if isinstance(pending, TokenPair):
        return StaffSignedInOut(**_pair_out(pending).model_dump())
    return PendingLoginOut(login_token=pending.login_token, expires_in=pending.expires_in)


@router.post("/auth/staff/totp", response_model=TokenPairOut, dependencies=[Depends(rate_limited("totp"))])
async def staff_totp(body: StaffTotpIn, request: Request) -> TokenPairOut:
    rt = runtime(request)
    await rt.limiter.enforce("totp", {"login_token": key_hash(body.login_token)}, dimensions=frozenset({"login_token"}))
    pair = await rt.identity.staff_totp(
        body.login_token, body.code, ip=client_ip(request, rt.settings), user_agent=_ua(request)
    )
    return _pair_out(pair)


@router.post(
    "/auth/step-up/send", status_code=202, response_model=AcceptedOut, dependencies=[Depends(rate_limited("step_up"))]
)
async def step_up_send(request: Request, actor: Actor = Depends(current_actor)) -> AcceptedOut:
    await runtime(request).identity.step_up_send(actor)
    return AcceptedOut()


@router.post("/auth/step-up", response_model=StepUpOut, dependencies=[Depends(rate_limited("step_up"))])
async def step_up(body: StepUpIn, request: Request, actor: Actor = Depends(current_actor)) -> StepUpOut:
    """Opens a short step-up window for the session. With `method: device` the phone proves itself with its secret:
    a session not on a phone or a wrong secret answers `401 invalid_device`, and a phone locked since the session
    began `401 phone_locked`."""
    grant = await runtime(request).identity.step_up(
        actor, body.method, code=body.code, device_secret=body.device_secret
    )
    return StepUpOut(until=grant.until)


@router.post("/auth/refresh", response_model=TokenPairOut, dependencies=[Depends(rate_limited("refresh"))])
async def refresh(body: RefreshIn, request: Request) -> TokenPairOut:
    rt = runtime(request)
    await rt.limiter.enforce("refresh", {"session": key_hash(body.refresh_token)}, dimensions=frozenset({"session"}))
    pair = await rt.identity.refresh(
        body.refresh_token,
        ip=client_ip(request, rt.settings),
        user_agent=_ua(request),
        device_secret=request.headers.get("x-device-secret"),
    )
    return _pair_out(pair)


@router.post("/auth/pin/lockout", status_code=204, dependencies=[Depends(rate_limited("lockout"))])
async def pin_lockout(body: PinLockoutIn, request: Request) -> Response:
    rt = runtime(request)
    await rt.limiter.enforce("lockout", {"device": str(body.device_id)}, dimensions=frozenset({"device"}))
    await rt.identity.pin_lockout(body.device_id, body.device_secret)
    return Response(status_code=204)


@router.post("/devices/register", response_model=DeviceOut, dependencies=[Depends(rate_limited("api"))])
async def register_device(body: DeviceRegisterIn, request: Request, actor: Actor = Depends(current_actor)) -> DeviceOut:
    reg = await runtime(request).identity.register_device(actor, body.name, body.platform)
    return DeviceOut(device_id=reg.device_id, device_secret=reg.device_secret, status=reg.status)


@router.put("/me/push-token", status_code=204, dependencies=[Depends(rate_limited("api"))])
async def push_token_set(body: PushTokenIn, request: Request, actor: Actor = Depends(current_actor)) -> Response:
    """The app sends its Expo token on every start; only from the caller's own mobile session on an active device,
    which the session names, so no device id is taken from the body. 403 `not_mobile_session` otherwise."""
    await runtime(request).identity.push_token_set(actor, body.token)
    return Response(status_code=204)


@router.delete("/me/push-token", status_code=204, dependencies=[Depends(rate_limited("api"))])
async def push_token_clear(request: Request, actor: Actor = Depends(current_actor)) -> Response:
    """Sign-out stops this phone's pushes, even on a locked device; clearing twice is a no-op."""
    await runtime(request).identity.push_token_clear(actor)
    return Response(status_code=204)
