from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_rows, jsonb
from rada.tenancy.models import Member, MemberRole, Tenant, TenantFilter, TenantKind, TenantStatus, Transfer


class TenancyStore:
    """Fleets, their teams and ownership transfers (`rada_api`). The procedures check every permission: staff
    `customers_view` or `customers_edit` for the staff panel, `fleet_view`, `team_manage` or `ownership_transfer`
    for members. Invites and support access carry secrets or step-up, so they live with identity."""

    def __init__(self, db: Db):
        self.db = db

    async def tenant_create(self, actor: UUID, kind: TenantKind, name: str, owner: UUID) -> Tenant:
        """Staff onboard a fleet for an existing owner user; the owner's membership comes with it."""
        return from_row(Tenant, await self.db.call_one("tenancy.tenant_create", actor, kind, name, owner))

    async def tenant_get(self, actor: UUID, tenant: UUID) -> Tenant:
        return from_row(Tenant, await self.db.call_one("tenancy.tenant_get", actor, tenant))

    async def tenants_list(self, actor: UUID, filter: TenantFilter | None = None) -> list[Tenant]:
        """Newest first."""
        return from_rows(Tenant, await self.db.call("tenancy.tenants_list", actor, jsonb(filter)))

    async def tenants_count(self, actor: UUID, filter: TenantFilter | None = None) -> int:
        """How many tenants the filter reaches, across all pages."""
        return await self.db.call_value("tenancy.tenants_count", actor, jsonb(filter))

    async def tenant_set_status(self, actor: UUID, tenant: UUID, status: TenantStatus) -> None:
        """Members keep their rows; every tenant procedure refuses a fleet that is not active."""
        await self.db.call_value("tenancy.tenant_set_status", actor, tenant, status)

    async def customer_update(
        self, actor: UUID, tenant: UUID, name: str, owner_name: str, owner_email: str | None
    ) -> Tenant:
        """Staff edit the fleet name and the owner's name and email; the owner's phone is never touched."""
        return from_row(
            Tenant, await self.db.call_one("tenancy.customer_update", actor, tenant, name, owner_name, owner_email)
        )

    async def members_list(self, actor: UUID, tenant: UUID) -> list[Member]:
        """The active members, owner first."""
        return from_rows(Member, await self.db.call("tenancy.members_list", actor, tenant))

    async def member_set_role(
        self, actor: UUID, tenant: UUID, user: UUID, role: MemberRole, vehicle_scope: list[str] | None = None
    ) -> None:
        """`vehicle_scope` None means every vehicle; an empty list is refused. The owner changes only by transfer."""
        await self.db.call_value("tenancy.member_set_role", actor, tenant, user, role, vehicle_scope)

    async def vehicle_members_set(self, actor: UUID, tenant: UUID, vehicle: UUID, users: list[UUID]) -> None:
        """Which members one vehicle belongs to, from the vehicle's side. An empty list scopes it to nobody; members
        who see every vehicle (no scope of their own) are left that way, named or not."""
        await self.db.call_value("tenancy.vehicle_members_set", actor, tenant, vehicle, users)

    async def member_remove(self, actor: UUID, tenant: UUID, user: UUID) -> bool:
        """False when the user was not a member (a retry). A user left with no fleet is signed out everywhere."""
        return bool(await self.db.call_value("tenancy.member_remove", actor, tenant, user))

    async def ownership_transfer_start(self, actor: UUID, tenant: UUID, to_user: UUID) -> Transfer:
        """The owner proposes; the target accepts and staff confirm, in either order. The caller asserts step-up."""
        return from_row(Transfer, await self.db.call_one("tenancy.ownership_transfer_start", actor, tenant, to_user))

    async def ownership_transfer_start_by_phone(self, actor: UUID, tenant: UUID, phone: str) -> Transfer:
        """The owner hands the fleet to the holder of a phone number, which is created as an owner user when new.
        The actor is checked as the owner before the phone is resolved. The caller asserts step-up and no cooling."""
        return from_row(
            Transfer, await self.db.call_one("tenancy.ownership_transfer_start_by_phone", actor, tenant, phone)
        )

    async def ownership_transfer_accept(self, actor: UUID, transfer: UUID) -> Transfer:
        """The target accepts; the caller asserts step-up."""
        return from_row(Transfer, await self.db.call_one("tenancy.ownership_transfer_accept", actor, transfer))

    async def ownership_transfer_confirm(self, actor: UUID, transfer: UUID) -> Transfer:
        """Staff confirm the identity check; the caller asserts step-up."""
        return from_row(Transfer, await self.db.call_one("tenancy.ownership_transfer_confirm", actor, transfer))

    async def ownership_transfer_cancel(self, actor: UUID, transfer: UUID) -> bool:
        """The owner, the target or staff; false when it is no longer open (a retry)."""
        return bool(await self.db.call_value("tenancy.ownership_transfer_cancel", actor, transfer))

    async def ownership_transfers_list(self, actor: UUID, tenant: UUID) -> list[Transfer]:
        """Newest first."""
        return from_rows(Transfer, await self.db.call("tenancy.ownership_transfers_list", actor, tenant))

    async def ownership_transfers_for_me(self, actor: UUID) -> list[Transfer]:
        """The open, unexpired transfers addressed to the actor, newest first. Works before they are a member."""
        return from_rows(Transfer, await self.db.call("tenancy.ownership_transfers_for_me", actor))
