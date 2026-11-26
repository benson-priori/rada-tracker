"""Mobile device registration, PIN lockout, technician single device, support grants. Enforces REVIEW R2.5,
R3.1 and threat-model delta 8."""

from dataclasses import fields
from uuid import uuid4

import pytest

from rada.core.errors import Conflict, Forbidden, Invalid, NotFound
from rada.identity.actor import Actor
from rada.identity.errors import Unauthenticated
from rada.identity.pg_store import PgIdentityStore
from rada.identity.store import MobileDevice, PendingPhone
from tests.contract import RecordingDb, assert_matches_type, returns_columns, signatures
from tests.identity.conftest import EMAIL, IP, STAFF_EMAIL, STAFF_PASSWORD, UA, otp_code, sign_in


async def staff_login(identity, email_gw):
    pending = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    return await identity.staff_totp(pending.login_token, otp_code(email_gw), ip=IP, user_agent=UA)


async def test_pin_lockout_revokes_every_session_of_the_device_without_a_token(identity, email, clock, store, owner):
    web = await sign_in(identity, email, trusted=True)
    actor = await identity.actor_for(web.access_token, None)
    reg = await identity.register_device(actor, "phone", "android")
    assert reg.status == "active"
    clock.advance(hours=1)
    m1 = await sign_in(identity, email, client="mobile", device_id=reg.device_id, device_secret=reg.device_secret)
    assert await identity.pin_lockout(reg.device_id, "rada_ds_" + "n" * 43) == 0
    assert await identity.pin_lockout(uuid4(), reg.device_secret) == 0
    assert await identity.pin_lockout(reg.device_id, reg.device_secret) == 1
    assert await identity.actor_for(m1.access_token, None) is None
    with pytest.raises(Unauthenticated):
        await identity.refresh(m1.refresh_token, ip=IP, user_agent=UA, device_secret=reg.device_secret)
    assert (await identity.refresh(web.refresh_token, ip=IP, user_agent=UA)).kind == "web"
    clock.advance(hours=1)
    with pytest.raises(Unauthenticated):
        await sign_in(identity, email, client="mobile", device_id=reg.device_id, device_secret=reg.device_secret)


async def test_technician_second_device_is_pending_until_staff_approve(identity, email, store, clock, staff):
    tech_email = "tech1@rada.example"
    tech = store.seed_user("technician", phone="+254701774310", email=tech_email, role="contractor")
    pair = await sign_in(identity, email, email=tech_email)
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
            email,
            email=tech_email,
            client="mobile",
            device_id=second.device_id,
            device_secret=second.device_secret,
        )
    spair = await staff_login(identity, email)
    ops = await identity.actor_for(spair.access_token, None)
    await identity.devices.approve(ops, tech, second.device_id)
    assert store.devices[first.device_id].status == "locked" and store.devices[second.device_id].status == "active"
    support = store.seed_user("staff", email="faith@rada.example", role="support")
    support_actor = Actor(user_id=support, kind="staff", session_id=uuid4(), role="support")
    with pytest.raises(Forbidden):
        await identity.devices.approve(support_actor, tech, second.device_id)


async def test_staff_see_a_waiting_phone_and_a_second_approval_changes_nothing(identity, email, store, clock, staff):
    tech_email = "tech2@rada.example"
    tech = store.seed_user("technician", phone="+254701774311", email=tech_email, role="in_house", name="Otieno Fundi")
    other = store.seed_user("technician", phone="+254701774312", email="tech2b@rada.example", role="in_house")
    actor = await identity.actor_for((await sign_in(identity, email, email=tech_email)).access_token, None)
    old = await identity.register_device(actor, "old phone", "android")
    clock.advance(minutes=1)
    new = await identity.register_device(actor, "new phone", "ios")
    clock.advance(hours=1)
    on_old = await sign_in(
        identity, email, email=tech_email, client="mobile", device_id=old.device_id, device_secret=old.device_secret
    )
    ops = await identity.actor_for((await staff_login(identity, email)).access_token, None)

    waiting = await identity.devices.pending(ops)
    assert waiting.total == 1
    assert [
        (p.device_id, p.user_id, p.name, p.platform, p.technician_name, p.technician_phone, p.technician_status)
        for p in waiting.items
    ] == [(new.device_id, tech, "new phone", "ios", "Otieno Fundi", "+254701774311", "active")]
    assert not hasattr(waiting.items[0], "secret_hash")
    assert (await identity.devices.pending(ops, other)).items == []

    first = await identity.devices.approve(ops, tech, new.device_id)
    assert first.changed and first.phone.status == "active" and first.phone.approved_at == clock.now()
    assert store.devices[old.device_id].status == "locked"
    assert await identity.actor_for(on_old.access_token, None) is None
    assert (await identity.devices.pending(ops)).total == 0

    clock.advance(minutes=5)
    again = await identity.devices.approve(ops, tech, new.device_id)
    assert not again.changed and again.phone == first.phone
    assert [m for _, w, m in store.audit if w == "identity.device_approved"] == [
        {"user_id": str(tech), "device_id": str(new.device_id), "locked": [str(old.device_id)]}
    ]


