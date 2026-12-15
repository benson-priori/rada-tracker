import logging
from dataclasses import replace
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from rada.adapters.email import FakeEmailGateway
from rada.adapters.sms.wording import Wordings
from rada.adapters.totp import Rfc6238Verifier
from rada.core.errors import Forbidden, Invalid
from rada.core.settings import Settings
from rada.identity import policy
from rada.identity.actor import Actor
from rada.identity.deletion import AccountDeletion
from rada.identity.devices import DeviceRegistration, Devices
from rada.identity.errors import AppAccessMissing, StaffOnlyAccount
from rada.identity.otp import Otp, OtpSendResult
from rada.identity.phone_change import PhoneChange, PhoneChangeStarted
from rada.identity.phones import normalise_phone
from rada.identity.pin_signin import PinReset, Pins, PinStatus
from rada.identity.ports import BreachedPasswordChecker, Clock, EmailSender, SmsSender, TotpVerifier
from rada.identity.secretbox import SecretBox
from rada.identity.sessions import Sessions, TokenPair
from rada.identity.staff import PendingLogin, Staff
from rada.identity.staff_links import LinkSent, StaffPasswordLinks
from rada.identity.stepup import Method, StepUp, StepUpGrant
from rada.identity.store import App, IdentityStore, Profile, SessionActor, SessionInfo, StaffLinkHolder, SupportGrant
from rada.identity.support import Support

Client = Literal["web", "mobile"]

SUPPORT_VIEW = "fleet_view_granted"

log = logging.getLogger("rada.identity.service")


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class RefuseBreachCheck:
    async def is_breached(self, password: str) -> bool:
        raise RuntimeError("no breached-password checker configured")


def otp_pepper(settings: Settings) -> bytes:
    if settings.otp_pepper is None:
        raise RuntimeError("RADA_OTP_PEPPER is required to start the API")
    pepper = settings.otp_pepper.get_secret_value().encode()
    if len(pepper) < 16:
        raise RuntimeError("RADA_OTP_PEPPER must be at least 16 characters")
    return pepper


def on_screen_phones(settings: Settings) -> frozenset[str]:
    try:
        return frozenset(normalise_phone(phone) for phone in settings.otp_on_screen_phones)
    except ValueError as e:
        raise RuntimeError("RADA_OTP_ON_SCREEN_PHONES takes Kenyan phone numbers, comma-separated") from e


def on_screen_emails(settings: Settings) -> frozenset[str]:
    return frozenset(email.strip().lower() for email in settings.otp_on_screen_emails if email.strip())


def totp_box(settings: Settings) -> SecretBox:
    if settings.totp_key is None:
        raise RuntimeError("RADA_TOTP_KEY is required for TOTP enrolment")
    return SecretBox.from_setting(settings.totp_key.get_secret_value())


def totp_box_optional(settings: Settings) -> SecretBox | None:
    if settings.totp_key is None or not settings.totp_key.get_secret_value().strip():
        return None
    return SecretBox.from_setting(settings.totp_key.get_secret_value())


