"""Fleets, teams and ownership transfers against the published SQL surface, offline."""

from uuid import uuid4

from rada.tenancy.models import Member, Tenant, TenantFilter, Transfer
from rada.tenancy.store import TenancyStore
from tests.contract import RecordingDb, assert_matches_type, grants

ACTOR = uuid4()
TENANT = uuid4()
USER = uuid4()
TRANSFER = uuid4()
VEHICLE = uuid4()
WITH_IDENTITY = {
    "tenancy.support_grant_create",
    "tenancy.support_grant_end",
    "tenancy.support_grant_active",
    "tenancy.support_view_record",
    "tenancy.invite_create",
    "tenancy.invite_accept",
    "tenancy.invite_revoke",
    "tenancy.invites_list",
}


async def test_every_call_is_on_the_contract_and_every_other_tenancy_procedure_is_wrapped():
    db = RecordingDb("rada_api")
    s = TenancyStore(db)
    await s.tenant_create(ACTOR, "sacco", "Kenda Sacco", USER)
    await s.tenant_get(ACTOR, TENANT)
    await s.tenants_list(ACTOR, TenantFilter(status="active", q="ken", limit=50))
    await s.tenants_list(ACTOR)
    await s.tenants_count(ACTOR, TenantFilter(status="active", q="ken"))
    await s.tenant_set_status(ACTOR, TENANT, "suspended")
    await s.customer_update(ACTOR, TENANT, "Kenda", "Wanjiru", None)
    await s.members_list(ACTOR, TENANT)
    await s.member_set_role(ACTOR, TENANT, USER, "manager", ["KDA 123A"])
    await s.member_set_role(ACTOR, TENANT, USER, "viewer")
    await s.member_remove(ACTOR, TENANT, USER)
    await s.vehicle_members_set(ACTOR, TENANT, VEHICLE, [USER])
    await s.vehicle_members_set(ACTOR, TENANT, VEHICLE, [])
    await s.ownership_transfer_start(ACTOR, TENANT, USER)
    await s.ownership_transfer_start_by_phone(ACTOR, TENANT, "+254700000000")
    await s.ownership_transfer_accept(USER, TRANSFER)
    await s.ownership_transfer_confirm(ACTOR, TRANSFER)
    await s.ownership_transfer_cancel(ACTOR, TRANSFER)
    await s.ownership_transfers_list(ACTOR, TENANT)
    await s.ownership_transfers_for_me(USER)
    granted = {fn for (fn, _), roles in grants().items() if fn.startswith("tenancy.") and "rada_api" in roles}
    assert {fn for fn, _ in db.calls} == granted - WITH_IDENTITY


def test_the_models_match_the_published_shapes():
    assert_matches_type(Tenant, "tenancy.tenant_t")
    assert_matches_type(Member, "tenancy.member_t")
    assert_matches_type(Transfer, "tenancy.transfer_t")
