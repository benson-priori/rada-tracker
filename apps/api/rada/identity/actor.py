from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal
from uuid import UUID

from rada.core.errors import Forbidden
from rada.identity import policy

Kind = Literal["owner_user", "technician", "staff", "support_grant", "super_admin"]
KINDS: tuple[str, ...] = ("owner_user", "technician", "staff", "support_grant", "super_admin")
_ACTING_KINDS: tuple[str, ...] = ("support_grant", "super_admin")

_PLATE_SPACES = re.compile(r"\s+")


def normalise_plate(plate: str) -> str:
    return _PLATE_SPACES.sub(" ", plate.strip().upper())


@dataclass(frozen=True, slots=True)
class Membership:
    tenant_id: UUID
    role: str
    vehicle_scope: frozenset[str] | None = None

    def __post_init__(self) -> None:
        if self.role not in policy.TENANT_ROLES:
            raise ValueError(f"unknown tenant role: {self.role}")
        if self.vehicle_scope is not None:
            object.__setattr__(self, "vehicle_scope", frozenset(normalise_plate(p) for p in self.vehicle_scope))


@dataclass(frozen=True, slots=True)
class Actor:
    user_id: UUID
    kind: Kind
    session_id: UUID
    tenant_id: UUID | None = None
    role: str | None = None
    vehicle_scope: frozenset[str] | None = None
    memberships: tuple[Membership, ...] = ()
    stepped_up_until: datetime | None = None
    cooling_until: datetime | None = None
    grant_id: UUID | None = None
    device_id: UUID | None = None
    kinds: tuple[str, ...] = ()
    granted: frozenset[str] | None = None

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown actor kind: {self.kind}")
        if self.kind == "support_grant":
            if self.grant_id is None or self.tenant_id is None:
                raise ValueError("a support_grant actor needs grant_id and tenant_id")
        elif self.kind == "super_admin":
            if self.tenant_id is None or self.grant_id is not None:
                raise ValueError("a super_admin actor needs the tenant it acts in and no grant_id")
            object.__setattr__(self, "granted", policy.TENANT_PERMISSIONS)
            object.__setattr__(self, "vehicle_scope", None)
        elif self.in_tenant or (self.granted is None and self._legacy_role_checked):
            policy.permissions_for(self.kind, self.role)
        unknown = [k for k in self.kinds if k not in KINDS]
        if unknown:
            raise ValueError(f"unknown actor kind: {unknown[0]}")
        if self.kind not in _ACTING_KINDS and self.kind not in self.kinds:
            object.__setattr__(self, "kinds", (self.kind, *self.kinds))
        if self.kind != "super_admin" and self.granted is not None:
            account_wide = (frozenset(self.granted) & policy.PERMISSIONS) - policy.TENANT_PERMISSIONS
            object.__setattr__(self, "granted", account_wide)
        if self.vehicle_scope is not None:
            object.__setattr__(self, "vehicle_scope", frozenset(normalise_plate(p) for p in self.vehicle_scope))

    @property
    def _legacy_role_checked(self) -> bool:
        return self.kind in ("staff", "technician") or self.role is not None

    @property
    def in_tenant(self) -> bool:
        return self.kind == "owner_user" and self.role is not None

    @property
    def permissions(self) -> frozenset[str]:
        """What this actor may do now. Inside a tenant, only what its membership role grants there; a support grant
        carries the grant's view rights alone; a staff super acting inside a named tenant carries every tenant
        permission, over every vehicle; otherwise the union granted across all its roles. Tenant rights never come
        from the account-wide set, so no role elsewhere widens them. Anything unlisted is denied."""
        if self.kind == "support_grant":
            return policy.SUPPORT_GRANT
        if self.kind == "super_admin":
            return policy.TENANT_PERMISSIONS
        if self.in_tenant:
            granted = policy.permissions_for("owner_user", self.role)
            return granted - policy.UNSCOPED_ONLY if self.vehicle_scope is not None else granted
        if self.granted is not None:
            return self.granted
        if self.kind == "owner_user" or self.role is None:
            return frozenset()
        return policy.permissions_for(self.kind, self.role)

    def has_kind(self, kind: str) -> bool:
        return kind in self.kinds

    def can(self, permission: str) -> bool:
        if permission not in policy.PERMISSIONS:
            raise ValueError(f"unknown permission: {permission}")
        return permission in self.permissions

    def scoped_to(self, plate: str) -> bool:
        return self.vehicle_scope is None or normalise_plate(plate) in self.vehicle_scope

    def is_stepped_up(self, now: datetime) -> bool:
        return self.stepped_up_until is not None and now < self.stepped_up_until

    def in_cooling(self, now: datetime) -> bool:
        return self.cooling_until is not None and now < self.cooling_until

    def membership_in(self, tenant_id: UUID) -> Membership | None:
        for m in self.memberships:
            if m.tenant_id == tenant_id:
                return m
        return None

    def for_tenant(self, tenant_id: UUID) -> Actor:
        m = self.membership_in(tenant_id)
        if self.kind in _ACTING_KINDS or m is None:
            raise Forbidden(code="tenant_forbidden")
        return replace(self, kind="owner_user", tenant_id=m.tenant_id, role=m.role, vehicle_scope=m.vehicle_scope)
