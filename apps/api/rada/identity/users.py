from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_rows, jsonb
from rada.identity.roles import kinds_from

UserKind = Literal["owner_user", "technician", "staff"]
UserStatus = Literal["active", "disabled"]


@dataclass(frozen=True, slots=True)
class User:
    """A user as staff or the user itself see it; never a hash, secret or counter. `role` is the staff or technician
    role, None for an owner user. `cooling_until` ends the 24 hours after a phone change or a new PIN device."""

    id: UUID
    kind: UserKind
    phone: str | None
    email: str | None
    name: str
    role: str | None
    status: UserStatus
    cooling_until: datetime | None
    has_password: bool
    has_totp: bool
    created_at: datetime
    roles: list[Any] = field(default_factory=list)

    @property
    def kinds(self) -> tuple[str, ...]:
        """Every kind the user holds, `kind` (the legacy single value) first."""
        return kinds_from(self.roles, self.kind)


@dataclass(frozen=True, slots=True)
class UserFilter:
    """Staff listing: `q` is any part of the phone, email or name, any case, up to 120 characters; `limit` 1 to 500,
    100 when unset; `offset` skips rows."""

    kind: UserKind | None = None
    status: UserStatus | None = None
    q: str | None = None
    limit: int | None = None
    offset: int | None = None


class IdentityUsers:
    """Staff onboarding of users (`rada_api`). The procedures check every permission: `customers_edit` for an owner
    user, `technicians_edit` for a technician, `staff_manage` for staff, and `customers_view` to read. Staff step-up
    is the route's job."""

    def __init__(self, db: Db):
        self.db = db

    async def user_create(
        self, actor: UUID, kind: UserKind, phone: str | None, email: str | None, name: str, role: str | None
    ) -> UUID:
        """`phone` is required unless staff, `email` for staff; `role` is None for an owner user, `in_house` or
        `contractor` for a technician, `super`, `ops`, `finance` or `support` for staff. A new staff user cannot
        request or approve money for its first 72 hours."""
        return await self.db.call_value("identity.user_create", actor, kind, phone, email, name, role)

    async def user_get(self, actor: UUID, user: UUID) -> User:
        """The user itself, or staff with `customers_view`."""
        return from_row(User, await self.db.call_one("identity.user_get", actor, user))

    async def users_list(self, actor: UUID, filter: UserFilter | None = None) -> list[User]:
        """Newest first."""
        return from_rows(User, await self.db.call("identity.users_list", actor, jsonb(filter)))

    async def users_count(self, actor: UUID, filter: UserFilter | None = None) -> int:
        """How many users the filter reaches, across all pages. Audited like the list."""
        return await self.db.call_value("identity.users_count", actor, jsonb(filter))

    async def staff_phone_set(self, actor: UUID, user: UUID, phone: str) -> None:
        """`staff_manage` only: the phone a staff user's security alerts reach, +254 and held by no other user. Setting
        one raises the security alert staff_trust_reset and replacing one also restarts the user's 72 hours; the same
        phone again changes nothing. Audited without the number."""
        await self.db.call_value("identity.staff_phone_set", actor, user, phone)

    async def staff_role_set(self, actor: UUID, user: UUID, role: str) -> None:
        """`staff_manage` only: super, ops, finance or support. Any number of supers, never none active; a change
        either way restarts the user's 72 hours."""
        await self.db.call_value("identity.staff_role_set", actor, user, role)

    async def user_role_grant(self, actor: UUID, user: UUID, kind: UserKind, role: str | None) -> None:
        """Give an active user one more kind, so one person with one email can use the office, the owner app and the
        fundi app. Needs `customers_edit` for owner_user, `technicians_edit` for technician, `staff_manage` for staff.
        An owner or technician kind needs a phone on the account, staff an email. Granting staff starts its 72 hours
        now. Changing a held staff role is `staff_role_set`."""
        await self.db.call_value("identity.user_role_grant", actor, user, kind, role)

    async def user_set_status(self, actor: UUID, user: UUID, status: UserStatus) -> None:
        """Disabling signs the user out everywhere and drops its grants and pending logins; staff cannot disable
        themselves. Re-activating a staff user restarts its 72 hours. An unknown user is answered before the
        permission check, so any staff member can learn whether a user id exists."""
        await self.db.call_value("identity.user_set_status", actor, user, status)
