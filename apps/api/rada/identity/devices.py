from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID, uuid4

from rada.core.errors import Conflict, Forbidden, NotFound, RadaError
from rada.identity.actor import Actor
from rada.identity.errors import PhoneRefused
from rada.identity.store import PENDING_PAGE, IdentityStore, MobileDevice, PendingPhones
from rada.identity.tokens import new_token, token_hash, token_kind


@dataclass(frozen=True, slots=True)
class DeviceRegistration:
    device_id: UUID
    device_secret: str
    status: str = "active"


@dataclass(frozen=True, slots=True)
class PhoneDecision:
    """A waiting phone approved or declined by the office."""

    phone: MobileDevice
    changed: bool
    """False when the phone was already in that state (active, or declined), so nothing was written again."""


_PHONE_REFUSALS: dict[str, tuple[type[RadaError], str, str]] = {
    "device_unknown": (NotFound, "the phone is not one of the user's", "phone_unknown"),
    "device_not_pending": (
        Conflict,
        "only a phone waiting for approval can be approved or declined",
        "phone_not_pending",
    ),
    "user_disabled": (
        Conflict,
        "the technician is disabled; enable them before approving a phone",
        "technician_disabled",
    ),
}
"""The database names the technicians' phones devices, as it does trackers; the office API says phone, so a refusal
about a phone is never mistaken for one about a tracker."""

_SIGN_IN_REFUSALS = {"pending": "phone_pending", "locked": "phone_locked"}
"""Why a phone that holds its own secret may not sign in: still waiting for the office, or locked for good (declined,
retired when another phone was approved, or a PIN lockout). Anyone else hears only `invalid_device`."""


class Devices:
    def __init__(self, store: IdentityStore):
        self.store = store

    async def register(self, actor: Actor, name: str, platform: str) -> DeviceRegistration:
        if actor.kind not in ("owner_user", "technician"):
            raise Forbidden(code="not_mobile_user")
        device_id, secret = uuid4(), new_token("ds")
        status = await self.store.pin_device_register(
            actor.user_id, actor.session_id, device_id, token_hash(secret), name, platform
        )
        return DeviceRegistration(device_id, secret, status)

    async def lockout(self, device_id: UUID, device_secret: str) -> int:
        if token_kind(device_secret) != "ds":
            return 0
        return await self.store.pin_device_lockout(device_id, token_hash(device_secret))

    async def admit(self, user_id: UUID, device_id: UUID | None, device_secret: str | None) -> None:
        """Lets in only the user's own active phone presenting its own secret. Its own user holding that secret is
        told why not (`phone_pending`, `phone_locked`); anyone else, another user holding it included, gets
        `invalid_device`, so the state of a phone is never told to someone it does not belong to."""
        if device_id is None or not device_secret or token_kind(device_secret) != "ds":
            raise PhoneRefused(code="invalid_device")
        secret_hash = token_hash(device_secret)
        if await self.store.pin_device_verify(user_id, device_id, secret_hash):
            return
        refusal = await self.store.pin_device_refusal(user_id, device_id, secret_hash)
        raise PhoneRefused(code=_SIGN_IN_REFUSALS.get(refusal or "", "invalid_device"))

    async def pending(self, actor: Actor, user_id: UUID | None = None, limit: int = PENDING_PAGE) -> PendingPhones:
        """The technicians' phones waiting for staff approval, oldest first, at most `limit`, or only `user_id`'s."""
        if not actor.can("technicians_view"):
            raise Forbidden(code="permission_denied")
        return await self.store.pin_devices_pending(actor.user_id, user_id, limit)

    async def approve(self, actor: Actor, user_id: UUID, device_id: UUID) -> PhoneDecision:
        """Makes a waiting phone the user's single active one; their other active phone is locked and signed out,
        and any other phone of theirs still waiting is locked too, so it can never later retire this one. Approving
        the active phone again changes nothing. A locked phone stays locked: it was locked by a PIN lockout, a
        decline or approving another phone, and only a fresh registration may bring the person back. A disabled
        technician's phone is refused. The database decides all of this under the technician's device lock, so two
        approvals at once cannot both win."""
        return await self._decide(actor, user_id, device_id, self.store.pin_device_approve)

    async def decline(self, actor: Actor, user_id: UUID, device_id: UUID) -> PhoneDecision:
        """Locks a waiting phone so it can never sign in, leaving the technician's active phone alone. Declining it
        again changes nothing; the active phone cannot be declined (approving another phone retires it)."""
        return await self._decide(actor, user_id, device_id, self.store.pin_device_decline)

    async def _decide(
        self, actor: Actor, user_id: UUID, device_id: UUID, decide: Callable[[UUID, UUID, UUID], Awaitable[bool]]
    ) -> PhoneDecision:
        if not actor.can("technicians_edit"):
            raise Forbidden(code="permission_denied")
        try:
            changed = await decide(actor.user_id, user_id, device_id)
        except (NotFound, Conflict) as e:
            if e.code not in _PHONE_REFUSALS:
                raise
            kind, message, code = _PHONE_REFUSALS[e.code]
            raise kind(message, code) from e
        return PhoneDecision(await self._phone(actor, user_id, device_id), changed)

    async def _phone(self, actor: Actor, user_id: UUID, device_id: UUID) -> MobileDevice:
        for d in await self.store.pin_devices_list(actor.user_id, user_id):
            if d.device_id == device_id:
                return d
        raise NotFound("the phone is not one of the user's", "phone_unknown")
