from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

TenantKind = Literal["sacco", "group", "owner"]
TenantStatus = Literal["active", "suspended", "closed"]
MemberRole = Literal["manager", "viewer", "member"]
TransferStatus = Literal["started", "accepted", "confirmed", "completed", "cancelled"]


@dataclass(frozen=True, slots=True)
class Tenant:
    """`name` is the fleet's own name, which for a sacco is its number; `owner_name` is the person who owns it, read
    through the active owner membership. All three owner fields are None for a fleet with no active owner."""

    id: UUID
    kind: TenantKind
    name: str
    status: TenantStatus
    owner_user_id: UUID | None
    created_at: datetime
    owner_name: str | None = None
    owner_phone: str | None = None


@dataclass(frozen=True, slots=True)
class TenantFilter:
    """Staff listing: `q` is any part of the name, any case; `limit` 1 to 500, 100 when unset; `offset` skips rows."""

    kind: TenantKind | None = None
    status: TenantStatus | None = None
    q: str | None = None
    limit: int | None = None
    offset: int | None = None


@dataclass(frozen=True, slots=True)
class Member:
    """`role` is `owner` for the owner; `vehicle_scope` null means every vehicle."""

    tenant_id: UUID
    user_id: UUID
    role: Literal["owner"] | MemberRole
    vehicle_scope: list[str] | None
    name: str | None
    phone: str | None
    since: datetime


@dataclass(frozen=True, slots=True)
class Transfer:
    """The phones are returned in full; the API hides a phone the viewer may not see (see `TransferOut.of`)."""

    id: UUID
    tenant_id: UUID
    from_user: UUID
    to_user: UUID
    status: TransferStatus
    started_at: datetime
    accepted_at: datetime | None
    confirmed_by: UUID | None
    confirmed_at: datetime | None
    completed_at: datetime | None
    expires_at: datetime
    expired: bool
    fleet_name: str
    from_name: str | None
    from_phone: str | None
    to_name: str | None
    to_phone: str | None