async def test_approval_refuses_a_locked_phone_and_a_phone_of_someone_else(identity, email, store, clock, staff):
    tech_email = "tech3@rada.example"
    tech = store.seed_user("technician", phone="+254701774313", email=tech_email, role="in_house")
    other = store.seed_user("technician", phone="+254701774314", email="tech3b@rada.example", role="in_house")
    actor = await identity.actor_for((await sign_in(identity, email, email=tech_email)).access_token, None)
    old = await identity.register_device(actor, "old phone", "android")
    new = await identity.register_device(actor, "new phone", "android")
    ops = await identity.actor_for((await staff_login(identity, email)).access_token, None)

    for user, device in ((other, new.device_id), (tech, uuid4())):
        with pytest.raises(NotFound) as e:
            await identity.devices.approve(ops, user, device)
        assert e.value.code == "phone_unknown"
    assert store.devices[new.device_id].status == "pending"

    await identity.devices.approve(ops, tech, new.device_id)
    with pytest.raises(Conflict) as e:
        await identity.devices.approve(ops, tech, old.device_id)
    assert e.value.code == "phone_not_pending"
    assert (store.devices[old.device_id].status, store.devices[new.device_id].status) == ("locked", "active")


async def test_a_declined_phone_is_locked_and_the_active_phone_is_kept(identity, email, store, clock, staff):
    tech_email = "tech4@rada.example"
    tech = store.seed_user("technician", phone="+254701774316", email=tech_email, role="in_house")
    actor = await identity.actor_for((await sign_in(identity, email, email=tech_email)).access_token, None)
    old = await identity.register_device(actor, "old phone", "android")
    stranger = await identity.register_device(actor, "stranger phone", "android")
    ops = await identity.actor_for((await staff_login(identity, email)).access_token, None)

    first = await identity.devices.decline(ops, tech, stranger.device_id)
    assert first.changed and first.phone.status == "locked"
    assert store.devices[old.device_id].status == "active"
    again = await identity.devices.decline(ops, tech, stranger.device_id)
    assert not again.changed and again.phone == first.phone
    assert [m for _, w, m in store.audit if w == "identity.device_declined"] == [
        {"user_id": str(tech), "device_id": str(stranger.device_id)}
    ]
    for decide, device in ((identity.devices.approve, stranger.device_id), (identity.devices.decline, old.device_id)):
        with pytest.raises(Conflict) as e:
            await decide(ops, tech, device)
        assert e.value.code == "phone_not_pending"
    assert (await identity.devices.pending(ops)).total == 0


