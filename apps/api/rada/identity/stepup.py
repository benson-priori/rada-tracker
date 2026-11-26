import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from rada.adapters.sms.wording import Wordings
from rada.core.errors import Forbidden, Invalid
from rada.identity.actor import Actor
from rada.identity.delivery import deliver
from rada.identity.devices import Devices
from rada.identity.errors import TooManyAttempts, Unauthenticated, Unavailable
from rada.identity.otp import CODE_TTL_SECONDS, LOCK_SECONDS, send_code_sms
from rada.identity.phones import phone_last3
from rada.identity.ports import Clock, SmsSender, TotpVerifier
from rada.identity.secretbox import SecretBox
from rada.identity.store import IdentityStore
from rada.identity.tokens import code_hash, new_code

log = logging.getLogger("rada.identity.stepup")

GRANT_SECONDS = 300
COOLING_HOURS = 24
STEP_UP_CODE = "identity.step_up_code"
Method = Literal["sms_code", "device", "totp"]


@dataclass(frozen=True, slots=True)
class StepUpGrant:
    until: datetime


class StepUp:
    def __init__(
        self,
        store: IdentityStore,
        sms: SmsSender,
        clock: Clock,
        pepper: bytes,
        totp_verifier: TotpVerifier,
        box: SecretBox,
        wordings: Wordings,
        devices: Devices,
        on_screen_phones: frozenset[str] = frozenset(),
        on_screen_all: bool = False,
    ):
        self.store = store
        self.sms = sms
        self.clock = clock
        self.pepper = pepper
        self.totp = totp_verifier
        self.box = box
        self.wordings = wordings
        self.devices = devices
        self.on_screen_phones = on_screen_phones
        self.on_screen_all = on_screen_all

    async def send_code(self, actor: Actor) -> str | None:
        """Texts a step-up code and returns it so the app can show it when the phone is in
        `RADA_OTP_ON_SCREEN_PHONES` (or `RADA_OTP_ON_SCREEN_ALL` is set), whose texts the gateway refuses; any
        other phone gets `None`."""
        if actor.kind == "staff":
            raise Invalid(code="method_not_applicable")
        code = new_code()
        scope = f"stepup:{actor.session_id}"
        issued = await self.store.stepup_code_issue(
            actor.session_id, code_hash(code, scope, self.pepper), CODE_TTL_SECONDS
        )
        if issued.outcome != "sent" or not issued.phone:
            raise TooManyAttempts(3600)
        phone = issued.phone
        key = f"stepup:{actor.session_id}:{code_hash(code, scope, self.pepper)[:16]}"
        outcome = await deliver(
            self.store,
            lambda: send_code_sms(self.sms, self.wordings, STEP_UP_CODE, phone, code, key),
            purpose="step_up",
            subject=f"user:{actor.user_id}",
        )
        if self.on_screen_all or phone in self.on_screen_phones:
            log.warning("step_up_send on_screen phone_last3=%s", phone_last3(phone))
            return code
        # An unknown outcome means the code may already be on its way, so it is never resent: the caller is
        # told it was sent and asks for another one if it does not arrive.
        if outcome in ("sent", "unknown"):
            return None
        if outcome == "budget_exhausted":
            raise Unavailable(code="sms_budget_exhausted")
        if outcome == "undeliverable":
            raise Invalid(code="phone_undeliverable")
        raise Unavailable(code="sms_unavailable")

    async def verify(self, actor: Actor, method: Method, *, code: str | None, device_secret: str | None) -> StepUpGrant:
        if method == "sms_code":
            await self._verify_sms(actor, code)
        elif method == "device":
            await self._verify_device(actor, device_secret)
        elif method == "totp":
            await self._verify_totp(actor, code)
        else:
            raise Invalid(code="method_unknown")
        until = self.clock.now() + timedelta(seconds=GRANT_SECONDS)
        await self.store.stepup_grant(actor.session_id, until)
        return StepUpGrant(until)

    async def _verify_sms(self, actor: Actor, code: str | None) -> None:
        if actor.kind == "staff" or not code:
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

    async def _verify_totp(self, actor: Actor, code: str | None) -> None:
        if actor.kind != "staff" or not code:
            raise Unauthenticated(code="invalid_code")
        record = await self.store.staff_totp_get(actor.user_id)
        if record is None:
            raise Unauthenticated(code="invalid_code")
        secret = self.box.decrypt(record.secret_enc, actor.user_id.bytes)
        counter = self.totp.verify(secret, code, self.clock.now())
        if counter is None or not await self.store.staff_totp_accept(actor.user_id, counter):
            raise Unauthenticated(code="invalid_code")


def assert_not_cooling(actor: Actor, now: datetime) -> None:
    if actor.in_cooling(now):
        raise Forbidden(
            code="cooling_period", detail={"until": actor.cooling_until.isoformat() if actor.cooling_until else None}
        )
