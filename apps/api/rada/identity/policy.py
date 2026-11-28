from collections.abc import Mapping

TENANT_PERMISSIONS = frozenset(
    {
        "fleet_view",
        "payments_view",
        "devices_view",
        "export",
        "alerts_manage",
        "vehicles_edit",
        "zones_edit",
        "cash_record",
        "payments_assign",
        "commands_send",
        "payment_target_edit",
        "team_manage",
        "billing_manage",
        "support_grant",
        "ownership_transfer",
        "audit_view",
        "audit_view_own",
        "phone_change",
    }
)

STAFF_PERMISSIONS = frozenset(
    {
        "overview",
        "customers_view",
        "customers_edit",
        "customer_package_edit",
        "customer_billing_edit",
        "packages_view",
        "packages_edit",
        "inventory_view",
        "inventory_edit",
        "technicians_view",
        "technicians_edit",
        "staff_manage",
        "audit_view_all",
        "fleet_view_granted",
        "password_change",
        "platform_settings",
        "legacy_import",
        "stage_catalogue",
        "engine_thresholds",
        "vehicle_reassign",
    }
)

TECHNICIAN_PERMISSIONS = frozenset({"jobs_mine", "jobs_execute"})

PERMISSIONS = TENANT_PERMISSIONS | STAFF_PERMISSIONS | TECHNICIAN_PERMISSIONS

_TENANT_READ = frozenset({"fleet_view", "payments_view", "devices_view", "export", "audit_view_own", "phone_change"})
_TENANT_RUN = frozenset(
    {"alerts_manage", "vehicles_edit", "zones_edit", "cash_record", "payments_assign", "commands_send"}
)
_TENANT_OWN = frozenset(
    {
        "payment_target_edit",
        "team_manage",
        "billing_manage",
        "support_grant",
        "ownership_transfer",
        "audit_view",
    }
)

TENANT_ROLES: Mapping[str, frozenset[str]] = {
    "owner": _TENANT_READ | _TENANT_RUN | _TENANT_OWN,
    "manager": _TENANT_READ | _TENANT_RUN,
    "viewer": _TENANT_READ,
    "member": _TENANT_READ | {"alerts_manage"},
}

_STAFF_BASE = frozenset({"overview", "customers_view", "password_change"})

STAFF_ROLES: Mapping[str, frozenset[str]] = {
    "super": STAFF_PERMISSIONS,
    "ops": _STAFF_BASE
    | {
        "customers_edit",
        "packages_view",
        "inventory_view",
        "inventory_edit",
        "technicians_view",
        "technicians_edit",
        "fleet_view_granted",
        "platform_settings",
        "stage_catalogue",
    },
    "finance": _STAFF_BASE | {"customer_package_edit", "customer_billing_edit", "packages_view"},
    "support": _STAFF_BASE | {"inventory_view", "technicians_view", "fleet_view_granted"},
}

TECHNICIAN_ROLES: Mapping[str, frozenset[str]] = {
    "in_house": TECHNICIAN_PERMISSIONS,
    "contractor": TECHNICIAN_PERMISSIONS,
}

SUPPORT_GRANT = frozenset({"fleet_view", "payments_view", "devices_view"})

STEP_UP = frozenset(
    {
        "payment_target_edit",
        "team_manage",
        "billing_manage",
        "support_grant",
        "ownership_transfer",
        "phone_change",
        "packages_edit",
        "customer_package_edit",
        "customer_billing_edit",
        "staff_manage",
        "technicians_edit",
        "password_change",
        "platform_settings",
        "engine_thresholds",
        "vehicle_reassign",
    }
)

COOLING = frozenset({"payment_target_edit", "ownership_transfer"})

UNSCOPED_ONLY = frozenset({"payments_assign", "zones_edit"})

MAX_SUPER_ADMINS = 2

_BY_KIND: Mapping[str, Mapping[str, frozenset[str]]] = {
    "owner_user": TENANT_ROLES,
    "staff": STAFF_ROLES,
    "technician": TECHNICIAN_ROLES,
}


def permissions_for(kind: str, role: str | None) -> frozenset[str]:
    if kind == "support_grant":
        return SUPPORT_GRANT
    roles = _BY_KIND.get(kind)
    if roles is None or role not in roles:
        raise ValueError(f"unknown kind or role: {kind}/{role}")
    return roles[role]


def roles_for(kind: str) -> tuple[str, ...]:
    if kind == "support_grant":
        return ()
    return tuple(_BY_KIND[kind])


def can_add_super_admin(current_count: int) -> bool:
    return current_count < MAX_SUPER_ADMINS


def seed_rows() -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for kind, roles in _BY_KIND.items():
        for role, perms in roles.items():
            rows.extend((kind, role, p) for p in sorted(perms))
    rows.extend(("support_grant", "support_grant", p) for p in sorted(SUPPORT_GRANT))
    return rows
