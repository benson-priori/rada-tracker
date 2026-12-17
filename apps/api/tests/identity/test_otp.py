"""OTP sign-in via email. Enforces REVIEW R2.2 (uniform outcomes), R4.1 (per-email and per-ip limits), threat-model
delta 1 (lock keyed on the email string) and delta 13 (no email for unknown addresses)."""

import pytest

from rada.identity import policy
from rada.identity.errors import TooManyAttempts, Unauthenticated
from tests.identity.conftest import EMAIL, IP, OTHER_EMAIL, UA, otp_code, sign_in


async def test_registered_email_gets_exactly_one_email_and_signs_in(identity, email, owner, tenant):
    pair = await sign_in(identity, email)
    assert pair.kind == "web" and pair.access_token.startswith("rada_at_") and pair.refresh_token.startswith("rada_rt_")
    assert len(email.sent) == 1 and email.sent[0].to == EMAIL and "10 minutes" in email.sent[0].body_text
    actor = await identity.actor_for(pair.access_token, None)
    assert actor is not None and actor.user_id == owner and actor.tenant_id == tenant and actor.role == "owner"


async def test_unknown_email_is_generic_and_sends_nothing(identity, email, owner):
    r = await identity.otp_send(OTHER_EMAIL, IP)
    assert r.outcome == "unknown_email" and r.send is None
    assert email.sent == []


async def test_send_limit_is_per_email_not_only_per_ip(identity, email, store, owner):
    for _ in range(10):
        assert (await identity.otp_send(EMAIL, "10.0.0.1")).outcome == "sent"
    assert (await identity.otp_send(EMAIL, "10.0.0.2")).outcome == "email_limited"
    store.seed_user("owner_user", email=OTHER_EMAIL)
    assert (await identity.otp_send(OTHER_EMAIL, "10.0.0.2")).outcome == "sent"


async def test_send_limit_per_ip_counts_unknown_emails_too(identity, store, owner):
    ip = "10.9.9.9"
    for i in range(20):
        r = await identity.otp_send(f"unknown{i:02d}@rada.example", ip)
        assert r.outcome == "unknown_email"
    assert (await identity.otp_send(EMAIL, ip)).outcome == "ip_limited"


async def test_wrong_code_is_401_and_fifth_wrong_locks_for_30_minutes(identity, email, clock, owner):
    r = await identity.otp_send(EMAIL, IP)
    await r.send()
    for _ in range(4):
        with pytest.raises(Unauthenticated) as e:
            await identity.otp_verify(EMAIL, "000000", "web", ip=IP, user_agent=UA)
        assert e.value.code == "invalid_code"
    with pytest.raises(TooManyAttempts) as e:
        await identity.otp_verify(EMAIL, "000000", "web", ip=IP, user_agent=UA)
    assert e.value.retry_after == 1800
    code = otp_code(email)
    with pytest.raises(TooManyAttempts):
        await identity.otp_verify(EMAIL, code, "web", ip=IP, user_agent=UA)
    assert (await identity.otp_send(EMAIL, IP)).outcome == "locked"
    clock.advance(minutes=31)
    assert (await identity.otp_send(EMAIL, IP)).outcome == "sent"


async def test_lock_is_uniform_for_unknown_email(identity, owner):
    for _ in range(4):
        with pytest.raises(Unauthenticated):
            await identity.otp_verify(OTHER_EMAIL, "123456", "web", ip=IP, user_agent=UA)
    with pytest.raises(TooManyAttempts):
        await identity.otp_verify(OTHER_EMAIL, "123456", "web", ip=IP, user_agent=UA)


async def test_code_is_single_use_and_expires_after_ten_minutes(identity, email, clock, owner):
    r = await identity.otp_send(EMAIL, IP)
    await r.send()
    code = otp_code(email)
    await identity.otp_verify(EMAIL, code, "web", ip=IP, user_agent=UA)
    with pytest.raises(Unauthenticated):
        await identity.otp_verify(EMAIL, code, "web", ip=IP, user_agent=UA)
    r = await identity.otp_send(EMAIL, IP)
    await r.send()
    code = otp_code(email)
    clock.advance(minutes=9, seconds=59)
    await identity.otp_verify(EMAIL, code, "web", ip=IP, user_agent=UA)
    r = await identity.otp_send(EMAIL, IP)
    await r.send()
    code = otp_code(email)
    clock.advance(minutes=10, seconds=1)
    with pytest.raises(Unauthenticated):
        await identity.otp_verify(EMAIL, code, "web", ip=IP, user_agent=UA)


async def test_email_failure_never_raises_and_is_idempotent(identity, store, email, owner):
    r = await identity.otp_send(EMAIL, IP)
    email.fail_next("temporary")
    await r.send()
    assert email.sent == []
    await r.send()
    await r.send()
    assert len(email.sent) == 1


async def test_staff_kind_user_signs_in_with_email_otp_but_without_staff_rights(identity, email, store):
    """A staff-kind person may also own a fleet, so the email code must reach them. The code proves the inbox and
    not the authenticator, so the session it opens carries none of their office rights."""
    both = store.seed_user("staff", email="both@rada.example", role="ops", also=[("owner_user", None)])
    pair = await sign_in(identity, email, email="both@rada.example")
    actor = await identity.actor_for(pair.access_token, None)
    assert actor is not None and actor.user_id == both
    assert not actor.can("customers_view")
    assert not actor.permissions & policy.STAFF_PERMISSIONS


async def test_mobile_sign_in_requires_registered_device(identity, email, clock, owner):
    with pytest.raises(Unauthenticated) as e:
        await sign_in(identity, email, client="mobile")
    assert e.value.code == "invalid_device"
    web = await sign_in(identity, email)
    actor = await identity.actor_for(web.access_token, None)
    reg = await identity.register_device(actor, "Tecno Spark", "android")
    mobile = await sign_in(identity, email, client="mobile", device_id=reg.device_id, device_secret=reg.device_secret)
    assert mobile.kind == "mobile"
    clock.advance(hours=1)
    with pytest.raises(Unauthenticated):
        await sign_in(identity, email, client="mobile", device_id=reg.device_id, device_secret="rada_ds_" + "x" * 43)
