"""Staff password and email OTP login. Enforces REVIEW R2.2 (uniform credentials failures), ADR-0017 and threat-model
deltas 6 and 10."""

import pytest

from rada.adapters.breach.port import BreachCheckPermanent, BreachCheckTemporary
from rada.core.errors import Forbidden, Invalid
from rada.identity import passwords
from rada.identity.errors import TooManyAttempts, Unauthenticated, Unavailable
from rada.identity.sessions import TokenPair
from rada.identity.staff import PendingLogin
from tests.identity.conftest import IP, STAFF_EMAIL, STAFF_PASSWORD, UA, otp_code


async def login(identity, email_gw, staff_email=STAFF_EMAIL, password=STAFF_PASSWORD):
    pending = await identity.staff_login(staff_email, password, ip=IP, user_agent=UA)
    code = otp_code(email_gw)
    return await identity.staff_totp(pending.login_token, code, ip=IP, user_agent=UA)


async def test_password_then_email_otp_gives_a_staff_session(identity, email, staff):
    pair = await login(identity, email)
    assert pair.kind == "staff"
    assert len(email.sent) == 1 and email.sent[0].to == STAFF_EMAIL
    actor = await identity.actor_for(pair.access_token, None)
    assert (
        actor.kind == "staff" and actor.role == "ops" and actor.can("inventory_edit") and not actor.can("staff_manage")
    )


async def test_unknown_email_and_wrong_password_look_the_same(identity, staff):
    with pytest.raises(Unauthenticated) as a:
        await identity.staff_login("nobody@rada.example", STAFF_PASSWORD, ip=IP, user_agent=UA)
    with pytest.raises(Unauthenticated) as b:
        await identity.staff_login(STAFF_EMAIL, "wrong password entirely", ip=IP, user_agent=UA)
    assert a.value.code == b.value.code == "invalid_credentials"
    assert a.value.http_status == b.value.http_status == 401


async def test_a_right_password_with_a_broken_email_service_never_blames_the_address(identity, email, staff):
    email.fail_next("refused")
    with pytest.raises(Unavailable) as first:
        await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    assert first.value.code == "email_unavailable"
    with pytest.raises(Unauthenticated) as wrong:
        await identity.staff_login(STAFF_EMAIL, "wrong password entirely", ip=IP, user_agent=UA)
    assert wrong.value.code == "invalid_credentials"


async def test_unknown_email_takes_the_same_path(identity, staff, monkeypatch):
    calls = []
    original = passwords.verify_password

    def spy(h, p):
        calls.append(h)
        return original(h, p)

    monkeypatch.setattr(passwords, "verify_password", spy)
    with pytest.raises(Unauthenticated):
        await identity.staff_login("nobody@rada.example", "whatever passphrase", ip=IP, user_agent=UA)
    assert len(calls) == 1 and calls[0] == passwords.dummy_hash()


async def test_a_password_only_staff_user_gets_the_session_without_otp(identity, store, email, staff):
    store.users[staff].password_only = True
    pair = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    assert isinstance(pair, TokenPair) and pair.kind == "staff"
    assert store.pending_logins == {}
    assert email.sent == []
    actor = await identity.actor_for(pair.access_token, None)
    assert actor.kind == "staff" and actor.user_id == staff


async def test_without_password_only_the_otp_step_stays(identity, store, email, staff):
    assert isinstance(await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA), PendingLogin)
    assert len(email.sent) == 1


async def test_password_only_keeps_the_same_refusals_and_the_lockout(identity, store, clock, staff):
    store.users[staff].password_only = True
    with pytest.raises(Unauthenticated) as a:
        await identity.staff_login("nobody@rada.example", STAFF_PASSWORD, ip=IP, user_agent=UA)
    with pytest.raises(Unauthenticated) as b:
        await identity.staff_login(STAFF_EMAIL, "wrong password entirely", ip=IP, user_agent=UA)
    assert a.value.code == b.value.code == "invalid_credentials"
    for _ in range(8):
        with pytest.raises(Unauthenticated):
            await identity.staff_login(STAFF_EMAIL, "wrong password entirely", ip=IP, user_agent=UA)
    with pytest.raises(TooManyAttempts):
        await identity.staff_login(STAFF_EMAIL, "wrong password entirely", ip=IP, user_agent=UA)
    with pytest.raises(TooManyAttempts):
        await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    assert store.pending_logins == {}


