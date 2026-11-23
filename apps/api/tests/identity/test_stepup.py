"""Step-up grants and the cooling period. Enforces REVIEW R2.4 and ADR-0016 section 5."""

from datetime import timedelta

import pytest

from rada.adapters.totp import port as totp
from rada.core.errors import Forbidden, Invalid
from rada.identity.errors import TooManyAttempts, Unauthenticated
from rada.identity.stepup import GRANT_SECONDS, assert_not_cooling
from tests.identity.conftest import IP, STAFF_EMAIL, STAFF_PASSWORD, UA, sign_in


async def test_web_step_up_by_sms_code_lasts_five_minutes_and_binds_to_session(identity, sms, clock, owner):
    a = await sign_in(identity, sms)
    b = await sign_in(identity, sms)
    actor_a = await identity.actor_for(a.access_token, None)
    assert not actor_a.is_stepped_up(clock.now())
    assert await identity.step_up_send(actor_a) == "sent"
    code = sms.sent[-1]["body"].split("Rada code: ")[1][:6]
    grant = await identity.step_up(actor_a, "sms_code", code=code)
    assert grant.until == clock.now() + timedelta(seconds=GRANT_SECONDS)
    assert (await identity.actor_for(a.access_token, None)).is_stepped_up(clock.now())
    assert not (await identity.actor_for(b.access_token, None)).is_stepped_up(clock.now())
    clock.advance(seconds=GRANT_SECONDS + 1)
    assert not (await identity.actor_for(a.access_token, None)).is_stepped_up(clock.now())


async def test_step_up_wrong_codes_lock_and_send_is_limited(identity, sms, clock, owner):
    pair = await sign_in(identity, sms)
    actor = await identity.actor_for(pair.access_token, None)
    await identity.step_up_send(actor)
    for _ in range(4):
        with pytest.raises(Unauthenticated):
            await identity.step_up(actor, "sms_code", code="000000")
    with pytest.raises(TooManyAttempts):
        await identity.step_up(actor, "sms_code", code="000000")
    await identity.step_up_send(actor)
    await identity.step_up_send(actor)
    with pytest.raises(TooManyAttempts):
        await identity.step_up_send(actor)
    with pytest.raises(Invalid):
        await identity.step_up(actor, "carrier_pigeon", code="000000")


async def test_mobile_step_up_uses_the_device_secret(identity, sms, clock, owner):
    web = await sign_in(identity, sms)
    actor = await identity.actor_for(web.access_token, None)
    reg = await identity.register_device(actor, "phone", "android")
    clock.advance(hours=1)
    mobile = await sign_in(identity, sms, client="mobile", device_id=reg.device_id, device_secret=reg.device_secret)
    m_actor = await identity.actor_for(mobile.access_token, None)
    assert m_actor.device_id == reg.device_id
    with pytest.raises(Unauthenticated) as e:
        await identity.step_up(m_actor, "device", device_secret="rada_ds_" + "z" * 43)
    assert e.value.code == "invalid_device"
    grant = await identity.step_up(m_actor, "device", device_secret=reg.device_secret)
    assert grant.until > clock.now()
    with pytest.raises(Unauthenticated) as e:
        await identity.step_up(actor, "device", device_secret=reg.device_secret)
    assert e.value.code == "invalid_device"


async def test_mobile_step_up_on_a_phone_locked_since_sign_in_says_so_only_to_its_secret(
    identity, sms, clock, store, owner
):
    web = await sign_in(identity, sms)
    reg = await identity.register_device(await identity.actor_for(web.access_token, None), "phone", "android")
    clock.advance(hours=1)
    mobile = await sign_in(identity, sms, client="mobile", device_id=reg.device_id, device_secret=reg.device_secret)
    m_actor = await identity.actor_for(mobile.access_token, None)
    store.devices[reg.device_id].status = "locked"
    with pytest.raises(Unauthenticated) as e:
        await identity.step_up(m_actor, "device", device_secret=reg.device_secret)
    assert e.value.code == "phone_locked"
    with pytest.raises(Unauthenticated) as e:
        await identity.step_up(m_actor, "device", device_secret="rada_ds_" + "z" * 43)
    assert e.value.code == "invalid_device"


async def test_staff_step_up_uses_totp_and_rejects_replay(identity, store, clock, staff, staff_secret):
    pending = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    pair = await identity.staff_totp(
        pending.login_token, totp.totp_code(staff_secret, clock.now()), ip=IP, user_agent=UA
    )
    actor = await identity.actor_for(pair.access_token, None)
    with pytest.raises(Unauthenticated):
        await identity.step_up(actor, "totp", code=totp.totp_code(staff_secret, clock.now()))
    clock.advance(seconds=60)
    code = totp.totp_code(staff_secret, clock.now())
    assert (await identity.step_up(actor, "totp", code=code)).until > clock.now()
    with pytest.raises(Unauthenticated):
        await identity.step_up(actor, "totp", code=code)
    with pytest.raises(Invalid):
        await identity.step_up_send(actor)
    with pytest.raises(Unauthenticated):
        await identity.step_up(actor, "sms_code", code="123456")


async def test_cooling_period_after_device_registration(identity, sms, clock, owner):
    pair = await sign_in(identity, sms)
    actor = await identity.actor_for(pair.access_token, None)
    assert_not_cooling(actor, clock.now())
    await identity.register_device(actor, "phone", "android")
    actor = await identity.actor_for(pair.access_token, None)
    assert actor.in_cooling(clock.now())
    with pytest.raises(Forbidden) as e:
        assert_not_cooling(actor, clock.now())
    assert e.value.code == "cooling_period"
    clock.advance(hours=25)
    pair = await sign_in(identity, sms)
    assert not (await identity.actor_for(pair.access_token, None)).in_cooling(clock.now())
