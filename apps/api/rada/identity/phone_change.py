"""Changing the phone an owner signs in with. The route asks for a fresh step-up first, so a stolen session alone
cannot start it. The code goes to the new number after the begin commits, so only whoever holds that number can
finish, and finishing starts the 24 hour cooling period."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from rada.adapters.sms.wording import Wordings
from rada.core.errors import Conflict, Invalid
from rada.identity.actor import Actor
from rada.identity.delivery import Outcome, deliver
from rada.identity.errors import TooManyAttempts
from rada.identity.otp import CODE_DIGITS, CODE_TTL_SECONDS, LOCK_SECONDS, send_code_sms
from rada.identity.phones import phone_last3
from rada.identity.ports import Clock, SmsSender
from rada.identity.store import IdentityStore, Profile
from rada.identity.tokens import code_hash, new_code

log = logging.getLogger("rada.identity.phone_change")

LIMIT_SECONDS = 3600
PHONE_CHANGE_CODE = "identity.phone_change_code"


@dataclass(frozen=True, slots=True)
class PhoneChangeStarted:
    send: Callable[[], Awaitable[Outcome]] | None


class PhoneChange:
    def __init__(self, store: IdentityStore, sms: SmsSender, clock: Clock, pepper: bytes, wordings: Wordings):
        self.store = store
        self.sms = sms
        self.clock = clock
        self.pepper = pepper
        self.wordings = wordings

    def _hash(self, actor: Actor, code: str) -> str:
        return code_hash(code, f"phone_change:{actor.user_id}", self.pepper)

    async def begin(self, actor: Actor, new_phone: str) -> PhoneChangeStarted:
        """A number that is already taken answers like a sent code and sends nothing, so the route cannot be used
        to find out whose number is registered. A second begin replaces the pending number and code; the count of
        wrong codes carries over, so starting again never lifts a lock."""
        code = new_code(CODE_DIGITS)
        hashed = self._hash(actor, code)
        outcome = await self.store.phone_change_begin(actor.user_id, new_phone, hashed, CODE_TTL_SECONDS)
        if outcome == "limited":
            raise TooManyAttempts(LIMIT_SECONDS)
        if outcome != "sent":
            log.info(
                "phone_change_begin outcome=%s user=%s phone_last3=%s", outcome, actor.user_id, phone_last3(new_phone)
            )
            return PhoneChangeStarted(None)
        key = f"phone_change:{hashed[:16]}:{int(self.clock.now().timestamp())}"

        async def send_now() -> Outcome:
            return await deliver(
                self.store,
                lambda: send_code_sms(self.sms, self.wordings, PHONE_CHANGE_CODE, new_phone, code, key),
                purpose="phone_change",
                subject=f"user:{actor.user_id}",
            )

        return PhoneChangeStarted(send_now)

    async def complete(self, actor: Actor, code: str) -> Profile:
        outcome = await self.store.phone_change_complete(actor.user_id, self._hash(actor, code))
        if outcome == "locked":
            raise TooManyAttempts(LOCK_SECONDS)
        if outcome == "phone_in_use":
            raise Conflict(code="phone_in_use")
        if outcome != "ok":
            raise Invalid(code="invalid_code")
        log.info("phone_changed user=%s", actor.user_id)
        return await self.store.user_profile(actor.user_id)
