from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response

from rada.api.security.deps import SecurityRuntime, client_ip, current_actor, rate_limited, runtime
from rada.api.security.models import (
    DeviceOut,
    DeviceRegisterIn,
    OtpSendIn,
    OtpSentOut,
    OtpVerifyIn,
    PasswordLinkIn,
    PasswordLinkOut,
    PasswordLinkRedeemIn,
    PendingLoginOut,
    PinLockoutIn,
    PinResetIn,
    PinResetOut,
    PinSetIn,
    PinStatusOut,
    PinVerifyIn,
    PushTokenIn,
    RefreshIn,
    StaffLoginIn,
    StaffLoginResendIn,
    StaffSignedInOut,
    StaffTotpIn,
    StepUpIn,
    StepUpOut,
    TokenPairOut,
)
from rada.identity.actor import Actor
from rada.identity.errors import PhoneRefused
from rada.identity.sessions import ACCESS_SECONDS, TokenPair
from rada.identity.tokens import key_hash

router = APIRouter(tags=["auth"])

RESEND_GAP = "otp_send_gap"
"""The `otp_send` rule that holds a second code to an email for 60 s; a correct code ends that wait early."""


@asynccontextmanager
async def _spending_code(rt: SecurityRuntime, email: str) -> AsyncIterator[None]:
    """Ends the resend gap once the code is right and spent: on success, and when the phone is refused after it, so
    the person is not left with no live code and a wait. A wrong code, or a refusal before the code is checked,
    leaves the gap."""
    try:
        yield
    except PhoneRefused:
        await rt.limiter.forget("otp_send", RESEND_GAP, {"email": email})
        raise
    await rt.limiter.forget("otp_send", RESEND_GAP, {"email": email})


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
    await rt.limiter.enforce("otp_send", {"email": body.email}, dimensions=frozenset({"email"}))
    result = await rt.identity.otp_send(body.email, client_ip(request, rt.settings), body.app)
    if result.send is not None:
        background.add_task(result.send)
    return OtpSentOut(code=result.code)


@router.post("/auth/otp/verify", response_model=TokenPairOut, dependencies=[Depends(rate_limited("otp_verify"))])
async def otp_verify(body: OtpVerifyIn, request: Request) -> TokenPairOut:
    """Checks the email code and opens a session; a wrong or expired code answers `401 invalid_code`. A mobile sign-in
    also proves the phone with its device id and secret. An unknown phone, another person's phone or a wrong secret
    answers `401 invalid_device`. To the phone's own user holding its own secret, a phone still waiting for the
    office answers `401 phone_pending`, and a locked one (declined by the office, retired when another phone was
    approved, or a PIN lockout) `401 phone_locked`, so the app can keep the first and forget the second. With `app`
    named, an account without that app's kind (owner_user for owner, technician for fundi) answers
    `403 app_access_missing`; it was normally emailed a no-access notice instead of a code. Without `app`, an account
    that holds only the staff kind answers `403 staff_account`, since staff sign in on the office site. A correct
    code is spent even when the phone or the account is refused."""
    rt = runtime(request)
    await rt.limiter.enforce("otp_verify", {"email": body.email}, dimensions=frozenset({"email"}))
    async with _spending_code(rt, body.email):
        pair = await rt.identity.otp_verify(
            body.email,
            body.code,
            body.client,
            ip=client_ip(request, rt.settings),
            user_agent=_ua(request),
            device_id=body.device_id,
            device_secret=body.device_secret,
            trusted=body.trusted,
            app=body.app,
        )
    return _pair_out(pair)


