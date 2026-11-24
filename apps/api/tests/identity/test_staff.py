"""Staff password and TOTP login. Enforces REVIEW R2.2 (uniform credentials failures), ADR-0017 and threat-model
deltas 6 and 10."""

import pytest

from rada.adapters.breach.port import BreachCheckPermanent, BreachCheckTemporary
from rada.adapters.totp import port as totp
from rada.core.errors import Conflict, Forbidden, Invalid
from rada.identity import passwords
from rada.identity.errors import TooManyAttempts, Unauthenticated, Unavailable
from rada.identity.sessions import TokenPair
from rada.identity.staff import PendingLogin
from tests.identity.conftest import IP, STAFF_EMAIL, STAFF_PASSWORD, UA


async def login(identity, clock, secret, email=STAFF_EMAIL, password=STAFF_PASSWORD):
    pending = await identity.staff_login(email, password, ip=IP, user_agent=UA)
    return await identity.staff_totp(pending.login_token, totp.totp_code(secret, clock.now()), ip=IP, user_agent=UA)


async def test_password_then_totp_gives_a_staff_session(identity, clock, staff, staff_secret):
    pair = await login(identity, clock, staff_secret)
    assert pair.kind == "staff"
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


async def test_a_password_only_staff_user_gets_the_session_without_totp(identity, store, staff):
    store.users[staff].password_only = True
    pair = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    assert isinstance(pair, TokenPair) and pair.kind == "staff"
    assert store.pending_logins == {}
    actor = await identity.actor_for(pair.access_token, None)
    assert actor.kind == "staff" and actor.user_id == staff


async def test_without_password_only_the_totp_step_stays(identity, store, staff):
    assert isinstance(await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA), PendingLogin)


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


async def test_ten_failures_lock_the_account_for_15_minutes(identity, clock, staff, staff_secret):
    for _ in range(9):
        with pytest.raises(Unauthenticated):
            await identity.staff_login(STAFF_EMAIL, "wrong password entirely", ip=IP, user_agent=UA)
    with pytest.raises(TooManyAttempts):
        await identity.staff_login(STAFF_EMAIL, "wrong password entirely", ip=IP, user_agent=UA)
    with pytest.raises(TooManyAttempts):
        await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    clock.advance(minutes=16)
    assert (await login(identity, clock, staff_secret)).kind == "staff"


async def test_totp_replay_rejected_and_wrong_code_keeps_pending(identity, clock, staff, staff_secret):
    pending = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    with pytest.raises(Unauthenticated) as e:
        await identity.staff_totp(pending.login_token, "000000", ip=IP, user_agent=UA)
    assert e.value.code == "invalid_code"
    code = totp.totp_code(staff_secret, clock.now())
    pair = await identity.staff_totp(pending.login_token, code, ip=IP, user_agent=UA)
    assert pair.kind == "staff"
    with pytest.raises(Unauthenticated):
        await identity.staff_totp(pending.login_token, code, ip=IP, user_agent=UA)
    pending2 = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    with pytest.raises(Unauthenticated):
        await identity.staff_totp(pending2.login_token, code, ip=IP, user_agent=UA)


async def test_pending_login_expires_after_two_minutes(identity, clock, staff, staff_secret):
    pending = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    clock.advance(minutes=3)
    with pytest.raises(Unauthenticated):
        await identity.staff_totp(pending.login_token, totp.totp_code(staff_secret, clock.now()), ip=IP, user_agent=UA)
    with pytest.raises(Unauthenticated):
        await identity.staff_totp("rada_lt_" + "q" * 43, "123456", ip=IP, user_agent=UA)


async def test_staff_has_no_idle_logout_within_12_hours(identity, clock, staff, staff_secret):
    pair = await login(identity, clock, staff_secret)
    clock.advance(hours=6)
    pair = await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)
    assert await identity.actor_for(pair.access_token, None) is not None
    clock.advance(hours=6, minutes=1)
    with pytest.raises(Unauthenticated):
        await identity.refresh(pair.refresh_token, ip=IP, user_agent=UA)


