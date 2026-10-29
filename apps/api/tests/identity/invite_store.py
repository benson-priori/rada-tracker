"""An in-memory `InviteStore` that answers as the `tenancy.invite_*` procedures do, codes included."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from rada.core.errors import Conflict, Forbidden, Invalid, NotFound
from rada.identity.actor import Membership
from rada.identity.store import Invite, InviteNames
from tests.identity.conftest import PHONE

HASH_CHARS = frozenset("0123456789abcdef")


@dataclass
class _Open:
    invite: Invite
    token_hash: str
    accepted_at: datetime | None = None
    revoked_at: datetime | None = None


class MemoryInviteStore:
    def __init__(self, clock, tenant: UUID, owner: UUID):
        self.clock = clock
        self.tenant = tenant
        self.tenant_status = "active"
        self.names = InviteNames("Test Owner", "Kamau Transport")
        self.phones: dict[UUID, str] = {owner: PHONE}
        self.members: dict[UUID, Membership] = {owner: Membership(tenant, "owner")}
        self.rows: dict[UUID, _Open] = {}

    def add_user(self, phone: str) -> UUID:
        user = uuid4()
        self.phones[user] = phone
        return user

    def _owner_of(self, actor: UUID, tenant: UUID) -> None:
        m = self.members.get(actor)
        if m is None or m.tenant_id != tenant:
            raise Forbidden(code="not_a_member")
        if m.role != "owner":
            raise Forbidden(code="permission_denied")

    async def invite_create(self, actor, tenant, phone, role, vehicle_scope, token_hash) -> Invite:
        self._owner_of(actor, tenant)
        if role not in ("manager", "viewer", "member"):
            raise Invalid(code="role_invalid")
        if len(token_hash) != 64 or not set(token_hash) <= HASH_CHARS:
            raise Invalid(code="hash_invalid")
        if any(p == phone and u in self.members for u, p in self.phones.items()):
            raise Conflict(code="already_member")
        for row in self.rows.values():
            if row.invite.phone == phone and row.accepted_at is None and row.revoked_at is None:
                row.revoked_at = self.clock.now()
        now = self.clock.now()
        invite = Invite(uuid4(), tenant, phone, role, vehicle_scope, actor, now + timedelta(hours=72), now)
        self.rows[invite.id] = _Open(invite, token_hash)
        return invite

    async def invite_accept(self, actor, token_hash) -> Membership:
        if actor not in self.phones:
            raise Forbidden(code="permission_denied")
        if len(token_hash) != 64 or not set(token_hash) <= HASH_CHARS:
            raise Invalid(code="hash_invalid")
        row = next((r for r in self.rows.values() if r.token_hash == token_hash), None)
        if row is None or row.accepted_at or row.revoked_at or row.invite.expires_at <= self.clock.now():
            raise NotFound(code="invite_not_found")
        if self.phones[actor] != row.invite.phone:
            raise Forbidden(code="invite_phone_mismatch")
        if self.tenant_status != "active":
            raise Forbidden(code="tenant_inactive")
        scope = row.invite.vehicle_scope
        self.members[actor] = Membership(self.tenant, row.invite.role, frozenset(scope) if scope else None)
        row.accepted_at = self.clock.now()
        return self.members[actor]

    async def invite_revoke(self, actor, tenant, invite) -> bool:
        self._owner_of(actor, tenant)
        row = self.rows.get(invite)
        if row is None or row.invite.tenant_id != tenant or row.accepted_at or row.revoked_at:
            return False
        row.revoked_at = self.clock.now()
        return True

    async def invites_list(self, actor, tenant) -> list[Invite]:
        self._owner_of(actor, tenant)
        now = self.clock.now()
        open_rows = [
            r.invite
            for r in self.rows.values()
            if r.invite.tenant_id == tenant and not r.accepted_at and not r.revoked_at and r.invite.expires_at > now
        ]
        return sorted(open_rows, key=lambda i: i.created_at, reverse=True)

    async def invite_names(self, actor, tenant) -> InviteNames:
        self._owner_of(actor, tenant)
        return replace(self.names)
