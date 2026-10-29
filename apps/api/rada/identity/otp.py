import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from rada.identity import tokens
from rada.identity.delivery import Outcome, deliver
from rada.identity.errors import TooManyAttempts, Unauthenticated
from rada.identity.phones import phone_last3
from rada.identity.ports import Clock, SmsSender
from rada.identity.store import IdentityStore, OtpIssueOutcome
from rada.identity.tokens import code_hash, new_code

log = logging.getLogger("rada.identity.otp")

CODE_DIGITS = 6
CODE_TTL_SECONDS = 300
LOCK_SECONDS = 1800
SMS_BODY = "Rada code: {code}. It expires in 5 minutes. Never share it with anyone."


@dataclass(frozen=True, slots=True)
class OtpSendResult:
    outcome: OtpIssueOutcome
    send: Callable[[], Awaitable[Outcome]] | None


@dataclass(frozen=True, slots=True)
class OtpVerifyResult:
    user_id: UUID
    kind: str


class Otp:
    def __init__(self, store: IdentityStore, sms: SmsSender, clock: Clock, pepper: bytes):
        self.store = store
        self.sms = sms
        self.clock = clock
        self.pepper = pepper

    async def send(self, phone: str, ip: str) -> OtpSendResult:
        code = new_code(CODE_DIGITS)
        issued = await self.store.otp_issue(phone, ip, code_hash(code, phone, self.pepper), CODE_TTL_SECONDS)
        if issued.outcome != "sent":
            log.info("otp_send outcome=%s phone_last3=%s", issued.outcome, phone_last3(phone))
            return OtpSendResult(issued.outcome, None)
        body = SMS_BODY.format(code=code)
        # The key must differ per issue: two issues of the same code to the same phone would otherwise look
        # like a retry to the gateway, which returns the first result and sends nothing, so the user who asked
        # for a new code never gets one.
        issued_at = int(self.clock.now().timestamp())
        key = f"otp:{code_hash(code, phone, self.pepper)[:16]}:{issued_at}"
        subject = f"phone:{tokens.key_hash(phone)}"

        async def send_now() -> Outcome:
            return await deliver(self.store, lambda: self.sms.send(phone, body, key), purpose="otp", subject=subject)

        return OtpSendResult("sent", send_now)

    async def verify(self, phone: str, code: str, ip: str, user_agent: str) -> OtpVerifyResult:
        verified = await self.store.otp_verify(phone, code_hash(code, phone, self.pepper), ip, user_agent)
        if verified.outcome == "locked":
            raise TooManyAttempts(LOCK_SECONDS)
        if verified.outcome != "ok" or verified.user_id is None or verified.kind is None:
            raise Unauthenticated(code="invalid_code")
        return OtpVerifyResult(verified.user_id, verified.kind)
