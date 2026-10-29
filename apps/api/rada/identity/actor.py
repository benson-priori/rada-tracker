from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal
from uuid import UUID

from rada.core.errors import Forbidden
from rada.identity import policy

Kind = Literal["owner_user", "technician", "staff", "support_grant"]
KINDS: tuple[str, ...] = ("owner_user", "technician", "staff", "support_grant")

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

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown actor kind: {self.kind}")
        if self.kind == "support_grant":
            if self.grant_id is None or self.tenant_id is None:
                raise ValueError("a support_grant actor needs grant_id and tenant_id")
        elif self.kind in ("staff", "technician") or self.role is not None:
            policy.permissions_for(self.kind, self.role)
        if self.vehicle_scope is not None:
            object.__setattr__(self, "vehicle_scope", frozenset(normalise_plate(p) for p in self.vehicle_scope))

    @property
    def permissions(self) -> frozenset[str]:
        if self.kind == "owner_user" and self.role is None:
            return frozenset()
        granted = policy.permissions_for(self.kind, self.role)
        return granted - policy.UNSCOPED_ONLY if self.vehicle_scope is not None else granted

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
        if self.kind != "owner_user":
            raise Forbidden(code="tenant_forbidden")
        m = self.membership_in(tenant_id)
        if m is None:
            raise Forbidden(code="tenant_forbidden")
        return replace(self, tenant_id=m.tenant_id, role=m.role, vehicle_scope=m.vehicle_scope)
