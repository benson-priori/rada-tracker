import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from rada.adapters.sms.wording import Wordings
from rada.identity import tokens
from rada.identity.delivery import Outcome, deliver
from rada.identity.errors import TooManyAttempts, Unauthenticated
from rada.identity.phones import phone_last3
from rada.identity.ports import Clock, SmsSender
from rada.identity.store import IdentityStore, OtpIssueOutcome
from rada.identity.tokens import code_hash, new_code

log = logging.getLogger("rada.identity.otp")

CODE_DIGITS = 6
CODE_TTL_SECONDS = 600
LOCK_SECONDS = 1800
SIGN_IN_CODE = "identity.sign_in_code"


async def send_code_sms(sms: SmsSender, wordings: Wordings, wording: str, phone: str, code: str, key: str) -> object:
    """One code SMS in the words staff last saved for `wording`, read at send time after the issue has committed.
    A read that fails goes out in the seed's words; a render that fails raises into `deliver`, which answers
    `failed`. The code is never logged."""
    body = (await wordings.template(wording)).render({"code": code})
    return await sms.send(phone, body, key)


@dataclass(frozen=True, slots=True)
class OtpSendResult:
    outcome: OtpIssueOutcome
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
        sms: SmsSender,
        clock: Clock,
        pepper: bytes,
        wordings: Wordings,
        on_screen_phones: frozenset[str] = frozenset(),
        on_screen_all: bool = False,
    ):
        self.store = store
        self.sms = sms
        self.clock = clock
        self.pepper = pepper
        self.wordings = wordings
        self.on_screen_phones = on_screen_phones
        self.on_screen_all = on_screen_all

    async def send(self, phone: str, ip: str) -> OtpSendResult:
        code = new_code(CODE_DIGITS)
        issued = await self.store.otp_issue(phone, ip, code_hash(code, phone, self.pepper), CODE_TTL_SECONDS)
        if issued.outcome != "sent":
            log.info("otp_send outcome=%s phone_last3=%s", issued.outcome, phone_last3(phone))
            return OtpSendResult(issued.outcome, None)
        # The key must differ per issue: two issues of the same code to the same phone would otherwise look
        # like a retry to the gateway, which returns the first result and sends nothing, so the user who asked
        # for a new code never gets one.
        issued_at = int(self.clock.now().timestamp())
        key = f"otp:{code_hash(code, phone, self.pepper)[:16]}:{issued_at}"
        subject = f"phone:{tokens.key_hash(phone)}"

        async def send_now() -> Outcome:
            return await deliver(
                self.store,
                lambda: send_code_sms(self.sms, self.wordings, SIGN_IN_CODE, phone, code, key),
                purpose="otp",
                subject=subject,
            )

        if not self.on_screen_all and phone not in self.on_screen_phones:
            return OtpSendResult("sent", send_now)
        log.warning("otp_send on_screen phone_last3=%s", phone_last3(phone))
        return OtpSendResult("sent", send_now, code)

    async def verify(self, phone: str, code: str, ip: str, user_agent: str) -> OtpVerifyResult:
        verified = await self.store.otp_verify(phone, code_hash(code, phone, self.pepper), ip, user_agent)
        if verified.outcome == "locked":
            raise TooManyAttempts(LOCK_SECONDS)
        if verified.outcome != "ok" or verified.user_id is None or verified.kind is None:
            raise Unauthenticated(code="invalid_code")
        return OtpVerifyResult(verified.user_id, verified.kind)
