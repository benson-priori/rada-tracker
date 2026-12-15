import re
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from rada.identity.actor import normalise_plate
from rada.identity.phones import normalise_phone
from rada.identity.pins import PIN_PATTERN

_PLATE = re.compile(r"(K[A-Z]{2}) ?(\d{3}[A-Z])")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{2,24}$")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=2000, validate_default=True)


class ResponseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _phone(value: str) -> str:
    try:
        return normalise_phone(value)
    except ValueError as e:
        raise ValueError("phone_invalid") from e


def _plate(value: str) -> str:
    m = _PLATE.fullmatch(normalise_plate(value))
    if not m:
        raise ValueError("plate_invalid")
    return f"{m[1]} {m[2]}"


def _email(value: str) -> str:
    v = value.strip().lower()
    if not _EMAIL.match(v):
        raise ValueError("email_invalid")
    return v


PhoneE164 = Annotated[str, Field(min_length=9, max_length=20), AfterValidator(_phone)]
Plate = Annotated[str, Field(min_length=6, max_length=12), AfterValidator(_plate)]
Email = Annotated[str, Field(max_length=254), AfterValidator(_email)]
OtpCode = Annotated[str, Field(pattern=r"^\d{6}$")]
TotpCode = Annotated[str, Field(pattern=r"^\d{6}$")]
Password = Annotated[str, Field(min_length=12, max_length=128)]
Cents = Annotated[int, Field(ge=0, le=10**13)]
Version = Annotated[int, Field(ge=1, le=2**31 - 1)]
ShortText = Annotated[str, Field(min_length=1, max_length=200)]
Name = Annotated[str, Field(min_length=1, max_length=80)]
RefreshToken = Annotated[str, Field(pattern=r"^rada_rt_[A-Za-z0-9_-]{43}$")]
LoginToken = Annotated[str, Field(pattern=r"^rada_lt_[A-Za-z0-9_-]{43}$")]
PasswordLinkToken = Annotated[str, Field(pattern=r"^rada_pl_[A-Za-z0-9_-]{43}$")]
DeviceSecret = Annotated[str, Field(pattern=r"^rada_ds_[A-Za-z0-9_-]{43}$")]
Pin = Annotated[str, Field(pattern=PIN_PATTERN)]


AppName = Literal["owner", "fundi"]
"""The app signing in. Omitted by clients built before it existed, which keep the old owner-or-technician rule."""


class OtpSendIn(StrictModel):
    email: Email
    app: AppName | None = None


class OtpVerifyIn(StrictModel):
    email: Email
    code: OtpCode
    client: Literal["web", "mobile"] = "web"
    app: AppName | None = None
    trusted: bool = False
    device_id: UUID | None = None
    device_secret: DeviceSecret | None = None


class StaffLoginIn(StrictModel):
    email: Email
    password: Annotated[str, Field(min_length=1, max_length=128)]


class StaffTotpIn(StrictModel):
    login_token: LoginToken
    code: TotpCode


class StaffLoginResendIn(StrictModel):
    login_token: LoginToken


class PasswordLinkIn(StrictModel):
    token: PasswordLinkToken


class PasswordLinkRedeemIn(StrictModel):
    token: PasswordLinkToken
    password: Password


class StepUpIn(StrictModel):
    method: Literal["email_code", "device"]
    code: Annotated[str, Field(pattern=r"^\d{6}$")] | None = None
    device_secret: DeviceSecret | None = None


class RefreshIn(StrictModel):
    refresh_token: RefreshToken


class PinLockoutIn(StrictModel):
    device_id: UUID
    device_secret: DeviceSecret


class PinSetIn(StrictModel):
    pin: Pin


class PinVerifyIn(StrictModel):
    device_id: UUID
    device_secret: DeviceSecret
    pin: Pin


class PinResetIn(StrictModel):
    email: Email
    code: OtpCode
    device_id: UUID
    device_secret: DeviceSecret
    pin: Pin


class DeviceRegisterIn(StrictModel):
    name: Name
    platform: Literal["android", "ios"]


class PushTokenIn(StrictModel):
    token: Annotated[str, Field(pattern=r"^Expo(nent)?PushToken\[[A-Za-z0-9_-]{1,64}\]$")]


class PhoneChangeIn(StrictModel):
    phone: PhoneE164


class PhoneVerifyIn(StrictModel):
    code: OtpCode


class AcceptedOut(ResponseModel):
    status: Literal["sent_if_registered"] = "sent_if_registered"


class OtpSentOut(AcceptedOut):
    code: OtpCode | None = None


class PhoneChangeOut(ResponseModel):
    status: Literal["sent_if_available"] = "sent_if_available"


class ProfileOut(ResponseModel):
    user_id: UUID
    kind: str
    kinds: list[str]
    name: str | None
    phone: str | None
    email: str | None
    has_password: bool
    has_totp: bool
    cooling_until: datetime | None
    created_at: datetime


class TokenPairOut(ResponseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    session_id: UUID
    kind: Literal["web", "mobile", "staff"]
    new_device: bool


class PinResetOut(TokenPairOut):
    others_signed_out: int
    """Sessions ended that were not on this phone: the user's other phones and the web."""


class PinStatusOut(ResponseModel):
    set: bool
    code_email: str | None
    """The address a code to change the PIN goes to, masked as `al***@example.com`, or null for a user with no
    email address. The masking happens on the way out, so the whole address never reaches the phone for the screen
    that shows it back."""


class PendingLoginOut(ResponseModel):
    login_token: str
    expires_in: int
    totp_required: Literal[True] = True
    code: OtpCode | None = None


class StaffSignedInOut(TokenPairOut):
    """A password-only staff user's sign-in: the session itself, with no OTP step."""

    totp_required: Literal[False] = False


class PasswordLinkOut(ResponseModel):
    """The staff user an open first-password link is for."""

    email: str
    name: str | None
    expires_at: datetime


class PasswordLinkSentOut(ResponseModel):
    sent_to: str
    """The address the link went to, masked."""
    expires_at: datetime


class StepUpOut(ResponseModel):
    until: datetime


class SessionOut(ResponseModel):
    session_id: UUID
    kind: str
    device_id: UUID | None
    device_name: str | None
    created_at: datetime
    last_seen: datetime
    trusted_until: datetime | None
    user_agent: str | None
    current: bool


class SessionsOut(ResponseModel):
    items: list[SessionOut]


class DeviceOut(ResponseModel):
    device_id: UUID
    device_secret: str
    status: Literal["active", "pending"]


class SupportGrantOut(ResponseModel):
    grant_id: UUID
    until: datetime


class AuditEntryOut(ResponseModel):
    id: int
    at: datetime
    actor: UUID | None
    tenant: UUID | None
    what: str
    meta: dict[str, Any]


class AuditPageOut(ResponseModel):
    items: list[AuditEntryOut]
    before: int | None
    """The id to pass as `before` for the next page; null when this page was not full."""


class MembershipOut(ResponseModel):
    tenant_id: UUID
    role: str
    vehicle_scope: list[str] | None


class MeOut(ResponseModel):
    user_id: UUID
    kind: str
    kinds: list[str]
    role: str | None
    tenant_id: UUID | None
    memberships: list[MembershipOut]
    permissions: list[str]
    stepped_up_until: datetime | None
    cooling_until: datetime | None
    device_id: UUID | None
