from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from rada.identity.actor import Membership

OtpIssueOutcome = Literal["sent", "unknown_phone", "phone_limited", "ip_limited", "locked"]
EmailOtpIssueOutcome = Literal["sent", "unknown_email", "email_limited", "ip_limited", "locked"]
OtpVerifyOutcome = Literal["ok", "wrong", "expired", "locked", "unknown"]
RefreshOutcome = Literal["rotated", "reused", "invalid", "device_mismatch"]
StepUpCodeOutcome = Literal["sent", "limited"]
StepUpVerifyOutcome = Literal["ok", "wrong", "expired", "locked"]
StaffOtpOutcome = Literal["ok", "wrong", "invalid", "locked"]
PhoneChangeBeginOutcome = Literal["sent", "limited", "phone_in_use"]
PhoneChangeOutcome = Literal["ok", "wrong", "expired", "locked", "phone_in_use"]
APP_KINDS = frozenset({"owner_user", "technician"})
App = Literal["owner", "fundi"]
"""Which app a sign-in is for: the owner app and site, or the Fundi (technician) app."""
APP_KIND: dict[str, str] = {"owner": "owner_user", "fundi": "technician"}
"""The kind an account must hold to use each app."""
SessionKind = Literal["web", "mobile", "staff"]
PinTryOutcome = Literal["check", "invalid_device", "phone_pending", "phone_locked", "no_pin", "locked"]


@dataclass(frozen=True, slots=True)
class OtpIssued:
    outcome: OtpIssueOutcome
    user_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class EmailOtpIssued:
    outcome: EmailOtpIssueOutcome
    user_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class StaffLinkRecipient:
    """Where a first-password link goes and whom it greets."""

    email: str
    name: str | None


@dataclass(frozen=True, slots=True)
class StaffLinkHolder:
    """The staff user an open first-password link is for."""

    user_id: UUID
    email: str
    name: str | None
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class StaffOtpVerified:
    outcome: StaffOtpOutcome
    user_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class OtpVerified:
    outcome: OtpVerifyOutcome
    user_id: UUID | None = None
    kind: str | None = None


@dataclass(frozen=True, slots=True)
class SessionCreated:
    session_id: UUID
    new_device: bool


@dataclass(frozen=True, slots=True)
class SessionActor:
    user_id: UUID
    kind: str
    role: str | None
    memberships: tuple[Membership, ...]
    session_id: UUID
    session_kind: str
    stepped_up_until: datetime | None
    cooling_until: datetime | None
    device_id: UUID | None
    kinds: tuple[str, ...] = ()
    permissions: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Refreshed:
    outcome: RefreshOutcome
    session_id: UUID | None = None
    user_id: UUID | None = None
    kind: str | None = None


@dataclass(frozen=True, slots=True)
class SessionInfo:
    session_id: UUID
    kind: str
    device_id: UUID | None
    device_name: str | None
    created_at: datetime
    last_seen: datetime
    trusted_until: datetime | None
    user_agent: str | None


@dataclass(frozen=True, slots=True)
class StepUpCodeIssued:
    outcome: StepUpCodeOutcome
    phone: str | None = None


@dataclass(frozen=True, slots=True)
class StepUpEmailIssued:
    outcome: StepUpCodeOutcome
    email: str | None = None


@dataclass(frozen=True, slots=True)
class StaffCredentials:
    user_id: UUID
    password_hash: str
    locked_until: datetime | None


@dataclass(frozen=True, slots=True)
class TotpRecord:
    secret_enc: bytes
    last_counter: int


@dataclass(frozen=True, slots=True)
class SupportGrant:
    grant_id: UUID
    until: datetime


@dataclass(frozen=True, slots=True)
class RateHit:
    allowed: bool
    count: int
    retry_after: int


@dataclass(frozen=True, slots=True)
class PinTry:
    """One PIN try the store has already counted as wrong; `locked_until` is the lock it sets if the PIN is wrong,
    or the lock in force when the outcome is `locked`."""

    outcome: PinTryOutcome
    user_id: UUID | None = None
    pin_hash: str | None = None
    locked_until: datetime | None = None


@dataclass(frozen=True, slots=True)
class BudgetHit:
    count: int
    allowed: bool


@dataclass(frozen=True, slots=True)
class Contact:
    phone: str | None
    email: str | None
    kind: str
    status: str
    kinds: tuple[str, ...] = ()

    def uses_the_apps(self) -> bool:
        """Whether the account may open a web or mobile session: it holds the owner or technician kind, as
        identity.session_create requires. A staff-only account signs in on the office site."""
        return not APP_KINDS.isdisjoint(self.kinds or (self.kind,))

    def can_use(self, app: App | None) -> bool:
        """Whether the account may sign in to `app`: the owner app needs the owner kind, the Fundi app the technician
        kind. None is a client too old to name its app, which keeps the old rule (`uses_the_apps`)."""
        if self.status != "active":
            return False
        if app is None:
            return self.uses_the_apps()
        return APP_KIND[app] in (self.kinds or (self.kind,))