async def test_password_only_never_signs_in_a_disabled_user(identity, store, staff):
    store.users[staff].password_only = True
    store.users[staff].status = "disabled"
    with pytest.raises(Unauthenticated):
        await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)


async def test_ten_failures_lock_the_account_for_15_minutes(identity, clock, email, staff):
    for _ in range(9):
        with pytest.raises(Unauthenticated):
            await identity.staff_login(STAFF_EMAIL, "wrong password entirely", ip=IP, user_agent=UA)
    with pytest.raises(TooManyAttempts):
        await identity.staff_login(STAFF_EMAIL, "wrong password entirely", ip=IP, user_agent=UA)
    with pytest.raises(TooManyAttempts):
        await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    clock.advance(minutes=16)
    assert (await login(identity, email)).kind == "staff"


async def test_otp_replay_rejected_and_wrong_code_keeps_pending(identity, clock, email, staff):
    pending = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    code = otp_code(email)
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    with pytest.raises(Unauthenticated) as e:
        await identity.staff_totp(pending.login_token, wrong, ip=IP, user_agent=UA)
    assert e.value.code == "invalid_code"
    pair = await identity.staff_totp(pending.login_token, code, ip=IP, user_agent=UA)
    assert pair.kind == "staff"
    with pytest.raises(Unauthenticated):
        await identity.staff_totp(pending.login_token, code, ip=IP, user_agent=UA)
    pending2 = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    with pytest.raises(Unauthenticated):
        await identity.staff_totp(pending2.login_token, code, ip=IP, user_agent=UA)


async def test_pending_login_expires_after_two_minutes(identity, clock, email, staff):
    pending = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    code = otp_code(email)
    clock.advance(minutes=3)
    with pytest.raises(Unauthenticated) as late:
        await identity.staff_totp(pending.login_token, code, ip=IP, user_agent=UA)
    assert late.value.code == "sign_in_expired"
    with pytest.raises(Unauthenticated) as resent:
        await identity.staff_login_resend(pending.login_token)
    assert resent.value.code == "sign_in_expired"
    with pytest.raises(Unauthenticated):
        await identity.staff_totp("rada_lt_" + "q" * 43, "123456", ip=IP, user_agent=UA)


async def test_a_resent_code_lasts_two_minutes_from_the_resend(identity, clock, email, staff):
    pending = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    clock.advance(seconds=100)
    await identity.staff_login_resend(pending.login_token)
    clock.advance(seconds=100)
    pair = await identity.staff_totp(pending.login_token, otp_code(email), ip=IP, user_agent=UA)
    assert pair.kind == "staff"


async def test_five_wrong_codes_close_the_sign_in_and_a_new_one_works_at_once(identity, email, staff):
    pending = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    wrong = f"{(int(otp_code(email)) + 1) % 1_000_000:06d}"
    refusals = []
    for _ in range(5):
        with pytest.raises(Unauthenticated) as refused:
            await identity.staff_totp(pending.login_token, wrong, ip=IP, user_agent=UA)
        refusals.append(refused.value.code)
    assert refusals == ["invalid_code"] * 4 + ["sign_in_closed"]
    assert (await login(identity, email)).kind == "staff"


async def test_staff_has_no_idle_logout_within_12_hours(identity, clock, email, staff):
    pair = await login(identity, email)
    clock.advance(hours=6)
    pair = await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)
    assert await identity.actor_for(pair.access_token, None) is not None
    clock.advance(hours=6, minutes=1)
    with pytest.raises(Unauthenticated):
        await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)


