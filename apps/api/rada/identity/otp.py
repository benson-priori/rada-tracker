import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from rada.adapters.email import recipient_hash, render_otp_email
from rada.adapters.sms.wording import Wordings
from rada.identity import tokens
from rada.identity.delivery import Outcome, deliver_email
from rada.identity.errors import TooManyAttempts, Unauthenticated
from rada.identity.ports import Clock, EmailSender, SmsSender
from rada.identity.store import EmailOtpIssueOutcome, IdentityStore
from rada.identity.tokens import code_hash, new_code

log = logging.getLogger("rada.identity.otp")

CODE_DIGITS = 6
CODE_TTL_SECONDS = 600
LOCK_SECONDS = 1800
SIGN_IN_CODE = "identity.sign_in_code"


async def send_code_sms(sms: SmsSender, wordings: Wordings, wording: str, phone: str, code: str, key: str) -> object:
    """One code SMS in the words staff last saved for `wording`, read at send time after the issue has committed.
    Kept for phone-change verification SMS; auth OTPs go over email."""
    body = (await wordings.template(wording)).render({"code": code})
    return await sms.send(phone, body, key)


@dataclass(frozen=True, slots=True)
class OtpSendResult:
    outcome: EmailOtpIssueOutcome
    send: Callable[[], Awaitable[Outcome]] | None
    code: str | None = None


@dataclass(frozen=True, slots=True)
class OtpVerifyResult:
    user_id: UUID
    kind: str


class Otp:
    def __init__(
        self,
        store: IdentityStore,
        email: EmailSender,
        clock: Clock,
        pepper: bytes,
        on_screen_emails: frozenset[str] = frozenset(),
        on_screen_all: bool = False,
    ):
        self.store = store
        self.email = email
        self.clock = clock
        self.pepper = pepper
        self.on_screen_emails = on_screen_emails
        self.on_screen_all = on_screen_all

    async def send(self, email: str, ip: str) -> OtpSendResult:
        target = email.strip().lower()
        code = new_code(CODE_DIGITS)
        issued = await self.store.email_otp_issue(target, ip, code_hash(code, target, self.pepper), CODE_TTL_SECONDS)
        if issued.outcome != "sent":
            log.info("otp_send outcome=%s recipient_hash=%s", issued.outcome, recipient_hash(target))
            return OtpSendResult(issued.outcome, None)
        issued_at = int(self.clock.now().timestamp())
        key = f"otp:{code_hash(code, target, self.pepper)[:16]}:{issued_at}"
        subject_tag = f"email:{tokens.key_hash(target)}"
        mail_subject, body_text, body_html = render_otp_email(
            code, purpose="sign_in", ttl_minutes=CODE_TTL_SECONDS // 60
        )

        async def send_now() -> Outcome:
            return await deliver_email(
                self.store,
                lambda: self.email.send(target, mail_subject, body_text, body_html, key),
                purpose="otp",
                subject=subject_tag,
            )

        if not self.on_screen_all and target not in self.on_screen_emails:
            return OtpSendResult("sent", send_now)
        log.warning("otp_send on_screen recipient_hash=%s", recipient_hash(target))
        return OtpSendResult("sent", send_now, code)

    async def verify(self, email: str, code: str, ip: str, user_agent: str) -> OtpVerifyResult:
        target = email.strip().lower()
        verified = await self.store.email_otp_verify(target, code_hash(code, target, self.pepper), ip, user_agent)
        if verified.outcome == "locked":
            raise TooManyAttempts(LOCK_SECONDS)
        if verified.outcome != "ok" or verified.user_id is None or verified.kind is None:
            raise Unauthenticated(code="invalid_code")
        return OtpVerifyResult(verified.user_id, verified.kind)
