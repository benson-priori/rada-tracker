"""Mobile device registration, PIN lockout, technician single device, support grants. Enforces REVIEW R2.5,
R3.1 and threat-model delta 8."""

from uuid import uuid4

import pytest

from rada.adapters.totp import port as totp
from rada.core.errors import Forbidden
from rada.identity.actor import Actor
from rada.identity.errors import Unauthenticated
from tests.identity.conftest import IP, STAFF_EMAIL, STAFF_PASSWORD, UA, sign_in


async def staff_login(identity, clock, secret):
    pending = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    return await identity.staff_totp(pending.login_token, totp.totp_code(secret, clock.now()), ip=IP, user_agent=UA)


async def test_pin_lockout_revokes_every_session_of_the_device_without_a_token(identity, sms, clock, store, owner):
    web = await sign_in(identity, sms, trusted=True)
    actor = await identity.actor_for(web.access_token, None)
    reg = await identity.register_device(actor, "phone", "android")
    assert reg.status == "active"
    clock.advance(hours=1)
    m1 = await sign_in(identity, sms, client="mobile", device_id=reg.device_id, device_secret=reg.device_secret)
    assert await identity.pin_lockout(reg.device_id, "rada_ds_" + "n" * 43) == 0
    assert await identity.pin_lockout(uuid4(), reg.device_secret) == 0
    assert await identity.pin_lockout(reg.device_id, reg.device_secret) == 1
    assert await identity.actor_for(m1.access_token, None) is None
    with pytest.raises(Unauthenticated):
        await identity.refresh(m1.refresh_token, ip=IP, user_agent=UA, device_secret=reg.device_secret)
    assert (await identity.refresh(web.refresh_token, ip=IP, user_agent=UA)).kind == "web"
    clock.advance(hours=1)
    with pytest.raises(Unauthenticated):
        await sign_in(identity, sms, client="mobile", device_id=reg.device_id, device_secret=reg.device_secret)


async def test_technician_second_device_is_pending_until_staff_approve(
    identity, sms, store, clock, staff, staff_secret
):
    tech = store.seed_user("technician", phone="+254701774310", role="contractor")
    pair = await sign_in(identity, sms, phone="+254701774310")
    actor = await identity.actor_for(pair.access_token, None)
    assert actor.kind == "technician" and actor.can("jobs_mine") and not actor.can("fleet_view")
    first = await identity.register_device(actor, "old phone", "android")
    assert first.status == "active"
    second = await identity.register_device(actor, "new phone", "android")
    assert second.status == "pending" and store.devices[second.device_id].status == "pending"
    clock.advance(hours=1)
    with pytest.raises(Unauthenticated):
        await sign_in(
            identity,
            sms,
            phone="+254701774310",
            client="mobile",
            device_id=second.device_id,
            device_secret=second.device_secret,
        )
    spair = await staff_login(identity, clock, staff_secret)
    ops = await identity.actor_for(spair.access_token, None)
    await identity.devices.approve(ops, tech, second.device_id)
    assert store.devices[first.device_id].status == "locked" and store.devices[second.device_id].status == "active"
    support = store.seed_user("staff", email="faith@rada.example", role="support")
    support_actor = Actor(user_id=support, kind="staff", session_id=uuid4(), role="support")
    with pytest.raises(Forbidden):
        await identity.devices.approve(support_actor, tech, second.device_id)


async def test_staff_cannot_register_a_mobile_device(identity, clock, staff, staff_secret):
    spair = await staff_login(identity, clock, staff_secret)
    ops = await identity.actor_for(spair.access_token, None)
    with pytest.raises(Forbidden):
        await identity.register_device(ops, "laptop", "android")


async def test_support_grant_lifecycle_and_audited_reads(
    identity, sms, store, clock, tenant, owner, staff, staff_secret
):
    pair = await sign_in(identity, sms)
    owner_actor = await identity.actor_for(pair.access_token, None)
    grant = await identity.support_grant_create(owner_actor)
    assert (grant.until - clock.now()).total_seconds() == 24 * 3600
    spair = await staff_login(identity, clock, staff_secret)
    plain = await identity.actor_for(spair.access_token, None)
    assert plain.kind == "staff" and plain.tenant_id is None
    under = await identity.actor_for(spair.access_token, str(tenant), "GET /vehicles")
    assert under.kind == "support_grant" and under.tenant_id == tenant and under.grant_id == grant.grant_id
    assert under.can("fleet_view") and not under.can("cash_record") and not under.can("inventory_edit")
    views = [(a, w, m) for a, w, m in store.audit if w == "tenancy.support_view"]
    assert len(views) == 1 and views[0][0] == staff and views[0][2]["what"] == "GET /vehicles"
    with pytest.raises(Forbidden):
        await identity.actor_for(spair.access_token, str(uuid4()))
    assert await identity.support_grant_end(owner_actor)
    with pytest.raises(Forbidden) as e:
        await identity.actor_for(spair.access_token, str(tenant))
    assert e.value.code == "tenant_forbidden"


async def test_support_grant_expires_and_requires_owner_role(
    identity, sms, store, clock, tenant, owner, staff, staff_secret
):
    pair = await sign_in(identity, sms)
    owner_actor = await identity.actor_for(pair.access_token, None)
    await identity.support_grant_create(owner_actor)
    clock.advance(hours=25)
    spair = await staff_login(identity, clock, staff_secret)
    with pytest.raises(Forbidden):
        await identity.actor_for(spair.access_token, str(tenant))
    store.seed_user("owner_user", phone="+254722000111", memberships=[(tenant, "manager", None)])
    mpair = await sign_in(identity, sms, phone="+254722000111")
    with pytest.raises(Forbidden):
        await identity.support_grant_create(await identity.actor_for(mpair.access_token, None))
    finance = store.seed_user("staff", email="mercy2@rada.example", role="finance")
    with pytest.raises(Forbidden):
        await identity.support.active_for(finance, tenant)