async def test_set_password_policy_breach_and_rehash(identity, store, breach, clock, email, staff):
    pair = await login(identity, email)
    actor = await identity.actor_for(pair.access_token, None)
    with pytest.raises(Invalid) as e:
        await identity.staff.set_password(actor, staff, "short", STAFF_EMAIL)
    assert e.value.code == "password_too_short"
    with pytest.raises(Invalid) as e:
        await identity.staff.set_password(actor, staff, "password123456", STAFF_EMAIL)
    assert e.value.code == "password_breached"
    # A provider outage fails closed with 503: without an answer we do not know the password is unbreached.
    breach.fail = BreachCheckTemporary("http_503", "hibp is down")
    with pytest.raises(Unavailable) as e:
        await identity.staff.set_password(actor, staff, "a brand new long passphrase", STAFF_EMAIL)
    assert e.value.code == "breach_check_unavailable"
    # A broken provider contract is permanent, so it is a 400 against the input, not a retryable outage.
    breach.fail = BreachCheckPermanent("bad_range_response", "200 with no hash lines")
    with pytest.raises(Invalid) as e:
        await identity.staff.set_password(actor, staff, "a brand new long passphrase", STAFF_EMAIL)
    assert e.value.code == "password_not_checkable"
    # Our own bug must read as a bug, not as a provider outage. Enforces the adapters review finding (Low 4).
    breach.fail = RuntimeError("a bug in our own code")
    with pytest.raises(RuntimeError):
        await identity.staff.set_password(actor, staff, "a brand new long passphrase", STAFF_EMAIL)
    breach.fail = None
    await identity.staff.set_password(actor, staff, "a brand new long passphrase", STAFF_EMAIL)
    clock.advance(minutes=1)
    assert (await login(identity, email, password="a brand new long passphrase")).kind == "staff"


async def test_only_staff_managers_change_others_and_supers_are_not_limited(identity, store, clock, email, staff):
    pair = await login(identity, email)
    ops = await identity.actor_for(pair.access_token, None)
    other = store.seed_user("staff", email="brian@rada.example", role="support")
    with pytest.raises(Forbidden):
        await identity.staff.set_role(ops, other, "super")
    store.users[staff].set_role("super")
    clock.advance(seconds=1)
    super_actor = await identity.actor_for(pair.access_token, None)
    await identity.staff.set_role(super_actor, other, "super")
    third = store.seed_user("staff", email="paul@rada.example", role="ops")
    await identity.staff.set_role(super_actor, third, "super")
    assert [store.users[u].role_in("staff") for u in (staff, other, third)] == ["super"] * 3
    with pytest.raises(Invalid):
        await identity.staff.set_role(super_actor, third, "owner")


async def test_totp_enrolment_produces_otpauth_uri_bound_to_user(identity, store, clock, email, staff):
    pair = await login(identity, email)
    actor = await identity.actor_for(pair.access_token, None)
    enrol = await identity.staff.enrol_totp(actor, staff, STAFF_EMAIL)
    assert enrol.provisioning_uri.startswith("otpauth://totp/Rada%3Amercy%40rada.example?secret=")


async def test_changing_your_own_password_keeps_this_session_and_drops_the_others(identity, store, clock, email, staff):
    """`identity.staff_password_set` revokes the user's sessions; the one making the request must survive or a
    super admin changing their own password is bounced mid-request. Enforces the db session's review finding
    of 2026-10-17 (Medium 1)."""
    here = await login(identity, email)
    clock.advance(minutes=1)
    elsewhere = await login(identity, email)
    actor = await identity.actor_for(here.access_token, None)
    await identity.staff.set_password(actor, staff, "a different long passphrase", STAFF_EMAIL)
    assert await identity.actor_for(here.access_token, None) is not None, "the current session must survive"
    assert await identity.actor_for(elsewhere.access_token, None) is None, "other sessions must be revoked"


async def test_a_manager_changing_someone_elses_password_revokes_all_of_theirs(identity, store, clock, email, staff):
    other = store.seed_user(
        "staff", email="brian@rada.example", role="ops", password_hash=passwords.hash_password("an old long passphrase")
    )
    their_session = await identity.sessions.create(other, "staff", device_id=None, trusted=False, ip=IP, user_agent=UA)
    store.users[staff].set_role("super")
    mine = await login(identity, email)
    actor = await identity.actor_for(mine.access_token, None)
    await identity.staff.set_password(actor, other, "a fresh long passphrase", "brian@rada.example")
    assert await identity.actor_for(their_session.access_token, None) is None
    assert await identity.actor_for(mine.access_token, None) is not None


async def test_a_successful_login_never_revokes_other_sessions(identity, store, clock, email, staff):
    """A transparent Argon2 parameter upgrade must not sign the user out everywhere, so the login path does no
    opportunistic rehash. Enforces the same review finding."""
    first = await login(identity, email)
    clock.advance(minutes=1)
    second = await login(identity, email)
    assert await identity.actor_for(first.access_token, None) is not None
    assert await identity.actor_for(second.access_token, None) is not None
    assert not [w for _, w, _ in store.audit if w == "identity.staff_password_set"]