@dataclass(frozen=True, slots=True)
class MobileDevice:
    """A registered phone, never its secret hash (`identity.device_t`)."""

    device_id: UUID
    user_id: UUID
    name: str
    platform: str
    status: str
    created_at: datetime
    approved_at: datetime | None


@dataclass(frozen=True, slots=True)
class PendingPhone:
    """A technician's phone waiting for staff approval, with the technician who registered it
    (`identity.pin_devices_pending` without its `total`)."""

    device_id: UUID
    user_id: UUID
    name: str
    platform: str
    created_at: datetime
    technician_name: str
    technician_phone: str | None
    technician_status: str


@dataclass(frozen=True, slots=True)
class PendingPhones:
    items: list[PendingPhone]
    total: int
    """Every waiting phone that matched, including those beyond `items`."""


PENDING_PAGE = 100
"""The most waiting phones one read returns, the bound `identity.pin_devices_pending` enforces."""


@dataclass(frozen=True, slots=True)
class AutoApproval:
    """A technician whose new phones become active on registration, without waiting for the office, until `until`
    (`identity.phone_auto_approve_set`)."""

    user_id: UUID
    until: datetime
    set_at: datetime


@dataclass(frozen=True, slots=True)
class AutoApprovedTechnician:
    """A switch still in date, with who it is for (`identity.phone_auto_approvals_list`)."""

    user_id: UUID
    name: str | None
    phone: str | None
    until: datetime
    set_at: datetime


AUTO_APPROVALS_SHOWN = 100
"""The most switches one read returns, the bound `identity.phone_auto_approvals_list` enforces."""


@dataclass(frozen=True, slots=True)
class Profile:
    user_id: UUID
    kind: str
    name: str | None
    phone: str | None
    email: str | None
    has_password: bool
    has_totp: bool
    cooling_until: datetime | None
    created_at: datetime
    kinds: tuple[str, ...] = ()