class Identity:
    def __init__(
        self,
        store: IdentityStore,
        sms: SmsSender,
        settings: Settings,
        *,
        email: EmailSender | None = None,
        clock: Clock | None = None,
        totp_verifier: TotpVerifier | None = None,
        breach_checker: BreachedPasswordChecker | None = None,
        wordings: Wordings,
    ):
        pepper = otp_pepper(settings)
        box = totp_box_optional(settings)
        self.clock = clock or SystemClock()
        verifier = totp_verifier or Rfc6238Verifier()
        email_sender: EmailSender = email if email is not None else FakeEmailGateway()
        self.store = store
        self.sessions = Sessions(store, self.clock)
        on_screen = on_screen_emails(settings)
        self.otp = Otp(
            store,
            email_sender,
            self.clock,
            pepper,
            on_screen,
            on_screen_all=settings.otp_on_screen_all,
            office_app_url=settings.office_app_url,
        )
        self.devices = Devices(store)
        self.deletion = AccountDeletion(store)
        self.stepup = StepUp(
            store,
            email_sender,
            self.clock,
            pepper,
            self.devices,
            on_screen,
            on_screen_all=settings.otp_on_screen_all,
        )
        if settings.otp_on_screen_all:
            log.warning(
                "otp_on_screen_all is ON: every sign-in and step-up code is returned to the caller; "
                "keep this off in production once AWS SES email delivery is live"
            )
        self.staff = Staff(
            store,
            self.clock,
            box,
            verifier,
            breach_checker or RefuseBreachCheck(),
            self.sessions,
            email=email_sender,
            pepper=pepper,
            on_screen_emails=on_screen,
            on_screen_all=settings.otp_on_screen_all,
        )
        self.staff_links = StaffPasswordLinks(
            store, email_sender, self.clock, breach_checker or RefuseBreachCheck(), settings.office_app_url
        )
        self.support = Support(store, self.clock)
        self.phone = PhoneChange(store, sms, self.clock, pepper, wordings)
        self.pins = Pins(
            store,
            self.clock,
            self.sessions,
            self.otp,
            self.devices,
            max_wrong=settings.pin_max_wrong,
            lock_seconds=settings.pin_lock_seconds,
        )

    async def otp_send(self, email: str, ip: str, app: App | None = None) -> OtpSendResult:
        return await self.otp.send(email, ip, app)

    async def otp_verify(
        self,
        email: str,
        code: str,
        client: Client,
        *,
        ip: str,
        user_agent: str,
        device_id: UUID | None = None,
        device_secret: str | None = None,
        trusted: bool = False,
        app: App | None = None,
    ) -> TokenPair:
        """`app` names the app signing in; the account must hold its kind (`403 app_access_missing`). A client too
        old to name one keeps the old rule, owner or technician, and a staff-only account is `403 staff_account`."""
        verified = await self.otp.verify(email, code, ip, user_agent)
        contact = await self.store.user_contact(verified.user_id)
        if contact is not None and not contact.can_use(app):
            raise AppAccessMissing() if app is not None else StaffOnlyAccount()
        if client == "mobile":
            await self.devices.admit(verified.user_id, device_id, device_secret)
            return await self.sessions.create(
                verified.user_id, "mobile", device_id=device_id, trusted=False, ip=ip, user_agent=user_agent
            )
        return await self.sessions.create(
            verified.user_id, "web", device_id=None, trusted=trusted, ip=ip, user_agent=user_agent
        )

    async def staff_login(self, email: str, password: str, *, ip: str, user_agent: str) -> PendingLogin | TokenPair:
        return await self.staff.login(email, password, ip=ip, user_agent=user_agent)

    async def staff_login_resend(self, login_token: str) -> str | None:
        return await self.staff.resend_login_otp(login_token)

    async def staff_totp(self, login_token: str, code: str, *, ip: str, user_agent: str) -> TokenPair:
        return await self.staff.totp_login(login_token, code, ip=ip, user_agent=user_agent)

    async def staff_password_link_send(self, actor: Actor, user_id: UUID) -> LinkSent:
        return await self.staff_links.send(actor, user_id)

    async def staff_password_link_check(self, token: str) -> StaffLinkHolder:
        return await self.staff_links.check(token)

    async def staff_password_link_redeem(self, token: str, password: str) -> None:
        await self.staff_links.redeem(token, password)

    async def refresh(
        self, refresh_token: str, *, ip: str, user_agent: str, device_secret: str | None = None
    ) -> TokenPair:
        return await self.sessions.refresh(refresh_token, ip=ip, user_agent=user_agent, device_secret=device_secret)

    async def actor_for(self, access_token: str, tenant_header: str | None, route: str | None = None) -> Actor | None:
        row = await self.sessions.actor_from_token(access_token)
        if row is None:
            return None
        tenant_id = self._parse_tenant(tenant_header)
        base = self._base(row)
        if tenant_id is None:
            return self._without_tenant(base, row)
        if base.membership_in(tenant_id) is not None:
            return base.for_tenant(tenant_id)
        if SUPPORT_VIEW not in base.permissions:
            raise Forbidden(code="tenant_forbidden")
        return await self._support_actor(base, tenant_id, route)

    @staticmethod
    def _parse_tenant(header: str | None) -> UUID | None:
        if header is None or header == "":
            return None
        try:
            return UUID(header)
        except ValueError as e:
            raise Invalid(code="tenant_header_invalid") from e

    @staticmethod
    def _granted(row: SessionActor) -> frozenset[str]:
        """The account-wide permissions this session may use. Staff rights ride only on a staff session, which is
        the one kind the password-and-authenticator sign-in creates. One person may now hold the staff role and a
        fleet at once, so the same account can sign in by email code for the owner or fundi app; that code proves
        the inbox, not the second factor, so such a session carries the person's fleet rights and none of their
        staff rights. Without this, an inbox alone would open the office panel."""
        granted = row.permissions - policy.TENANT_PERMISSIONS
        return granted if row.session_kind == "staff" else granted - policy.STAFF_PERMISSIONS

    @classmethod
    def _base(cls, row: SessionActor) -> Actor:
        return Actor(
            user_id=row.user_id,
            kind=row.kind,
            session_id=row.session_id,
            role=row.role,
            memberships=row.memberships,
            stepped_up_until=row.stepped_up_until,
            cooling_until=row.cooling_until,
            device_id=row.device_id,
            kinds=row.kinds,
            granted=cls._granted(row),
        )

    @staticmethod
    def _without_tenant(base: Actor, row: SessionActor) -> Actor:
        """A user whose only standing is one tenant is placed in it; one with rights of its own stays outside."""
        if not base.granted and len(row.memberships) == 1:
            return base.for_tenant(row.memberships[0].tenant_id)
        return base

    async def _support_actor(self, base: Actor, tenant_id: UUID, route: str | None) -> Actor:
        grant = await self.support.active_for(base.user_id, tenant_id)
        if grant is None:
            raise Forbidden(code="tenant_forbidden")
        await self.support.record_view(grant.grant_id, base.user_id, route or "")
        return replace(base, kind="support_grant", role=None, tenant_id=tenant_id, grant_id=grant.grant_id)

    async def step_up_send(self, actor: Actor) -> str | None:
        return await self.stepup.send_code(actor)

    async def step_up(
        self, actor: Actor, method: Method, *, code: str | None = None, device_secret: str | None = None
    ) -> StepUpGrant:
        return await self.stepup.verify(actor, method, code=code, device_secret=device_secret)

    async def revoke(self, actor: Actor, session_id: UUID) -> bool:
        return await self.sessions.revoke(actor.user_id, session_id)

    async def revoke_all(self, actor: Actor) -> int:
        return await self.sessions.revoke_all(actor.user_id, actor.user_id)

    async def sessions_list(self, actor: Actor) -> list[SessionInfo]:
        return await self.sessions.list(actor.user_id)

    async def register_device(self, actor: Actor, name: str, platform: str) -> DeviceRegistration:
        return await self.devices.register(actor, name, platform)

    async def pin_lockout(self, device_id: UUID, device_secret: str) -> int:
        return await self.devices.lockout(device_id, device_secret)

    async def pin_status(self, actor: Actor) -> PinStatus:
        return await self.pins.status(actor)

    async def pin_set_first(self, actor: Actor, pin: str) -> None:
        await self.pins.set_first(actor, pin)

    async def pin_verify(self, device_id: UUID, device_secret: str, pin: str, *, ip: str, user_agent: str) -> TokenPair:
        return await self.pins.verify(device_id, device_secret, pin, ip=ip, user_agent=user_agent)

    async def pin_reset(
        self, email: str, code: str, device_id: UUID, device_secret: str, pin: str, *, ip: str, user_agent: str
    ) -> PinReset:
        return await self.pins.reset(email, code, device_id, device_secret, pin, ip=ip, user_agent=user_agent)

    async def push_token_set(self, actor: Actor, token: str) -> None:
        await self.store.push_token_set(actor.user_id, actor.session_id, token)

    async def push_token_clear(self, actor: Actor) -> bool:
        return await self.store.push_token_clear(actor.user_id, actor.session_id)

    async def profile(self, actor: Actor) -> Profile:
        return await self.store.user_profile(actor.user_id)

    async def phone_change_begin(self, actor: Actor, new_phone: str) -> PhoneChangeStarted:
        return await self.phone.begin(actor, new_phone)

    async def phone_change_complete(self, actor: Actor, code: str) -> Profile:
        return await self.phone.complete(actor, code)

    async def support_grant_create(self, actor: Actor) -> SupportGrant:
        return await self.support.create(actor)

    async def support_grant_end(self, actor: Actor) -> bool:
        return await self.support.end(actor)
