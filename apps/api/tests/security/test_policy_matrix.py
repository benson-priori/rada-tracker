"""Policy matrix table test. Enforces REVIEW R3.1 and R3.6: every cell of the permission matrix is asserted
explicitly, so a change to policy.py must change this table on purpose."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from rada.core.errors import Forbidden, RadaError
from rada.identity import policy
from rada.identity.actor import Actor, Membership

T = {
    "fleet_view": "owner manager viewer member",
    "payments_view": "owner manager viewer member",
    "devices_view": "owner manager viewer member",
    "export": "owner manager viewer member",
    "audit_view_own": "owner manager viewer member",
    "phone_change": "owner manager viewer member",
    "alerts_manage": "owner manager member",
    "vehicles_edit": "owner manager",
    "zones_edit": "owner manager",
    "cash_record": "owner manager",
    "payments_assign": "owner manager",
    "commands_send": "owner manager",
    "payment_target_edit": "owner",
    "team_manage": "owner",
    "billing_manage": "owner",
    "support_grant": "owner",
    "ownership_transfer": "owner",
    "audit_view": "owner",
}

S = {
    "overview": "super ops finance support",
    "customers_view": "super ops finance support",
    "customers_edit": "super ops",
    "password_change": "super ops finance support",
    "packages_view": "super ops finance",
    "inventory_view": "super ops support",
    "technicians_view": "super ops support",
    "fleet_view_granted": "super ops support",
    "inventory_edit": "super ops",
    "technicians_edit": "super ops",
    "customer_package_edit": "super finance",
    "customer_billing_edit": "super finance",
    "packages_edit": "super",
    "staff_manage": "super",
    "audit_view_all": "super",
    "platform_settings": "super ops",
    "legacy_import": "super",
    "stage_catalogue": "super ops",
    "engine_thresholds": "super",
    "vehicle_reassign": "super",
}

TECH = {"jobs_mine": "in_house contractor", "jobs_execute": "in_house contractor"}


def cells(table, roles):
    for perm, allowed in table.items():
        allowed_roles = set(allowed.split())
        for role in roles:
            yield perm, role, role in allowed_roles


@pytest.mark.parametrize("perm,role,expected", list(cells(T, policy.TENANT_ROLES)))
def test_tenant_cell(perm, role, expected):
    assert (perm in policy.permissions_for("owner_user", role)) is expected


@pytest.mark.parametrize("perm,role,expected", list(cells(S, policy.STAFF_ROLES)))
def test_staff_cell(perm, role, expected):
    assert (perm in policy.permissions_for("staff", role)) is expected


@pytest.mark.parametrize("perm,role,expected", list(cells(TECH, policy.TECHNICIAN_ROLES)))
def test_technician_cell(perm, role, expected):
    assert (perm in policy.permissions_for("technician", role)) is expected


def test_tables_cover_every_permission_exactly_once():
    assert set(T) == policy.TENANT_PERMISSIONS
    assert set(S) == policy.STAFF_PERMISSIONS
    assert set(TECH) == policy.TECHNICIAN_PERMISSIONS
    assert set(T) | set(S) | set(TECH) == policy.PERMISSIONS
    assert not (set(T) & set(S)), "a permission name must mean one thing: no overlap between tenant and staff"


def test_role_hierarchies():
    tr = policy.TENANT_ROLES
    assert tr["viewer"] < tr["manager"] < tr["owner"]
    assert tr["member"] < tr["manager"]
    sr = policy.STAFF_ROLES
    for role in ("ops", "finance", "support"):
        assert sr[role] < sr["super"]


def test_support_grant_is_read_only():
    assert {"fleet_view", "payments_view", "devices_view"} == policy.SUPPORT_GRANT
    assert policy.permissions_for("support_grant", None) == policy.SUPPORT_GRANT
    assert not policy.SUPPORT_GRANT & policy.STEP_UP


def test_step_up_and_cooling_sets():
    assert policy.STEP_UP <= policy.PERMISSIONS
    assert policy.COOLING <= policy.STEP_UP
    assert {"payment_target_edit", "ownership_transfer"} == policy.COOLING
    money_people_access = {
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
    assert money_people_access == policy.STEP_UP


def test_unknown_pairs_raise():
    with pytest.raises(ValueError):
        policy.permissions_for("owner_user", "admin")
    with pytest.raises(ValueError):
        policy.permissions_for("ghost", "owner")
    with pytest.raises(ValueError):
        policy.permissions_for("staff", None)


def test_super_admin_cap():
    assert policy.MAX_SUPER_ADMINS == 2
    assert policy.can_add_super_admin(0) and policy.can_add_super_admin(1)
    assert not policy.can_add_super_admin(2) and not policy.can_add_super_admin(5)


def test_seed_rows_match_matrix():
    rows = policy.seed_rows()
    assert len(rows) == len(set(rows))
    for kind, roles in (
        ("owner_user", policy.TENANT_ROLES),
        ("staff", policy.STAFF_ROLES),
        ("technician", policy.TECHNICIAN_ROLES),
    ):
        for role, perms in roles.items():
            assert {p for k, r, p in rows if (k, r) == (kind, role)} == perms


def _now():
    return datetime(2026, 10, 16, 9, 0, tzinfo=UTC)


def test_actor_can_uses_the_matrix_and_rejects_typos():
    tenant = uuid4()
    a = Actor(
        user_id=uuid4(),
        kind="owner_user",
        session_id=uuid4(),
        tenant_id=tenant,
        role="viewer",
        memberships=(Membership(tenant, "viewer"),),
    )
    assert a.can("fleet_view") and not a.can("vehicles_edit")
    with pytest.raises(ValueError):
        a.can("fleet_vew")


def test_actor_without_active_tenant_has_no_tenant_permissions():
    a = Actor(user_id=uuid4(), kind="owner_user", session_id=uuid4())
    assert a.permissions == frozenset()
    assert not a.can("fleet_view")


def test_member_scope_normalises_plates():
    tenant = uuid4()
    a = Actor(
        user_id=uuid4(),
        kind="owner_user",
        session_id=uuid4(),
        tenant_id=tenant,
        role="member",
        vehicle_scope=frozenset({"kdk  412b"}),
    )
    assert a.scoped_to("KDK 412B") and a.scoped_to(" kdk 412b ")
    assert not a.scoped_to("KDN 630C")
    owner = Actor(user_id=uuid4(), kind="owner_user", session_id=uuid4(), tenant_id=tenant, role="owner")
    assert owner.scoped_to("anything")


def test_a_vehicle_scoped_manager_cannot_reach_unmatched_money():
    """User decision 2026-10-23 (S2): only owners and managers with no vehicle scope see and assign unmatched
    payments. The scope is a membership attribute, so the role matrix is unchanged and the actor drops the
    permission; `payments.unmatched_list` and `assign_unmatched` refuse the same actor in SQL. Enforces R3.4."""
    tenant = uuid4()

    def manager(scope):
        return Actor(
            user_id=uuid4(),
            kind="owner_user",
            session_id=uuid4(),
            tenant_id=tenant,
            role="manager",
            vehicle_scope=scope,
        )

    assert manager(None).can("payments_assign")
    for scope in (frozenset({"KDK 412B"}), frozenset()):
        scoped = manager(scope)
        assert not scoped.can("payments_assign"), scope
        assert scoped.can("payments_view") and scoped.can("cash_record"), "only the unscoped-only permission drops"
    assert policy.UNSCOPED_ONLY <= policy.PERMISSIONS
    holders = {role for role, perms in policy.TENANT_ROLES.items() if "payments_assign" in perms}
    assert holders == {"owner", "manager"}, "a conductor (member) or viewer never reaches unmatched money"


def test_a_vehicle_scoped_manager_cannot_redraw_the_fleets_zones():
    """Sprint Z review of the zone routes (2026-10-30): zones are fleet-wide geometry that every trip is recognised
    under, so a manager limited to some vehicles reads them but never edits or publishes them."""
    tenant = uuid4()

    def manager(scope):
        return Actor(
            user_id=uuid4(),
            kind="owner_user",
            session_id=uuid4(),
            tenant_id=tenant,
            role="manager",
            vehicle_scope=scope,
        )

    assert manager(None).can("zones_edit")
    for scope in (frozenset({"KDK 412B"}), frozenset()):
        scoped = manager(scope)
        assert not scoped.can("zones_edit"), scope
        assert scoped.can("fleet_view"), "the published zones stay readable"


def test_step_up_and_cooling_predicates():
    now = _now()
    a = Actor(
        user_id=uuid4(),
        kind="staff",
        session_id=uuid4(),
        role="ops",
        stepped_up_until=now + timedelta(minutes=1),
        cooling_until=now + timedelta(hours=1),
    )
    assert a.is_stepped_up(now) and not a.is_stepped_up(now + timedelta(minutes=2))
    assert a.in_cooling(now) and not a.in_cooling(now + timedelta(hours=2))
    b = Actor(user_id=uuid4(), kind="staff", session_id=uuid4(), role="ops")
    assert not b.is_stepped_up(now) and not b.in_cooling(now)


def test_for_tenant_only_follows_memberships():
    t1, t2, t3 = uuid4(), uuid4(), uuid4()
    a = Actor(
        user_id=uuid4(),
        kind="owner_user",
        session_id=uuid4(),
        memberships=(Membership(t1, "owner"), Membership(t2, "member", frozenset({"KDK 412B"}))),
    )
    in_t2 = a.for_tenant(t2)
    assert in_t2.tenant_id == t2 and in_t2.role == "member" and in_t2.vehicle_scope == {"KDK 412B"}
    assert a.for_tenant(t1).can("team_manage") and not in_t2.can("team_manage")
    with pytest.raises(Forbidden) as e:
        a.for_tenant(t3)
    assert e.value.code == "tenant_forbidden"
    staff = Actor(user_id=uuid4(), kind="staff", session_id=uuid4(), role="super")
    with pytest.raises(Forbidden):
        staff.for_tenant(t1)


def test_support_grant_actor_needs_grant_and_tenant():
    with pytest.raises(ValueError):
        Actor(user_id=uuid4(), kind="support_grant", session_id=uuid4(), tenant_id=uuid4())
    g = Actor(user_id=uuid4(), kind="support_grant", session_id=uuid4(), tenant_id=uuid4(), grant_id=uuid4())
    assert (
        g.can("fleet_view") and not g.can("cash_record") and not g.can("audit_view_all") and not g.can("inventory_view")
    )


def test_invalid_kind_or_role_rejected():
    with pytest.raises(ValueError):
        Actor(user_id=uuid4(), kind="root", session_id=uuid4())
    with pytest.raises(ValueError):
        Actor(user_id=uuid4(), kind="staff", session_id=uuid4(), role="owner")
    with pytest.raises(ValueError):
        Membership(uuid4(), "admin")


async def test_the_database_seed_matches_policy_exactly(api_db):
    """The contract test between rada.identity.policy and identity.permission_matrix: the application and the
    database must agree on every cell, or a route gate and its procedure disagree. Enforces REVIEW R3.6."""
    try:
        rows = await api_db.call("identity.list_role_permissions")
    except RadaError as e:
        if "does not exist" in str(e) or "permission denied" in str(e):
            pytest.skip("identity.list_role_permissions not published yet")
        raise
    seeded = {(r["kind"], r["role"], r["permission"]) for r in rows}
    mine = set(policy.seed_rows())
    assert len(seeded) == 94, f"expected 94 seeded cells, got {len(seeded)}"
    assert sorted(mine - seeded) == [], "cells the application grants but the database does not seed"
    assert sorted(seeded - mine) == [], "cells the database seeds but the application does not grant"