class IdentityStore(Protocol):
    async def otp_issue(self, phone: str, ip: str, code_hash: str, ttl_seconds: int) -> OtpIssued: ...

    async def email_otp_issue(self, email: str, ip: str, code_hash: str, ttl_seconds: int) -> EmailOtpIssued: ...

    async def otp_verify(self, phone: str, code_hash: str, ip: str, user_agent: str) -> OtpVerified: ...

    async def email_otp_verify(self, email: str, code_hash: str, ip: str, user_agent: str) -> OtpVerified: ...

    async def session_create(
        self,
        user_id: UUID,
        kind: SessionKind,
        token_hash: str,
        refresh_hash: str,
        access_expires_at: datetime,
        idle_seconds: int,
        absolute_expires_at: datetime,
        device_id: UUID | None,
        trusted: bool,
        ip: str,
        user_agent: str,
    ) -> SessionCreated: ...

    async def session_get_actor(self, token_hash: str) -> SessionActor | None: ...

    async def session_refresh(
        self,
        refresh_hash: str,
        new_token_hash: str,
        new_refresh_hash: str,
        access_expires_at: datetime,
        device_secret_hash: str | None,
        ip: str,
        user_agent: str,
    ) -> Refreshed: ...

    async def session_revoke(self, actor: UUID, session_id: UUID) -> bool: ...

    async def sessions_revoke_all(self, actor: UUID, user_id: UUID) -> int: ...

    async def sessions_list(self, actor: UUID) -> list[SessionInfo]: ...

    async def stepup_grant(self, session_id: UUID, until: datetime) -> None: ...

    async def stepup_code_issue(self, session_id: UUID, code_hash: str, ttl_seconds: int) -> StepUpCodeIssued: ...

    async def stepup_email_issue(self, session_id: UUID, code_hash: str, ttl_seconds: int) -> StepUpEmailIssued: ...

    async def stepup_code_verify(self, session_id: UUID, code_hash: str) -> StepUpVerifyOutcome: ...

    async def staff_password_verify_begin(self, email: str, ip: str) -> StaffCredentials | None: ...

    async def staff_password_verify_end(self, user_id: UUID, ok: bool, ip: str, user_agent: str) -> datetime | None: ...

    async def staff_login_pending_create(self, user_id: UUID, token_hash: str, expires_at: datetime) -> None: ...

    async def staff_login_otp_create(
        self, user_id: UUID, token_hash: str, code_hash: str, expires_at: datetime
    ) -> None: ...

    async def staff_login_pending_get(self, token_hash: str) -> UUID | None: ...

    async def staff_login_pending_consume(self, token_hash: str) -> UUID | None: ...

    async def staff_login_otp_verify(
        self, token_hash: str, code_hash: str, ip: str, user_agent: str
    ) -> StaffOtpVerified: ...

    async def staff_password_only(self, user_id: UUID) -> bool: ...

    async def staff_totp_get(self, user_id: UUID) -> TotpRecord | None: ...

    async def staff_totp_accept(self, user_id: UUID, counter: int) -> bool: ...

    async def staff_password_set(
        self, actor: UUID, user_id: UUID, password_hash: str, keep_session: UUID | None = None
    ) -> None: ...

    async def staff_password_link_issue(
        self, actor: UUID, user_id: UUID, token_hash: str, expires_at: datetime
    ) -> StaffLinkRecipient: ...

    async def staff_password_link_peek(self, token_hash: str) -> StaffLinkHolder: ...

    async def staff_password_link_redeem(self, token_hash: str, password_hash: str) -> UUID: ...

    async def staff_totp_set(self, actor: UUID, user_id: UUID, secret_enc: bytes) -> None: ...

    async def staff_role_set(self, actor: UUID, user_id: UUID, role: str) -> None: ...

    async def pin_device_register(
        self,
        actor: UUID,
        session_id: UUID,
        device_id: UUID,
        secret_hash: str,
        name: str,
        platform: str,
    ) -> str: ...

    async def pin_device_verify(self, user_id: UUID, device_id: UUID, secret_hash: str) -> bool: ...

    async def pin_device_refusal(self, user_id: UUID, device_id: UUID, secret_hash: str) -> str | None: ...

    async def pin_device_lockout(self, device_id: UUID, secret_hash: str) -> int: ...

    async def pin_device_approve(self, actor: UUID, user_id: UUID, device_id: UUID) -> bool: ...

    async def pin_device_decline(self, actor: UUID, user_id: UUID, device_id: UUID) -> bool: ...

    async def pin_devices_list(self, actor: UUID, user_id: UUID | None = None) -> list[MobileDevice]: ...

    async def pin_devices_pending(
        self, actor: UUID, user_id: UUID | None = None, limit: int = PENDING_PAGE
    ) -> PendingPhones: ...

    async def phone_auto_approve_set(self, actor: UUID, user_id: UUID, until: datetime) -> AutoApproval: ...

    async def phone_auto_approve_clear(self, actor: UUID, user_id: UUID) -> bool: ...

    async def phone_auto_approvals_list(self, actor: UUID) -> list[AutoApprovedTechnician]: ...

    async def push_token_set(self, actor: UUID, session_id: UUID, token: str) -> None: ...

    async def push_token_clear(self, actor: UUID, session_id: UUID) -> bool: ...

    async def pin_status(self, user_id: UUID) -> bool: ...

    async def pin_set_first(self, actor: UUID, session_id: UUID, pin_hash: str) -> bool: ...

    async def pin_verify_begin(
        self, device_id: UUID, secret_hash: str, max_wrong: int, lock_seconds: int, ip: str, user_agent: str
    ) -> PinTry: ...

    async def pin_verify_end(
        self, user_id: UUID, ok: bool, device_id: UUID, ip: str, user_agent: str
    ) -> datetime | None: ...

    async def pin_reset(
        self, user_id: UUID, device_id: UUID, secret_hash: str, pin_hash: str, ip: str, user_agent: str
    ) -> int: ...

    async def support_grant_create(self, actor: UUID, tenant_id: UUID, until: datetime) -> SupportGrant: ...

    async def support_grant_end(self, actor: UUID, tenant_id: UUID) -> bool: ...

    async def support_grant_active(self, staff: UUID, tenant_id: UUID) -> SupportGrant | None: ...

    async def support_view_record(self, grant_id: UUID, staff: UUID, what: str) -> None: ...

    async def user_contact(self, user_id: UUID) -> Contact | None: ...

    async def user_profile(self, user_id: UUID) -> Profile: ...

    async def phone_change_begin(
        self, actor: UUID, new_phone: str, code_hash: str, ttl_seconds: int
    ) -> PhoneChangeBeginOutcome: ...

    async def phone_change_complete(self, actor: UUID, code_hash: str) -> PhoneChangeOutcome: ...

    async def rate_limit_hit(self, key: str, window_seconds: int, limit: int) -> RateHit: ...

    async def rate_limit_clear(self, key: str) -> None: ...

    async def budget_hit(self, principal: UUID, day: str, limit: int) -> BudgetHit: ...

    async def security_alert(self, rule: str, severity: str, subject: str, payload: dict) -> int: ...


@dataclass(frozen=True, slots=True)
class Invite:
    """An open invite as `tenancy.invite_t` shows it: never the token or its hash."""

    id: UUID
    tenant_id: UUID
    phone: str
    role: str
    vehicle_scope: list[str] | None
    invited_by: UUID
    expires_at: datetime
    created_at: datetime


@dataclass(frozen=True, slots=True)
class InviteNames:
    inviter: str | None
    fleet: str


class InviteStore(Protocol):
    async def invite_create(
        self, actor: UUID, tenant: UUID, phone: str, role: str, vehicle_scope: list[str] | None, token_hash: str
    ) -> Invite: ...

    async def invite_accept(self, actor: UUID, token_hash: str) -> Membership: ...

    async def invite_revoke(self, actor: UUID, tenant: UUID, invite: UUID) -> bool: ...

    async def invites_list(self, actor: UUID, tenant: UUID) -> list[Invite]: ...

    async def invite_names(self, actor: UUID, tenant: UUID) -> InviteNames: ...
