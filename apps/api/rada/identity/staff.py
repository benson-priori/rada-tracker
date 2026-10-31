import logging
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from rada.adapters.breach.port import BreachCheckIndeterminate, BreachCheckPermanent, BreachCheckTemporary
from rada.adapters.totp import generate_secret, provisioning_uri
from rada.core.errors import Forbidden, Invalid
from rada.identity import passwords, policy
from rada.identity.actor import Actor
from rada.identity.errors import TooManyAttempts, Unauthenticated, Unavailable
from rada.identity.ports import BreachedPasswordChecker, Clock, TotpVerifier
from rada.identity.secretbox import SecretBox
from rada.identity.sessions import PENDING_LOGIN_SECONDS, Sessions, TokenPair
from rada.identity.store import IdentityStore
from rada.identity.tokens import new_token, token_hash, token_kind

log = logging.getLogger("rada.identity.staff")
ISSUER = "Rada"


@dataclass(frozen=True, slots=True)
class PendingLogin:
    login_token: str
    expires_in: int = PENDING_LOGIN_SECONDS


@dataclass(frozen=True, slots=True)
class TotpEnrolment:
    provisioning_uri: str


class Staff:
    def __init__(
        self,
        store: IdentityStore,
        clock: Clock,
        box: SecretBox,
        totp_verifier: TotpVerifier,
        breach_checker: BreachedPasswordChecker,
        sessions: Sessions,
    ):
        self.store = store
        self.clock = clock
        self.box = box
        self.totp = totp_verifier
        self.breach = breach_checker
        self.sessions = sessions

    async def login(self, email: str, password: str, *, ip: str, user_agent: str) -> PendingLogin | TokenPair:
        creds = await self.store.staff_password_verify_begin(email.strip().lower(), ip)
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
        # No opportunistic rehash here. `identity.staff_password_set` revokes the user's other sessions, which
        # is right for a password change and wrong for a transparent parameter upgrade: a successful sign-in
        # would sign the same person out of every other device and write a password-change audit row. The
        # parameters are upgraded on the next explicit change instead (requests-to-db.md asks whether a
        # revocation-free rehash entry point is worth having).
        _ = rehash
        if await self.store.staff_password_only(creds.user_id):
            return await self.sessions.create(
                creds.user_id, "staff", device_id=None, trusted=False, ip=ip, user_agent=user_agent
            )
        token = new_token("lt")
        await self.store.staff_login_pending_create(
            creds.user_id, token_hash(token), now + timedelta(seconds=PENDING_LOGIN_SECONDS)
        )
        return PendingLogin(token)

    async def totp_login(self, login_token: str, code: str, *, ip: str, user_agent: str) -> TokenPair:
        if token_kind(login_token) != "lt":
            raise Unauthenticated(code="invalid_credentials")
        pending_hash = token_hash(login_token)
        user_id = await self.store.staff_login_pending_get(pending_hash)
        if user_id is None:
            raise Unauthenticated(code="invalid_credentials")
        record = await self.store.staff_totp_get(user_id)
        if record is None:
            raise Unauthenticated(code="invalid_credentials")
        secret = self.box.decrypt(record.secret_enc, user_id.bytes)
        counter = self.totp.verify(secret, code, self.clock.now())
        if counter is None or not await self.store.staff_totp_accept(user_id, counter):
            raise Unauthenticated(code="invalid_code")
        if await self.store.staff_login_pending_consume(pending_hash) != user_id:
            raise Unauthenticated(code="invalid_credentials")
        return await self.sessions.create(user_id, "staff", device_id=None, trusted=False, ip=ip, user_agent=user_agent)

    async def set_password(self, actor: Actor, user_id: UUID, password: str, email: str | None) -> None:
        if actor.user_id != user_id and not actor.can("staff_manage"):
            raise Forbidden(code="permission_denied")
        error = passwords.policy_error(password, email)
        if error:
            raise Invalid(code=error)
        try:
            breached = await self.breach.is_breached(passwords.normalise(password))
        except (BreachCheckTemporary, BreachCheckIndeterminate) as e:
            # Fail closed: without an answer we do not know the password is unbreached, so we refuse rather
            # than store it. 503 says "try again", which is true for these two families.
            log.warning("breach_check_unavailable code=%s", e.code)
            raise Unavailable(code="breach_check_unavailable") from e
        except BreachCheckPermanent as e:
            # The provider contract broke or the input was unusable: a retry will not help, so this is a 400
            # against the input, not an outage.
            log.warning("breach_check_rejected code=%s", e.code)
            raise Invalid(code="password_not_checkable") from e
        except Exception:
            # Our own bug must read as a bug, not as a provider outage.
            log.exception("breach_check_failed")
            raise
        if breached:
            raise Invalid(code="password_breached")
        # Changing your own password signs out your other sessions but not the one you are using; a staff
        # manager changing someone else's revokes every one of theirs.
        keep = actor.session_id if actor.user_id == user_id else None
        await self.store.staff_password_set(actor.user_id, user_id, await passwords.hash_password_async(password), keep)

    async def enrol_totp(self, actor: Actor, user_id: UUID, account: str) -> TotpEnrolment:
        if actor.user_id != user_id and not actor.can("staff_manage"):
            raise Forbidden(code="permission_denied")
        secret = generate_secret()
        await self.store.staff_totp_set(actor.user_id, user_id, self.box.encrypt(secret, user_id.bytes))
        return TotpEnrolment(provisioning_uri(secret, account, ISSUER))

    async def set_role(self, actor: Actor, user_id: UUID, role: str) -> None:
        if not actor.can("staff_manage"):
            raise Forbidden(code="permission_denied")
        if role not in policy.STAFF_ROLES:
            raise Invalid(code="role_unknown")
        await self.store.staff_role_set(actor.user_id, user_id, role)
