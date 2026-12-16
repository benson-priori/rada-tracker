import logging
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from rada.adapters.breach.port import BreachCheckIndeterminate, BreachCheckPermanent, BreachCheckTemporary
from rada.adapters.email import recipient_hash, render_otp_email
from rada.adapters.totp import generate_secret, provisioning_uri
from rada.core.errors import Forbidden, Invalid
from rada.identity import passwords, policy
from rada.identity.actor import Actor
from rada.identity.delivery import deliver_email
from rada.identity.errors import TooManyAttempts, Unauthenticated, Unavailable
from rada.identity.otp import CODE_DIGITS
from rada.identity.ports import BreachedPasswordChecker, Clock, EmailSender, TotpVerifier
from rada.identity.secretbox import SecretBox
from rada.identity.sessions import PENDING_LOGIN_SECONDS, Sessions, TokenPair
from rada.identity.store import IdentityStore
from rada.identity.tokens import code_hash, new_code, new_token, token_hash, token_kind

log = logging.getLogger("rada.identity.staff")


async def vetted_password_hash(breach: BreachedPasswordChecker, password: str, email: str | None) -> str:
    """The Argon2 hash of a staff password that meets the policy and is in no known breach. The breach check fails
    closed: when it cannot answer, no password is stored."""
    error = passwords.policy_error(password, email)
    if error:
        raise Invalid(code=error)
    try:
        breached = await breach.is_breached(passwords.normalise(password))
    except (BreachCheckTemporary, BreachCheckIndeterminate) as e:
        log.warning("breach_check_unavailable code=%s", e.code)
        raise Unavailable(code="breach_check_unavailable") from e
    except BreachCheckPermanent as e:
        log.warning("breach_check_rejected code=%s", e.code)
        raise Invalid(code="password_not_checkable") from e
    except Exception:
        log.exception("breach_check_failed")
        raise
    if breached:
        raise Invalid(code="password_breached")
    return await passwords.hash_password_async(password)


ISSUER = "Rada"


@dataclass(frozen=True, slots=True)
class PendingLogin:
    login_token: str
    expires_in: int = PENDING_LOGIN_SECONDS
    code: str | None = None


@dataclass(frozen=True, slots=True)
class TotpEnrolment:
    provisioning_uri: str