async def test_a_phone_that_may_not_sign_in_says_why_only_to_its_own_user_holding_its_secret(
    identity, email, store, clock, staff, owner
):
    tech_email = "tech5@rada.example"
    tech = store.seed_user("technician", phone="+254701774319", email=tech_email, role="in_house")
    actor = await identity.actor_for((await sign_in(identity, email, email=tech_email)).access_token, None)
    old = await identity.register_device(actor, "old phone", "android")
    new = await identity.register_device(actor, "new phone", "android")

    async def refusal(device_id, device_secret, who=tech_email) -> str:
        clock.advance(hours=1)
        with pytest.raises(Unauthenticated) as e:
            await sign_in(identity, email, email=who, client="mobile", device_id=device_id, device_secret=device_secret)
        return e.value.code

    assert await refusal(new.device_id, new.device_secret) == "phone_pending"
    assert await refusal(new.device_id, "rada_ds_" + "w" * 43) == "invalid_device"
    assert await refusal(new.device_id, new.device_secret, who=EMAIL) == "invalid_device", "another user's phone"
    assert await refusal(old.device_id, old.device_secret, who=EMAIL) == "invalid_device", "another user's active one"
    assert await refusal(uuid4(), new.device_secret) == "invalid_device"
    assert await refusal(new.device_id, None) == "invalid_device"
    assert await refusal(None, new.device_secret) == "invalid_device"

    ops = await identity.actor_for((await staff_login(identity, email)).access_token, None)
    await identity.devices.decline(ops, tech, new.device_id)
    assert await refusal(new.device_id, new.device_secret) == "phone_locked"
    assert await refusal(new.device_id, "rada_ds_" + "w" * 43) == "invalid_device"
    await identity.pin_lockout(old.device_id, old.device_secret)
    assert await refusal(old.device_id, old.device_secret) == "phone_locked"


async def test_approving_one_waiting_phone_locks_the_others(identity, email, store, clock, staff):
    tech_email = "tech6@rada.example"
    tech = store.seed_user("technician", phone="+254701774317", email=tech_email, role="in_house")
    actor = await identity.actor_for((await sign_in(identity, email, email=tech_email)).access_token, None)
    old = await identity.register_device(actor, "old phone", "android")
    new = await identity.register_device(actor, "new phone", "android")
    stale = await identity.register_device(actor, "reinstalled", "android")
    ops = await identity.actor_for((await staff_login(identity, email)).access_token, None)

    await identity.devices.approve(ops, tech, new.device_id)
    assert [store.devices[d.device_id].status for d in (old, new, stale)] == ["locked", "active", "locked"]
    with pytest.raises(Conflict) as e:
        await identity.devices.approve(ops, tech, stale.device_id)
    assert e.value.code == "phone_not_pending"
    assert store.devices[new.device_id].status == "active"


async def test_a_disabled_technicians_phone_is_declined_but_never_approved(identity, email, store, clock, staff):
    tech_email = "tech7@rada.example"
    tech = store.seed_user("technician", phone="+254701774318", email=tech_email, role="in_house")
    actor = await identity.actor_for((await sign_in(identity, email, email=tech_email)).access_token, None)
    old = await identity.register_device(actor, "old phone", "android")
    new = await identity.register_device(actor, "new phone", "android")
    ops = await identity.actor_for((await staff_login(identity, email)).access_token, None)
    store.users[tech].status = "disabled"

    assert [p.technician_status for p in (await identity.devices.pending(ops)).items] == ["disabled"]
    with pytest.raises(Conflict) as e:
        await identity.devices.approve(ops, tech, new.device_id)
    assert e.value.code == "technician_disabled"
    assert (store.devices[old.device_id].status, store.devices[new.device_id].status) == ("active", "pending")
    assert (await identity.devices.decline(ops, tech, new.device_id)).changed
    assert (await identity.devices.pending(ops)).total == 0


async def test_support_staff_see_waiting_phones_but_only_technician_editors_approve(identity, email, store, clock):
    tech_email = "tech8@rada.example"
    tech = store.seed_user("technician", phone="+254701774315", email=tech_email, role="in_house")
    actor = await identity.actor_for((await sign_in(identity, email, email=tech_email)).access_token, None)
    await identity.register_device(actor, "old phone", "android")
    new = await identity.register_device(actor, "new phone", "android")
    support = store.seed_user("staff", email="faith3@rada.example", role="support")
    finance = store.seed_user("staff", email="mercy3@rada.example", role="finance")
    as_support = Actor(user_id=support, kind="staff", session_id=uuid4(), role="support")
    as_finance = Actor(user_id=finance, kind="staff", session_id=uuid4(), role="finance")

    assert [p.device_id for p in (await identity.devices.pending(as_support)).items] == [new.device_id]
    for who in (as_support, as_finance, actor):
        for decide in (identity.devices.approve, identity.devices.decline):
            with pytest.raises(Forbidden):
                await decide(who, tech, new.device_id)
    for who in (as_finance, actor):
        with pytest.raises(Forbidden):
            await identity.devices.pending(who)
    assert store.devices[new.device_id].status == "pending"


