from datetime import timedelta
from uuid import UUID

from rada.core.errors import Forbidden
from rada.identity.actor import Actor
from rada.identity.ports import Clock
from rada.identity.store import IdentityStore, SupportGrant

GRANT_HOURS = 24


class Support:
    def __init__(self, store: IdentityStore, clock: Clock):
        self.store = store
        self.clock = clock

    async def create(self, actor: Actor) -> SupportGrant:
        if actor.tenant_id is None or not actor.can("support_grant"):
            raise Forbidden(code="permission_denied")
        until = self.clock.now() + timedelta(hours=GRANT_HOURS)
        return await self.store.support_grant_create(actor.user_id, actor.tenant_id, until)

    async def end(self, actor: Actor) -> bool:
        if actor.tenant_id is None or not actor.can("support_grant"):
            raise Forbidden(code="permission_denied")
        return await self.store.support_grant_end(actor.user_id, actor.tenant_id)

    async def active_for(self, staff_user_id: UUID, tenant_id: UUID) -> SupportGrant | None:
        return await self.store.support_grant_active(staff_user_id, tenant_id)

    async def record_view(self, grant_id: UUID, staff_user_id: UUID, what: str) -> None:
        await self.store.support_view_record(grant_id, staff_user_id, what)
