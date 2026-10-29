"""Sessions: lifetimes, rotation, reuse detection, revocation, tenant selection. Enforces REVIEW R2.2, R2.5,
ADR-0016 and threat-model deltas 2, 7, 9, 14, 15."""

from uuid import uuid4

import pytest

from rada.core.errors import Forbidden, Invalid
from rada.identity.errors import Unauthenticated
from rada.identity.sessions import ACCESS_SECONDS, LIFETIMES
from tests.identity.conftest import IP, UA, sign_in


async def test_access_token_expires_after_15_minutes(identity, sms, clock, owner):
    pair = await sign_in(identity, sms)
    assert (pair.access_expires_at - clock.now()).total_seconds() == ACCESS_SECONDS
    clock.advance(minutes=14)
    assert await identity.actor_for(pair.access_token, None) is not None
    clock.advance(minutes=2)
    assert await identity.actor_for(pair.access_token, None) is None


async def test_garbage_and_wrong_kind_tokens_are_rejected_without_a_lookup(identity, sms, store, owner):
    pair = await sign_in(identity, sms)
    assert await identity.actor_for("", None) is None
    assert await identity.actor_for("Bearer x", None) is None
    assert await identity.actor_for(pair.refresh_token, None) is None


async def test_refresh_rotates_and_old_access_token_dies_with_it(identity, sms, clock, owner):
    pair = await sign_in(identity, sms)
    clock.advance(minutes=10)
    new = await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)
    assert new.session_id == pair.session_id and new.refresh_token != pair.refresh_token
    assert await identity.actor_for(new.access_token, None) is not None
    assert await identity.actor_for(pair.access_token, None) is None


async def test_refresh_reuse_revokes_session_and_alerts(identity, sms, store, owner):
    pair = await sign_in(identity, sms)
    new = await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)
    with pytest.raises(Unauthenticated) as e:
        await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)
    assert e.value.code == "invalid_refresh"
    assert await identity.actor_for(new.access_token, None) is None
    with pytest.raises(Unauthenticated):
        await identity.refresh(new.refresh_token, ip=IP, user_agent=UA)
    assert store.alerts[-1]["rule"] == "refresh_reuse"
    assert any(w == "identity.refresh_reuse" for _, w, _ in store.audit)


async def test_idle_timeout_for_untrusted_web_is_30_minutes_and_slides(identity, sms, clock, owner):
    pair = await sign_in(identity, sms)
    for _ in range(3):
        clock.advance(minutes=10)
        new = await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)
        pair = new
    clock.advance(minutes=31)
    with pytest.raises(Unauthenticated):
        await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)


async def test_absolute_lifetime_wins_over_idle(identity, sms, clock, owner):
    pair = await sign_in(identity, sms, trusted=True)
    idle, absolute = LIFETIMES[("web", True)]
    assert idle == absolute == 30 * 86400
    for _ in range(29):
        clock.advance(days=1)
        pair = await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)
    clock.advance(days=2)
    with pytest.raises(Unauthenticated):
        await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)


async def test_mobile_refresh_requires_device_secret(identity, sms, owner):
    web = await sign_in(identity, sms)
    actor = await identity.actor_for(web.access_token, None)
    reg = await identity.register_device(actor, "phone", "android")
    mobile = await sign_in(identity, sms, client="mobile", device_id=reg.device_id, device_secret=reg.device_secret)
    with pytest.raises(Unauthenticated):
        await identity.refresh(mobile.refresh_token, ip=IP, user_agent=UA)
    with pytest.raises(Unauthenticated):
        await identity.refresh(mobile.refresh_token, ip=IP, user_agent=UA, device_secret="rada_ds_" + "y" * 43)
    rotated = await identity.refresh(mobile.refresh_token, ip=IP, user_agent=UA, device_secret=reg.device_secret)
    assert rotated.kind == "mobile"


async def test_revoke_one_and_revoke_all_clear_grants_and_pending(identity, sms, store, clock, owner):
    a = await sign_in(identity, sms)
    b = await sign_in(identity, sms)
    actor_a = await identity.actor_for(a.access_token, None)
    await identity.step_up_send(actor_a)
    code = sms.sent[-1]["body"].split("Rada code: ")[1][:6]
    await identity.step_up(actor_a, "sms_code", code=code)
    assert (await identity.actor_for(a.access_token, None)).is_stepped_up(clock.now())
    assert await identity.revoke(actor_a, b.session_id)
    assert await identity.actor_for(b.access_token, None) is None
    assert not await identity.revoke(actor_a, b.session_id)
    listed = await identity.sessions_list(actor_a)
    assert [s.session_id for s in listed] == [a.session_id]
    assert await identity.revoke_all(actor_a) == 1
    assert await identity.actor_for(a.access_token, None) is None
    assert a.session_id not in store.grants


async def test_cannot_revoke_someone_elses_session(identity, sms, store, owner):
    mine = await sign_in(identity, sms)
    store.seed_user("owner_user", phone="+254733000999")
    theirs = await sign_in(identity, sms, phone="+254733000999")
    me = await identity.actor_for(mine.access_token, None)
    assert not await identity.revoke(me, theirs.session_id)
    assert await identity.actor_for(theirs.access_token, None) is not None


async def test_new_device_signal(identity, sms, owner):
    first = await sign_in(identity, sms)
    second = await sign_in(identity, sms)
    assert first.new_device and not second.new_device


async def test_tenant_header_must_match_membership(identity, sms, store, tenant, owner):
    t2 = uuid4()
    store.users[owner].memberships.append(
        type(store.users[owner].memberships[0])(t2, "member", frozenset({"KDK 412B"}))
    )
    pair = await sign_in(identity, sms)
    none = await identity.actor_for(pair.access_token, None)
    assert none.tenant_id is None and none.permissions == frozenset()
    a1 = await identity.actor_for(pair.access_token, str(tenant))
    assert a1.role == "owner" and a1.can("team_manage")
    a2 = await identity.actor_for(pair.access_token, str(t2))
    assert a2.role == "member" and a2.scoped_to("kdk 412b") and not a2.can("team_manage")
    with pytest.raises(Forbidden) as e:
        await identity.actor_for(pair.access_token, str(uuid4()))
    assert e.value.code == "tenant_forbidden"
    with pytest.raises(Invalid):
        await identity.actor_for(pair.access_token, "not-a-uuid")


async def test_disabled_user_loses_sessions_immediately(identity, sms, store, owner):
    pair = await sign_in(identity, sms)
    store.users[owner].status = "disabled"
    assert await identity.actor_for(pair.access_token, None) is None
    with pytest.raises(Unauthenticated):
        await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)
