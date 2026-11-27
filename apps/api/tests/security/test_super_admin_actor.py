"""The super_admin actor kind: a staff super acting inside one named tenant. It carries every tenant permission
over every vehicle, it never comes from a support grant, and step-up still gates everything in policy.STEP_UP."""

from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from rada.api.security.deps import requires, requires_no_cooling, requires_step_up
from rada.core.errors import Forbidden, StepUpRequired
from rada.identity import policy
from rada.identity.actor import Actor, Membership
from rada.identity.testing import FakeClock


def make_super(**overrides) -> Actor:
    fields = {"user_id": uuid4(), "kind": "super_admin", "session_id": uuid4(), "tenant_id": uuid4()}
    fields.update(overrides)
    return Actor(**fields)


def request_with(clock: FakeClock) -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(security=SimpleNamespace(clock=clock))))


def test_a_super_admin_actor_needs_the_tenant_it_acts_in():
    with pytest.raises(ValueError):
        Actor(user_id=uuid4(), kind="super_admin", session_id=uuid4())


def test_a_super_admin_actor_never_carries_a_grant():
    with pytest.raises(ValueError):
        make_super(grant_id=uuid4())


def test_a_super_admin_holds_every_tenant_permission_and_no_more():
    a = make_super()
    assert a.permissions == policy.TENANT_PERMISSIONS
    assert a.granted == policy.TENANT_PERMISSIONS
    assert a.can("cash_record") and a.can("team_manage") and a.can("ownership_transfer")
    assert not a.can("audit_view_all") and not a.can("inventory_view") and not a.can("jobs_execute")


def test_a_super_admin_reaches_every_vehicle():
    a = make_super(vehicle_scope=frozenset({"KDA 001A"}))
    assert a.vehicle_scope is None
    assert a.scoped_to("KDK 412B") and a.scoped_to("KDA 001A")
    assert a.can("payments_assign") and a.can("zones_edit")


def test_a_super_admin_does_not_claim_the_kind_as_an_account_role():
    a = make_super()
    assert not a.has_kind("super_admin") and not a.has_kind("owner_user") and not a.in_tenant


def test_the_tenant_is_never_taken_from_the_session():
    tenant, other = uuid4(), uuid4()
    a = make_super(tenant_id=tenant, memberships=(Membership(other, "owner"),))
    with pytest.raises(Forbidden) as e:
        a.for_tenant(other)
    assert e.value.code == "tenant_forbidden"
    assert a.tenant_id == tenant


async def test_step_up_is_still_required_under_super_power():
    clock = FakeClock()
    a = make_super()
    stepped = ["team_manage", "payment_target_edit", "ownership_transfer", "billing_manage", "phone_change"]
    assert set(stepped) <= a.permissions & policy.STEP_UP
    for permission in stepped:
        assert await requires(permission)(a) is a
    assert not a.is_stepped_up(clock.now())
    with pytest.raises(StepUpRequired):
        await requires_step_up(request_with(clock), a)
    up = make_super(stepped_up_until=clock.now() + timedelta(minutes=5))
    assert await requires_step_up(request_with(clock), up) is up


async def test_cooling_still_applies_under_super_power():
    clock = FakeClock()
    a = make_super(cooling_until=clock.now() + timedelta(hours=1))
    assert a.permissions >= policy.COOLING
    assert a.in_cooling(clock.now())
    with pytest.raises(Forbidden) as e:
        await requires_no_cooling(request_with(clock), a)
    assert e.value.code == "cooling_period"
    assert await requires_no_cooling(request_with(clock), make_super()) is not None