async def test_set_password_policy_breach_and_rehash(identity, store, breach, clock, staff, staff_secret):
    pair = await login(identity, clock, staff_secret)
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
    assert (await login(identity, clock, staff_secret, password="a brand new long passphrase")).kind == "staff"


async def test_only_staff_managers_change_others_and_super_cap_holds(identity, store, clock, staff, staff_secret):
    pair = await login(identity, clock, staff_secret)
    ops = await identity.actor_for(pair.access_token, None)
    other = store.seed_user("staff", email="brian@rada.example", role="support")
    with pytest.raises(Forbidden):
        await identity.staff.set_role(ops, other, "super")
    store.users[staff].role = "super"
    clock.advance(seconds=1)
    super_actor = await identity.actor_for(pair.access_token, None)
    await identity.staff.set_role(super_actor, other, "super")
    third = store.seed_user("staff", email="paul@rada.example", role="ops")
    with pytest.raises(Conflict) as e:
        await identity.staff.set_role(super_actor, third, "super")
    assert e.value.code == "super_admin_cap"
    with pytest.raises(Invalid):
        await identity.staff.set_role(super_actor, third, "owner")


async def test_totp_enrolment_produces_otpauth_uri_bound_to_user(identity, store, clock, staff, staff_secret):
    pair = await login(identity, clock, staff_secret)
    actor = await identity.actor_for(pair.access_token, None)
    enrol = await identity.staff.enrol_totp(actor, staff, STAFF_EMAIL)
    assert enrol.provisioning_uri.startswith("otpauth://totp/Rada%3Amercy%40rada.example?secret=")
    clock.advance(minutes=1)
    with pytest.raises(Unauthenticated):
        await login(identity, clock, staff_secret)


async def test_changing_your_own_password_keeps_this_session_and_drops_the_others(
    identity, store, clock, staff, staff_secret
):
    """`identity.staff_password_set` revokes the user's sessions; the one making the request must survive or a
    super admin changing their own password is bounced mid-request. Enforces the db session's review finding
    of 2026-10-17 (Medium 1)."""
    here = await login(identity, clock, staff_secret)
    clock.advance(minutes=1)
    elsewhere = await login(identity, clock, staff_secret)
    actor = await identity.actor_for(here.access_token, None)
    await identity.staff.set_password(actor, staff, "a different long passphrase", STAFF_EMAIL)
    assert await identity.actor_for(here.access_token, None) is not None, "the current session must survive"
    assert await identity.actor_for(elsewhere.access_token, None) is None, "other sessions must be revoked"


async def test_a_manager_changing_someone_elses_password_revokes_all_of_theirs(
    identity, store, clock, staff, staff_secret
):
    other = store.seed_user(
        "staff", email="brian@rada.example", role="ops", password_hash=passwords.hash_password("an old long passphrase")
    )
    their_session = await identity.sessions.create(other, "staff", device_id=None, trusted=False, ip=IP, user_agent=UA)
    store.users[staff].role = "super"
    mine = await login(identity, clock, staff_secret)
    actor = await identity.actor_for(mine.access_token, None)
    await identity.staff.set_password(actor, other, "a fresh long passphrase", "brian@rada.example")
    assert await identity.actor_for(their_session.access_token, None) is None
    assert await identity.actor_for(mine.access_token, None) is not None


async def test_a_successful_login_never_revokes_other_sessions(identity, store, clock, staff, staff_secret):
    """A transparent Argon2 parameter upgrade must not sign the user out everywhere, so the login path does no
    opportunistic rehash. Enforces the same review finding."""
    first = await login(identity, clock, staff_secret)
    clock.advance(minutes=1)
    second = await login(identity, clock, staff_secret)
    assert await identity.actor_for(first.access_token, None) is not None
    assert await identity.actor_for(second.access_token, None) is not None
    assert not [w for _, w, _ in store.audit if w == "identity.staff_password_set"]
