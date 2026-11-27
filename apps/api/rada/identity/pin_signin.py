import math
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from rada.core.errors import Conflict, Forbidden, Invalid, NotFound
from rada.identity.actor import Actor
from rada.identity.devices import Devices
from rada.identity.errors import PhoneRefused, TooManyAttempts, Unauthenticated
from rada.identity.masking import mask_email
from rada.identity.otp import Otp
from rada.identity.pins import hash_pin, pin_problem, verify_pin
from rada.identity.ports import Clock
from rada.identity.sessions import Sessions, TokenPair
from rada.identity.store import IdentityStore
from rada.identity.tokens import token_hash, token_kind

_DEVICE_REFUSALS = frozenset({"invalid_device", "phone_pending", "phone_locked"})


@dataclass(frozen=True, slots=True)
class PinReset:
    pair: TokenPair
    others_signed_out: int
    """Sessions ended that were not on this phone: the user's other phones and the web."""


@dataclass(frozen=True, slots=True)
class PinStatus:
    is_set: bool
    code_email: str | None
    """Where a code to change the PIN would go, masked, or None for a user with no email address."""


class Pins:
    """The 4-digit PIN a user signs in with on their own phones after the first SMS sign-in. The API checks it
    against an argon2id hash; `max_wrong` wrong tries in a row lock PIN sign-in for `lock_seconds`, and only an SMS
    code reset sets a new one, signing out everything else."""

    def __init__(
        self,
        store: IdentityStore,
        clock: Clock,
        sessions: Sessions,
        otp: Otp,
        devices: Devices,
        *,
        max_wrong: int,
        lock_seconds: int,
    ):
        self.store = store
        self.clock = clock
        self.sessions = sessions
        self.otp = otp
        self.devices = devices
        self.max_wrong = max_wrong
        self.lock_seconds = lock_seconds

    async def status(self, actor: Actor) -> PinStatus:
        """Whether the user has a PIN and, masked, the address a code to change it would go to. The address is
        masked here rather than on the phone, so the one the API hands back for that screen is already the one the
        owner may see."""
        is_set = await self.store.pin_status(actor.user_id)
        email = (await self.store.user_profile(actor.user_id)).email
        return PinStatus(is_set, None if email is None else mask_email(email))

    async def set_first(self, actor: Actor, pin: str) -> None:
        if actor.device_id is None:
            raise Forbidden(code="not_mobile_session")
        _refuse(pin)
        if not await self.store.pin_set_first(actor.user_id, actor.session_id, await hash_pin(pin)):
            raise Conflict(code="pin_already_set")

    async def verify(self, device_id: UUID, device_secret: str, pin: str, *, ip: str, user_agent: str) -> TokenPair:
        """A right PIN opens a mobile session on that phone. Every try counts before it is checked, so parallel
        guesses cannot pass the limit."""
        if token_kind(device_secret) != "ds":
            raise Unauthenticated(code="invalid_device")
        attempt = await self.store.pin_verify_begin(
            device_id, token_hash(device_secret), self.max_wrong, self.lock_seconds, ip, user_agent
        )
        if attempt.outcome in _DEVICE_REFUSALS:
            raise Unauthenticated(code=attempt.outcome)
        if attempt.outcome == "no_pin":
            raise Conflict(code="pin_not_set")
        if attempt.outcome == "locked":
            raise self._locked(attempt.locked_until)
        if attempt.user_id is None or attempt.pin_hash is None:
            raise Unauthenticated(code="invalid_device")
        ok = await verify_pin(attempt.pin_hash, pin)
        locked_until = await self.store.pin_verify_end(attempt.user_id, ok, device_id, ip, user_agent)
        if not ok:
            if locked_until is not None:
                raise self._locked(locked_until)
            raise Unauthenticated(code="invalid_pin")
        return await self.sessions.create(
            attempt.user_id, "mobile", device_id=device_id, trusted=False, ip=ip, user_agent=user_agent
        )

    async def reset(
        self, email: str, code: str, device_id: UUID, device_secret: str, pin: str, *, ip: str, user_agent: str
    ) -> PinReset:
        """Email, verification code, new PIN. An easy PIN is refused before the code is spent; a right code is spent
        even when the phone is then refused, as at sign-in. Another user's phone, even with its own secret, is
        `invalid_device`."""
        _refuse(pin)
        if token_kind(device_secret) != "ds":
            raise Unauthenticated(code="invalid_device")
        verified = await self.otp.verify(email, code, ip, user_agent)
        await self.devices.admit(verified.user_id, device_id, device_secret)
        try:
            others = await self.store.pin_reset(
                verified.user_id, device_id, token_hash(device_secret), await hash_pin(pin), ip, user_agent
            )
        except NotFound as e:
            raise PhoneRefused(code="invalid_device") from e
        pair = await self.sessions.create(
            verified.user_id, "mobile", device_id=device_id, trusted=False, ip=ip, user_agent=user_agent
        )
        return PinReset(pair, others)

    def _locked(self, until: datetime | None) -> TooManyAttempts:
        seconds = self.lock_seconds if until is None else math.ceil((until - self.clock.now()).total_seconds())
        return TooManyAttempts(max(seconds, 1), code="pin_locked")


def _refuse(pin: str) -> None:
    problem = pin_problem(pin)
    if problem is not None:
        raise Invalid(code=problem)
