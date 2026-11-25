"""OTP sign-in. Enforces REVIEW R2.2 (uniform outcomes), R4.1 (per-phone and per-ip limits), threat-model
delta 1 (lock keyed on the phone string) and delta 13 (no SMS for unknown numbers)."""

import pytest

from rada.identity.errors import TooManyAttempts, Unauthenticated
from tests.identity.conftest import IP, OTHER_PHONE, PHONE, UA, sign_in


async def test_registered_phone_gets_exactly_one_sms_and_signs_in(identity, sms, owner, tenant):
    pair = await sign_in(identity, sms)
    assert pair.kind == "web" and pair.access_token.startswith("rada_at_") and pair.refresh_token.startswith("rada_rt_")
    assert len(sms.sent) == 1 and sms.sent[0]["to"] == PHONE and "expires in 10 minutes" in sms.sent[0]["body"]
    actor = await identity.actor_for(pair.access_token, None)
    assert actor is not None and actor.user_id == owner and actor.tenant_id == tenant and actor.role == "owner"


async def test_unknown_phone_is_generic_and_sends_nothing(identity, sms, owner):
    r = await identity.otp_send(OTHER_PHONE, IP)
    assert r.outcome == "unknown_phone" and r.send is None
    assert sms.sent == []


async def test_send_limit_is_per_phone_not_only_per_ip(identity, sms, store, owner):
    for _ in range(3):
        assert (await identity.otp_send(PHONE, "10.0.0.1")).outcome == "sent"
    assert (await identity.otp_send(PHONE, "10.0.0.2")).outcome == "phone_limited"
    store.seed_user("owner_user", phone=OTHER_PHONE)
    assert (await identity.otp_send(OTHER_PHONE, "10.0.0.2")).outcome == "sent"


async def test_send_limit_per_ip_counts_unknown_phones_too(identity, store, owner):
    ip = "10.9.9.9"
    for i in range(20):
        r = await identity.otp_send(f"+2547000000{i:02d}", ip)
        assert r.outcome == "unknown_phone"
    assert (await identity.otp_send(PHONE, ip)).outcome == "ip_limited"


async def test_wrong_code_is_401_and_fifth_wrong_locks_for_30_minutes(identity, sms, clock, owner):
    r = await identity.otp_send(PHONE, IP)
    await r.send()
    for _ in range(4):
        with pytest.raises(Unauthenticated) as e:
            await identity.otp_verify(PHONE, "000000", "web", ip=IP, user_agent=UA)
        assert e.value.code == "invalid_code"
    with pytest.raises(TooManyAttempts) as e:
        await identity.otp_verify(PHONE, "000000", "web", ip=IP, user_agent=UA)
    assert e.value.retry_after == 1800
    code = sms.sent[-1]["body"].split("Rada code: ")[1][:6]
    with pytest.raises(TooManyAttempts):
        await identity.otp_verify(PHONE, code, "web", ip=IP, user_agent=UA)
    assert (await identity.otp_send(PHONE, IP)).outcome == "locked"
    clock.advance(minutes=31)
    assert (await identity.otp_send(PHONE, IP)).outcome == "sent"


async def test_lock_is_uniform_for_unknown_phone(identity, owner):
    for _ in range(4):
        with pytest.raises(Unauthenticated):
            await identity.otp_verify(OTHER_PHONE, "123456", "web", ip=IP, user_agent=UA)
    with pytest.raises(TooManyAttempts):
        await identity.otp_verify(OTHER_PHONE, "123456", "web", ip=IP, user_agent=UA)


async def test_code_is_single_use_and_expires_after_ten_minutes(identity, sms, clock, owner):
    r = await identity.otp_send(PHONE, IP)
    await r.send()
    code = sms.sent[-1]["body"].split("Rada code: ")[1][:6]
    await identity.otp_verify(PHONE, code, "web", ip=IP, user_agent=UA)
    with pytest.raises(Unauthenticated):
        await identity.otp_verify(PHONE, code, "web", ip=IP, user_agent=UA)
    r = await identity.otp_send(PHONE, IP)
    await r.send()
    code = sms.sent[-1]["body"].split("Rada code: ")[1][:6]
    clock.advance(minutes=9, seconds=59)
    await identity.otp_verify(PHONE, code, "web", ip=IP, user_agent=UA)
    r = await identity.otp_send(PHONE, IP)
    await r.send()
    code = sms.sent[-1]["body"].split("Rada code: ")[1][:6]
    clock.advance(minutes=10, seconds=1)
    with pytest.raises(Unauthenticated):
        await identity.otp_verify(PHONE, code, "web", ip=IP, user_agent=UA)


async def test_sms_failure_never_raises_and_is_idempotent(identity, store, sms, owner):
    r = await identity.otp_send(PHONE, IP)
    sms.fail = RuntimeError("gateway down")
    await r.send()
    assert sms.sent == []
    sms.fail = None
    await r.send()
    await r.send()
    assert len(sms.sent) == 1


async def test_staff_cannot_sign_in_with_otp(identity, sms, store, staff):
    store.users[staff].phone = PHONE
    r = await identity.otp_send(PHONE, IP)
    await r.send()
    code = sms.sent[-1]["body"].split("Rada code: ")[1][:6]
    with pytest.raises(Unauthenticated):
        await identity.otp_verify(PHONE, code, "web", ip=IP, user_agent=UA)


async def test_mobile_sign_in_requires_registered_device(identity, sms, clock, owner):
    with pytest.raises(Unauthenticated) as e:
        await sign_in(identity, sms, client="mobile")
    assert e.value.code == "invalid_device"
    web = await sign_in(identity, sms)
    actor = await identity.actor_for(web.access_token, None)
    reg = await identity.register_device(actor, "Tecno Spark", "android")
    mobile = await sign_in(identity, sms, client="mobile", device_id=reg.device_id, device_secret=reg.device_secret)
    assert mobile.kind == "mobile"
    clock.advance(hours=1)
    with pytest.raises(Unauthenticated):
        await sign_in(identity, sms, client="mobile", device_id=reg.device_id, device_secret="rada_ds_" + "x" * 43)
