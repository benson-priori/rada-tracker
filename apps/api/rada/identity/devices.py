from dataclasses import dataclass
from uuid import UUID, uuid4

from rada.core.errors import Forbidden
from rada.identity.actor import Actor
from rada.identity.store import IdentityStore
from rada.identity.tokens import new_token, token_hash, token_kind


@dataclass(frozen=True, slots=True)
class DeviceRegistration:
    device_id: UUID
    device_secret: str
    status: str = "active"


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

    async def verify(self, device_id: UUID, device_secret: str | None) -> bool:
        if not device_secret or token_kind(device_secret) != "ds":
            return False
        return await self.store.pin_device_verify(device_id, token_hash(device_secret))

    async def approve(self, actor: Actor, user_id: UUID, device_id: UUID) -> None:
        if not actor.can("technicians_edit"):
            raise Forbidden(code="permission_denied")
        await self.store.pin_device_approve(actor.user_id, user_id, device_id)