async def test_the_waiting_list_holds_technicians_only_oldest_first_one_page_at_a_time(
    identity, email, store, clock, staff
):
    waiting = []
    for n in range(3):
        phone = f"+25470177432{n}"
        tech_email = f"fundi{n}@rada.example"
        store.seed_user("technician", phone=phone, email=tech_email, role="in_house", name=f"Fundi {n}")
        actor = await identity.actor_for((await sign_in(identity, email, email=tech_email)).access_token, None)
        await identity.register_device(actor, "old phone", "android")
        clock.advance(minutes=1)
        waiting.append((await identity.register_device(actor, "new phone", "android")).device_id)
    store.seed_user("owner_user", phone="+254701774329", email="owner29@rada.example")
    owner = await identity.actor_for((await sign_in(identity, email, email="owner29@rada.example")).access_token, None)
    store.devices[(await identity.register_device(owner, "spare", "ios")).device_id].status = "pending"
    ops = await identity.actor_for((await staff_login(identity, email)).access_token, None)

    every = await identity.devices.pending(ops)
    assert ([p.device_id for p in every.items], every.total) == (waiting, 3)
    page = await identity.devices.pending(ops, limit=2)
    assert ([p.device_id for p in page.items], page.total) == (waiting[:2], 3)
    for limit in (0, 101):
        with pytest.raises(Invalid) as e:
            await identity.devices.pending(ops, limit=limit)
        assert e.value.code == "limit_invalid"


async def test_the_phone_reads_are_on_the_contract_and_carry_no_secret():
    assert_matches_type(MobileDevice, "identity.device_t")
    assert "secret_hash" not in {f.name for f in fields(MobileDevice)}
    (pending,) = signatures()["identity.pin_devices_pending"]
    assert [n for n, _ in returns_columns(pending) or []] == [f.name for f in fields(PendingPhone)] + ["total"]
    assert not {"secret_hash", "device_secret"} & {f.name for f in fields(PendingPhone)}
    db = RecordingDb("rada_api")
    pg = PgIdentityStore(db)
    actor, user = uuid4(), uuid4()
    found = await pg.pin_devices_pending(actor)
    assert (len(found.items), found.total) == (1, 1)
    assert db.args_of("identity.pin_devices_pending") == (actor, None, 100)
    await pg.pin_devices_pending(actor, user, 5)
    assert db.args_of("identity.pin_devices_pending") == (actor, user, 5)
    assert len(await pg.pin_devices_list(actor, user)) == 1
    assert db.args_of("identity.pin_devices_list") == (actor, user)
    assert await pg.pin_device_approve(actor, user, uuid4()) is True
    device = uuid4()
    assert await pg.pin_device_decline(actor, user, device) is True
    assert db.args_of("identity.pin_device_decline") == (actor, user, device)


async def test_staff_cannot_register_a_mobile_device(identity, email, staff):
    spair = await staff_login(identity, email)
    ops = await identity.actor_for(spair.access_token, None)
    with pytest.raises(Forbidden):
        await identity.register_device(ops, "laptop", "android")


async def test_support_grant_lifecycle_and_audited_reads(identity, email, store, clock, tenant, owner, staff):
    pair = await sign_in(identity, email)
    owner_actor = await identity.actor_for(pair.access_token, None)
    grant = await identity.support_grant_create(owner_actor)
    assert (grant.until - clock.now()).total_seconds() == 24 * 3600
    spair = await staff_login(identity, email)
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


async def test_support_grant_expires_and_requires_owner_role(identity, email, store, clock, tenant, owner, staff):
    pair = await sign_in(identity, email)
    owner_actor = await identity.actor_for(pair.access_token, None)
    await identity.support_grant_create(owner_actor)
    clock.advance(hours=25)
    spair = await staff_login(identity, email)
    with pytest.raises(Forbidden):
        await identity.actor_for(spair.access_token, str(tenant))
    store.seed_user(
        "owner_user", phone="+254722000111", email="mgr@rada.example", memberships=[(tenant, "manager", None)]
    )
    mpair = await sign_in(identity, email, email="mgr@rada.example")
    with pytest.raises(Forbidden):
        await identity.support_grant_create(await identity.actor_for(mpair.access_token, None))
    finance = store.seed_user("staff", email="mercy2@rada.example", role="finance")
    with pytest.raises(Forbidden):
        await identity.support.active_for(finance, tenant)