@router.post(
    "/auth/staff/login",
    response_model=PendingLoginOut | StaffSignedInOut,
    response_model_exclude_none=True,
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
    return PendingLoginOut(login_token=pending.login_token, expires_in=pending.expires_in, code=pending.code)


@router.post(
    "/auth/staff/login/resend",
    status_code=202,
    response_model=OtpSentOut,
    response_model_exclude_none=True,
    dependencies=[Depends(rate_limited("staff_login_resend"))],
)
async def staff_login_resend(body: StaffLoginResendIn, request: Request) -> OtpSentOut:
    rt = runtime(request)
    await rt.limiter.enforce(
        "staff_login_resend", {"login_token": key_hash(body.login_token)}, dimensions=frozenset({"login_token"})
    )
    return OtpSentOut(code=await rt.identity.staff_login_resend(body.login_token))


@router.post("/auth/staff/totp", response_model=TokenPairOut, dependencies=[Depends(rate_limited("totp"))])
async def staff_totp(body: StaffTotpIn, request: Request) -> TokenPairOut:
    rt = runtime(request)
    await rt.limiter.enforce("totp", {"login_token": key_hash(body.login_token)}, dimensions=frozenset({"login_token"}))
    pair = await rt.identity.staff_totp(
        body.login_token, body.code, ip=client_ip(request, rt.settings), user_agent=_ua(request)
    )
    return _pair_out(pair)


@router.post(
    "/auth/staff/password-link/check",
    response_model=PasswordLinkOut,
    dependencies=[Depends(rate_limited("password_link"))],
)
async def staff_password_link_check(body: PasswordLinkIn, request: Request) -> PasswordLinkOut:
    """Whom an open first-password link is for, so the page can name the account. A link that is unknown, used,
    voided or expired, or whose user has a password or is no longer active staff, answers `404 link_invalid` alike."""
    rt = runtime(request)
    await rt.limiter.enforce("password_link", {"link": key_hash(body.token)}, dimensions=frozenset({"link"}))
    holder = await rt.identity.staff_password_link_check(body.token)
    return PasswordLinkOut(email=holder.email, name=holder.name, expires_at=holder.expires_at)


@router.post(
    "/auth/staff/password-link/redeem",
    status_code=204,
    dependencies=[Depends(rate_limited("password_link"))],
)
async def staff_password_link_redeem(body: PasswordLinkRedeemIn, request: Request) -> Response:
    """Sets a staff user's first password and spends the link; signing in comes next, with the emailed code. A
    password the policy refuses answers `400` with its reason (`password_too_short`, `password_contains_email`,
    `password_breached`, `password_not_checkable`) and leaves the link open; `503 breach_check_unavailable` sets
    nothing. Dead links answer `404 link_invalid` as at the check."""
    rt = runtime(request)
    await rt.limiter.enforce("password_link", {"link": key_hash(body.token)}, dimensions=frozenset({"link"}))
    await rt.identity.staff_password_link_redeem(body.token, body.password)
    return Response(status_code=204)


@router.post(
    "/auth/step-up/send",
    status_code=202,
    response_model=OtpSentOut,
    response_model_exclude_none=True,
    dependencies=[Depends(rate_limited("step_up"))],
)
async def step_up_send(request: Request, actor: Actor = Depends(current_actor)) -> OtpSentOut:
    """Texts the session's phone a step-up code. `code` comes back only for a phone in `RADA_OTP_ON_SCREEN_PHONES`,
    so the app can show it."""
    return OtpSentOut(code=await runtime(request).identity.step_up_send(actor))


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


@router.post("/auth/pin/verify", response_model=TokenPairOut, dependencies=[Depends(rate_limited("pin_verify"))])
async def pin_verify(body: PinVerifyIn, request: Request) -> TokenPairOut:
    """Signs in on an enrolled phone with its secret and the user's PIN, opening a mobile session. A wrong PIN answers
    `401 invalid_pin`; the try that reaches the configured limit (3) and every try while the lock lasts answer
    `429 pin_locked` with Retry-After. A user with no PIN yet `409 pin_not_set`. An unknown phone or a wrong secret
    `401 invalid_device`; to the phone's own holder a waiting or locked phone `401 phone_pending` or `phone_locked`."""
    rt = runtime(request)
    await rt.limiter.enforce("pin_verify", {"device": str(body.device_id)}, dimensions=frozenset({"device"}))
    pair = await rt.identity.pin_verify(
        body.device_id, body.device_secret, body.pin, ip=client_ip(request, rt.settings), user_agent=_ua(request)
    )
    return _pair_out(pair)


@router.post("/auth/pin/reset", response_model=PinResetOut, dependencies=[Depends(rate_limited("pin_reset"))])
async def pin_reset(body: PinResetIn, request: Request) -> PinResetOut:
    """Sets a new PIN with the email code from `/auth/otp/send` on the user's own enrolled phone, ends the PIN lock
    and signs out everything else: every other session of the user and the push tokens of their other phones. An easy
    PIN answers `400 pin_too_easy` before the code is spent; a wrong or expired code `401 invalid_code`; phone
    refusals as at sign-in. `others_signed_out` counts the sessions ended that were not on this phone."""
    rt = runtime(request)
    await rt.limiter.enforce("pin_reset", {"email": body.email}, dimensions=frozenset({"email"}))
    async with _spending_code(rt, body.email):
        reset = await rt.identity.pin_reset(
            body.email,
            body.code,
            body.device_id,
            body.device_secret,
            body.pin,
            ip=client_ip(request, rt.settings),
            user_agent=_ua(request),
        )
    return PinResetOut(**_pair_out(reset.pair).model_dump(), others_signed_out=reset.others_signed_out)


@router.get("/me/pin", response_model=PinStatusOut, dependencies=[Depends(rate_limited("api"))])
async def pin_status(request: Request, actor: Actor = Depends(current_actor)) -> PinStatusOut:
    """Whether the caller has a PIN, so the app knows to ask for one after the first SMS sign-in on a phone, and the
    masked address a code to set or change it goes to, so the app can name it without ever holding the whole
    address for that screen."""
    status = await runtime(request).identity.pin_status(actor)
    return PinStatusOut(set=status.is_set, code_email=status.code_email)


@router.put("/me/pin", status_code=204, dependencies=[Depends(rate_limited("api"))])
async def pin_set_first(body: PinSetIn, request: Request, actor: Actor = Depends(current_actor)) -> Response:
    """The caller's first PIN, from their own mobile session (`403 not_mobile_session` otherwise). An easy PIN
    answers `400 pin_too_easy`; a user who has one `409 pin_already_set` and changes it through `/auth/pin/reset`."""
    await runtime(request).identity.pin_set_first(actor, body.pin)
    return Response(status_code=204)


@router.post("/devices/register", response_model=DeviceOut, dependencies=[Depends(rate_limited("api"))])
async def register_device(body: DeviceRegisterIn, request: Request, actor: Actor = Depends(current_actor)) -> DeviceOut:
    reg = await runtime(request).identity.register_device(actor, body.name, body.platform)
    return DeviceOut(device_id=reg.device_id, device_secret=reg.device_secret, status=reg.status)


@router.put("/me/push-token", status_code=204, dependencies=[Depends(rate_limited("push_token"))])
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
