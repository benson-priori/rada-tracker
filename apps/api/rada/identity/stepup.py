import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from rada.adapters.email import recipient_hash, render_otp_email
from rada.core.errors import Forbidden, Invalid
from rada.identity.actor import Actor
from rada.identity.delivery import deliver_email
from rada.identity.devices import Devices
from rada.identity.errors import TooManyAttempts, Unauthenticated, Unavailable
from rada.identity.otp import CODE_TTL_SECONDS, LOCK_SECONDS
from rada.identity.ports import Clock, EmailSender
from rada.identity.store import IdentityStore
from rada.identity.tokens import code_hash, new_code

log = logging.getLogger("rada.identity.stepup")

GRANT_SECONDS = 300
COOLING_HOURS = 24
Method = Literal["email_code", "device"]


@dataclass(frozen=True, slots=True)
class StepUpGrant:
    until: datetime


class StepUp:
    def __init__(
        self,
        store: IdentityStore,
        email: EmailSender,
        clock: Clock,
        pepper: bytes,
        devices: Devices,
        on_screen_emails: frozenset[str] = frozenset(),
        on_screen_all: bool = False,
    ):
        self.store = store
        self.email = email
        self.clock = clock
        self.pepper = pepper
        self.devices = devices
        self.on_screen_emails = on_screen_emails
        self.on_screen_all = on_screen_all

    async def send_code(self, actor: Actor) -> str | None:
        """Emails a 6-digit step-up code to the authenticated user (owner, technician or staff). Returns the code
        only when `RADA_OTP_ON_SCREEN_ALL` is set or the email is in `RADA_OTP_ON_SCREEN_EMAILS`."""
        code = new_code()
        scope = f"stepup:{actor.session_id}"
        issued = await self.store.stepup_email_issue(
            actor.session_id, code_hash(code, scope, self.pepper), CODE_TTL_SECONDS
        )
        if issued.outcome != "sent" or not issued.email:
            raise TooManyAttempts(3600)
        target = issued.email.strip().lower()
        key = f"stepup:{actor.session_id}:{code_hash(code, scope, self.pepper)[:16]}"
        mail_subject, body_text, body_html = render_otp_email(
            code, purpose="step_up", ttl_minutes=CODE_TTL_SECONDS // 60
        )
        outcome = await deliver_email(
            self.store,
            lambda: self.email.send(target, mail_subject, body_text, body_html, key),
            purpose="step_up",
            subject=f"user:{actor.user_id}",
        )
        if self.on_screen_all or target in self.on_screen_emails:
            log.warning("step_up_send on_screen recipient_hash=%s", recipient_hash(target))
            return code
        if outcome in ("sent", "unknown"):
            return None
        if outcome == "undeliverable":
            raise Invalid(code="email_undeliverable")
        raise Unavailable(code="email_unavailable")

    async def verify(self, actor: Actor, method: Method, *, code: str | None, device_secret: str | None) -> StepUpGrant:
        if method == "email_code":
            await self._verify_email_code(actor, code)
        elif method == "device":
            await self._verify_device(actor, device_secret)
        else:
            raise Invalid(code="method_unknown")
        until = self.clock.now() + timedelta(seconds=GRANT_SECONDS)
        await self.store.stepup_grant(actor.session_id, until)
        return StepUpGrant(until)

    async def _verify_email_code(self, actor: Actor, code: str | None) -> None:
        if not code:
            raise Unauthenticated(code="invalid_code")
        outcome = await self.store.stepup_code_verify(
            actor.session_id, code_hash(code, f"stepup:{actor.session_id}", self.pepper)
        )
        if outcome == "locked":
            raise TooManyAttempts(LOCK_SECONDS)
        if outcome != "ok":
            raise Unauthenticated(code="invalid_code")

    async def _verify_device(self, actor: Actor, device_secret: str | None) -> None:
        await self.devices.admit(actor.user_id, actor.device_id, device_secret)


def assert_not_cooling(actor: Actor, now: datetime) -> None:
    if actor.in_cooling(now):
        raise Forbidden(
            code="cooling_period", detail={"until": actor.cooling_until.isoformat() if actor.cooling_until else None}
        )
