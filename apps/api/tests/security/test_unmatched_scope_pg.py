"""Unmatched money belongs to owners and managers with no vehicle scope (user decision 2026-10-23). A scoped
manager is refused in SQL before any lookup, so the answer says nothing about which payments or trips exist; the
Python side (`policy.UNSCOPED_ONLY`) is pinned in `test_policy_matrix.py`. Enforces R3.4."""

import secrets
from uuid import uuid4

import pytest

from rada.core.errors import Forbidden, Invalid, NotFound
from rada.payments.store import PaymentsStore
from tests.fleet.test_fleet_pg import BOOTSTRAP, digits, owner_and_tenant


async def manager(api_db, owner, tenant, scope):
    phone = f"+2547{digits(8)}"
    user = await api_db.call_value("identity.user_create", BOOTSTRAP, "owner_user", phone, None, "Manager", None)
    token = secrets.token_hex(32)
    await api_db.call_one("tenancy.invite_create", owner, tenant, phone, "manager", scope, token)
    await api_db.call_one("tenancy.invite_accept", user, token)
    return user


@pytest.fixture
async def fleet(api_db):
    owner, tenant = await owner_and_tenant(api_db)
    return PaymentsStore(api_db), owner, tenant


@pytest.mark.parametrize("scope", [[f"KD{digits(3)}A"], [f"KD{digits(3)}B", f"KD{digits(3)}C"]])
async def test_a_scoped_manager_is_refused_the_same_way_whatever_the_payment(api_db, fleet, scope):
    store, owner, tenant = fleet
    scoped = await manager(api_db, owner, tenant, scope)
    with pytest.raises(Forbidden) as listed:
        await store.unmatched_list(scoped, tenant)
    with pytest.raises(Forbidden) as assigned:
        await store.assign_unmatched(scoped, tenant, uuid4(), uuid4(), "conductor confirmed on the phone")
    assert listed.value.code == assigned.value.code == "permission_denied"


@pytest.mark.parametrize("scope", [[], ["  ", ""]])
async def test_an_empty_scope_is_refused_rather_than_read_as_every_vehicle(api_db, fleet, scope):
    store, owner, tenant = fleet
    with pytest.raises(Invalid) as invited:
        await manager(api_db, owner, tenant, scope)
    scoped = await manager(api_db, owner, tenant, [f"KD{digits(3)}D"])
    with pytest.raises(Invalid) as changed:
        await api_db.call("tenancy.member_set_role", owner, tenant, scoped, "manager", scope)
    assert invited.value.code == changed.value.code == "vehicle_scope_empty"
    with pytest.raises(Forbidden):
        await store.unmatched_list(scoped, tenant)


async def test_an_unscoped_manager_and_the_owner_pass_the_gate(api_db, fleet):
    store, owner, tenant = fleet
    unscoped = await manager(api_db, owner, tenant, None)
    for actor in (owner, unscoped):
        assert await store.unmatched_list(actor, tenant) == []
        with pytest.raises(NotFound) as missing:
            await store.assign_unmatched(actor, tenant, uuid4(), uuid4(), "conductor confirmed on the phone")
        assert missing.value.code in {"payment_not_found", "trip_not_found"}