class Staff:
    def __init__(
        self,
        store: IdentityStore,
        clock: Clock,
        box: SecretBox | None,
        totp_verifier: TotpVerifier,
        breach_checker: BreachedPasswordChecker,
        sessions: Sessions,
        *,
        email: EmailSender,
        pepper: bytes,
        on_screen_emails: frozenset[str] = frozenset(),
        on_screen_all: bool = False,
    ):
        self.store = store
        self.clock = clock
        self.box = box
        self.totp = totp_verifier
        self.breach = breach_checker
        self.sessions = sessions
        self.email = email
        self.pepper = pepper
        self.on_screen_emails = on_screen_emails
        self.on_screen_all = on_screen_all

    async def login(self, email: str, password: str, *, ip: str, user_agent: str) -> PendingLogin | TokenPair:
        target = email.strip().lower()
        creds = await self.store.staff_password_verify_begin(target, ip)
        ok, rehash = await passwords.verify_password_async(creds.password_hash if creds else None, password)
        if creds is None:
            raise Unauthenticated(code="invalid_credentials")
        now = self.clock.now()
        if creds.locked_until and now < creds.locked_until:
            await self.store.staff_password_verify_end(creds.user_id, False, ip, user_agent)
            raise TooManyAttempts(int((creds.locked_until - now).total_seconds()) + 1)
        locked_until = await self.store.staff_password_verify_end(creds.user_id, ok, ip, user_agent)
        if not ok:
            if locked_until and now < locked_until:
                raise TooManyAttempts(int((locked_until - now).total_seconds()) + 1)
            raise Unauthenticated(code="invalid_credentials")
        _ = rehash
        if await self.store.staff_password_only(creds.user_id):
            return await self.sessions.create(
                creds.user_id, "staff", device_id=None, trusted=False, ip=ip, user_agent=user_agent
            )
        token = new_token("lt")
        pending_hash = token_hash(token)
        code = new_code(CODE_DIGITS)
        hashed_code = code_hash(code, f"staff_login:{pending_hash}", self.pepper)
        await self.store.staff_login_otp_create(
            creds.user_id, pending_hash, hashed_code, now + timedelta(seconds=PENDING_LOGIN_SECONDS)
        )
        mail_subject, body_text, body_html = render_otp_email(
            code, purpose="staff_sign_in", ttl_minutes=max(1, PENDING_LOGIN_SECONDS // 60)
        )
        key = f"staff_login:{pending_hash[:16]}:{int(now.timestamp())}"
        outcome = await deliver_email(
            self.store,
            lambda: self.email.send(target, mail_subject, body_text, body_html, key),
            purpose="staff_login",
            subject=f"user:{creds.user_id}",
        )
        if self.on_screen_all or target in self.on_screen_emails:
            log.warning("staff_login on_screen recipient_hash=%s", recipient_hash(target))
            return PendingLogin(token, PENDING_LOGIN_SECONDS, code)
        if outcome in ("sent", "unknown"):
            return PendingLogin(token, PENDING_LOGIN_SECONDS)
        if outcome == "undeliverable":
            raise Invalid(code="email_undeliverable")
        raise Unavailable(code="email_unavailable")

    async def resend_login_otp(self, login_token: str) -> str | None:
        """Issue a fresh 6-digit email OTP for a pending staff login, replacing and invalidating the previous code."""
        if token_kind(login_token) != "lt":
            raise Unauthenticated(code="sign_in_expired")
        pending_hash = token_hash(login_token)
        user_id = await self.store.staff_login_pending_get(pending_hash)
        if user_id is None:
            raise Unauthenticated(code="sign_in_expired")
        contact = await self.store.user_contact(user_id)
        if contact is None or not contact.email or contact.status != "active" or "staff" not in contact.kinds:
            raise Unauthenticated(code="sign_in_expired")
        target = contact.email.strip().lower()
        now = self.clock.now()
        code = new_code(CODE_DIGITS)
        hashed_code = code_hash(code, f"staff_login:{pending_hash}", self.pepper)
        await self.store.staff_login_otp_create(
            user_id, pending_hash, hashed_code, now + timedelta(seconds=PENDING_LOGIN_SECONDS)
        )
        mail_subject, body_text, body_html = render_otp_email(
            code, purpose="staff_sign_in", ttl_minutes=max(1, PENDING_LOGIN_SECONDS // 60)
        )
        key = f"staff_login:{pending_hash[:16]}:{int(now.timestamp())}"
        outcome = await deliver_email(
            self.store,
            lambda: self.email.send(target, mail_subject, body_text, body_html, key),
            purpose="staff_login",
            subject=f"user:{user_id}",
        )
        if self.on_screen_all or target in self.on_screen_emails:
            log.warning("staff_login_resend on_screen recipient_hash=%s", recipient_hash(target))
            return code
        if outcome in ("sent", "unknown"):
            return None
        if outcome == "undeliverable":
            raise Invalid(code="email_undeliverable")
        raise Unavailable(code="email_unavailable")

    async def totp_login(self, login_token: str, code: str, *, ip: str, user_agent: str) -> TokenPair:
        """Complete staff sign-in by verifying the 6-digit email OTP bound to `login_token`. Five wrong codes close this
        sign-in (`sign_in_closed`) and nothing else: the person may start another at once, so it is not a timed lock.
        One that ran out or was already used answers `sign_in_expired`."""
        if token_kind(login_token) != "lt":
            raise Unauthenticated(code="sign_in_expired")
        pending_hash = token_hash(login_token)
        hashed_code = code_hash(code, f"staff_login:{pending_hash}", self.pepper)
        verified = await self.store.staff_login_otp_verify(pending_hash, hashed_code, ip, user_agent)
        if verified.outcome == "locked":
            raise Unauthenticated(code="sign_in_closed")
        if verified.outcome == "wrong":
            raise Unauthenticated(code="invalid_code")
        if verified.outcome != "ok" or verified.user_id is None:
            raise Unauthenticated(code="sign_in_expired")
        return await self.sessions.create(
            verified.user_id, "staff", device_id=None, trusted=False, ip=ip, user_agent=user_agent
        )

    async def set_password(self, actor: Actor, user_id: UUID, password: str, email: str | None) -> None:
        if actor.user_id != user_id and not actor.can("staff_manage"):
            raise Forbidden(code="permission_denied")
        hashed = await vetted_password_hash(self.breach, password, email)
        keep = actor.session_id if actor.user_id == user_id else None
        await self.store.staff_password_set(actor.user_id, user_id, hashed, keep)

    async def enrol_totp(self, actor: Actor, user_id: UUID, account: str) -> TotpEnrolment:
        if actor.user_id != user_id and not actor.can("staff_manage"):
            raise Forbidden(code="permission_denied")
        if self.box is None:
            raise RuntimeError("RADA_TOTP_KEY is required to enrol a TOTP authenticator")
        secret = generate_secret()
        await self.store.staff_totp_set(actor.user_id, user_id, self.box.encrypt(secret, user_id.bytes))
        return TotpEnrolment(provisioning_uri(secret, account, ISSUER))

    async def set_role(self, actor: Actor, user_id: UUID, role: str) -> None:
        if not actor.can("staff_manage"):
            raise Forbidden(code="permission_denied")
        if role not in policy.STAFF_ROLES:
            raise Invalid(code="role_unknown")
        await self.store.staff_role_set(actor.user_id, user_id, role)
