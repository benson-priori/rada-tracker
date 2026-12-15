"""HTTP auth routes. Enforces REVIEW R2.1, R2.2, R2.3, R2.5, R4.2 and threat-model deltas 1, 8, 13, 15."""

import logging
from uuid import UUID, uuid4

import pytest

from rada.identity.service import on_screen_emails
from tests.security.conftest import (
    MEMBER_EMAIL,
    OTHER_OWNER_EMAIL,
    OWNER_EMAIL,
    STAFF_EMAIL,
    STAFF_PASSWORD,
    bearer,
    email_code,
    make_settings,
    otp_login,
    staff_login,
)


async def test_otp_send_is_generic_and_sends_nothing_for_unknown(client, world):
    known = await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})
    unknown = await client.post("/auth/otp/send", json={"email": "unknown@rada.example"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json() == {"status": "sent_if_registered"}
    assert len(world.email.sent) == 1 and world.email.sent[0].to == OWNER_EMAIL


async def test_an_on_screen_email_gets_its_code_in_the_reply_and_the_code_signs_in(client, world, caplog):
    world.identity.otp.on_screen_emails = on_screen_emails(
        make_settings(otp_on_screen_emails=f" {OWNER_EMAIL.upper()} , demo@rada.example ")
    )
    with caplog.at_level(logging.DEBUG):
        listed = await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})
        other = await client.post("/auth/otp/send", json={"email": OTHER_OWNER_EMAIL})
    code = listed.json()["code"]
    assert listed.status_code == 202 and code in world.email.sent[0].body_text
    assert other.json() == {"status": "sent_if_registered"} and len(world.email.sent) == 2
    assert code not in caplog.text and "otp_send on_screen recipient_hash=" in caplog.text
    r = await client.post("/auth/otp/verify", json={"email": OWNER_EMAIL, "code": code})
    assert r.status_code == 200 and r.json()["kind"] == "web"


async def test_on_screen_all_returns_the_code_for_any_registered_email(client, world):
    world.identity.otp.on_screen_all = True
    listed = await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})
    other = await client.post("/auth/otp/send", json={"email": OTHER_OWNER_EMAIL})
    assert listed.status_code == other.status_code == 202
    owner_code, other_code = listed.json()["code"], other.json()["code"]
    assert owner_code in world.email.sent[0].body_text
    assert other_code in world.email.sent[1].body_text
    r = await client.post("/auth/otp/verify", json={"email": OTHER_OWNER_EMAIL, "code": other_code})
    assert r.status_code == 200


async def test_on_screen_all_still_sends_nothing_and_no_code_for_an_unknown_email(client, world):
    world.identity.otp.on_screen_all = True
    r = await client.post("/auth/otp/send", json={"email": "unknown@rada.example"})
    assert r.status_code == 202 and r.json() == {"status": "sent_if_registered"}
    assert world.email.sent == []


async def test_step_up_on_screen_all_shows_the_code_to_any_user(client, world):
    tokens = await otp_login(client, world)
    world.identity.stepup.on_screen_all = True
    listed = await client.post("/auth/step-up/send", headers=bearer(tokens))
    code = listed.json()["code"]
    assert listed.status_code == 202 and code in world.email.sent[-1].body_text
    r = await client.post("/auth/step-up", headers=bearer(tokens), json={"method": "email_code", "code": code})
    assert r.status_code == 200


async def test_otp_login_then_me(client, world):
    tokens = await otp_login(client, world)
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 900 and tokens["kind"] == "web"
    r = await client.get("/me", headers=bearer(tokens))
    assert r.status_code == 200
    me = r.json()
    assert me["role"] == "owner" and me["tenant_id"] == str(world.t1) and "team_manage" in me["permissions"]
    assert r.headers["cache-control"] == "no-store"


async def test_wrong_code_401_and_lock_429_with_retry_after_uniform_for_unknown_email(client, world):
    for email in (OWNER_EMAIL, "unknown@rada.example"):
        await client.post("/auth/otp/send", json={"email": email})
        bodies = []
        for _ in range(4):
            r = await client.post("/auth/otp/verify", json={"email": email, "code": "000000"})
            assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
            bodies.append(r.json()["error"]["code"])
        assert bodies == ["invalid_code"] * 4
        r = await client.post("/auth/otp/verify", json={"email": email, "code": "000000"})
        assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_attempts"
        assert r.headers["retry-after"] == "1800"


@pytest.mark.parametrize("app", ["web", "mobile"])
async def test_a_staff_only_account_hears_it_is_staff_only_after_a_right_code(client, world, app):
    assert (await client.post("/auth/otp/send", json={"email": STAFF_EMAIL})).status_code == 202
    code = email_code(world)
    wrong = "111111" if code == "000000" else "000000"
    r = await client.post("/auth/otp/verify", json={"email": STAFF_EMAIL, "code": wrong, "client": app})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_code"
    r = await client.post("/auth/otp/verify", json={"email": STAFF_EMAIL, "code": code, "client": app})
    assert r.status_code == 403 and r.json()["error"]["code"] == "staff_account"
    assert not [s for s in world.store.sessions.values() if s.user_id == world.staff]


async def test_naming_the_app_sends_a_staff_only_account_a_notice_and_the_same_202(client, world):
    sent_before = len(world.email.sent)
    r = await client.post("/auth/otp/send", json={"email": STAFF_EMAIL, "app": "owner"})
    unknown = await client.post("/auth/otp/send", json={"email": "nobody@rada.example", "app": "owner"})
    assert r.status_code == unknown.status_code == 202 and r.json() == unknown.json()
    notice = world.email.sent[sent_before:]
    assert len(notice) == 1 and notice[0].subject == "Rada — No sign-in code sent"


async def test_naming_the_app_refuses_a_code_for_another_app_at_the_session_step(client, world):
    assert (await client.post("/auth/otp/send", json={"email": STAFF_EMAIL})).status_code == 202
    code = email_code(world)
    r = await client.post("/auth/otp/verify", json={"email": STAFF_EMAIL, "code": code, "app": "fundi"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "app_access_missing"
    assert not [s for s in world.store.sessions.values() if s.user_id == world.staff]
    bad = await client.post("/auth/otp/send", json={"email": STAFF_EMAIL, "app": "office"})
    assert bad.status_code == 400


async def test_a_staff_account_that_also_owns_signs_in_to_the_owner_app(client, world):
    world.store.seed_user(
        "staff",
        email="both@rada.example",
        role="ops",
        also=[("owner_user", None)],
        memberships=[(world.t1, "member", None)],
    )
    tokens = await otp_login(client, world, email="both@rada.example")
    assert tokens["kind"] == "web"


async def test_missing_malformed_and_revoked_tokens_are_uniform_401(client, world):
    tokens = await otp_login(client, world)
    cases = [
        {},
        {"Authorization": "Bearer"},
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer rada_at_" + "a" * 43},
        {"Authorization": f"Bearer {tokens['refresh_token']}"},
    ]
    for headers in cases:
        r = await client.get("/me", headers=headers)
        assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated", headers
    r = await client.delete("/sessions", headers=bearer(tokens))
    assert r.status_code == 204
    r = await client.get("/me", headers=bearer(tokens))
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"


async def test_refresh_rotation_and_reuse(client, world):
    tokens = await otp_login(client, world)
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200
    new = r.json()
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_refresh"
    r = await client.get("/me", headers=bearer(new))
    assert r.status_code == 401
    r = await client.post("/auth/refresh", json={"refresh_token": "not-a-token"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid"


async def test_sessions_list_and_revoke_one(client, world):
    a = await otp_login(client, world)
    b = await otp_login(client, world)
    r = await client.get("/sessions", headers=bearer(a))
    items = r.json()["items"]
    assert len(items) == 2 and sum(1 for s in items if s["current"]) == 1
    assert all("hash" not in k for s in items for k in s)
    r = await client.delete(f"/sessions/{b['session_id']}", headers=bearer(a))
    assert r.status_code == 204
    r = await client.delete(f"/sessions/{b['session_id']}", headers=bearer(a))
    assert r.status_code == 404
    r = await client.delete(f"/sessions/{uuid4()}", headers=bearer(a))
    assert r.status_code == 404
    assert (await client.get("/me", headers=bearer(b))).status_code == 401


async def test_staff_login_uniform_401_and_email_otp_required(client, world):
    a = await client.post("/auth/staff/login", json={"email": "nobody@rada.example", "password": STAFF_PASSWORD})
    b = await client.post("/auth/staff/login", json={"email": STAFF_EMAIL, "password": "definitely wrong one"})
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["code"] == b.json()["error"]["code"] == "invalid_credentials"
    r = await client.post("/auth/staff/login", json={"email": STAFF_EMAIL, "password": STAFF_PASSWORD})
    assert r.status_code == 200 and r.json()["totp_required"] is True
    login_token = r.json()["login_token"]
    assert (await client.get("/me", headers={"Authorization": f"Bearer {login_token}"})).status_code == 401
    code = email_code(world)
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    r = await client.post("/auth/staff/totp", json={"login_token": login_token, "code": wrong})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_code"
    r = await client.post("/auth/staff/totp", json={"login_token": login_token, "code": code})
    assert r.status_code == 200 and r.json()["kind"] == "staff"
    me = await client.get("/me", headers=bearer(r.json()))
    assert me.json()["kind"] == "staff" and me.json()["role"] == "ops"


async def test_password_only_staff_login_answers_with_the_session(client, world):
    world.store.users[world.staff].password_only = True
    r = await client.post("/auth/staff/login", json={"email": STAFF_EMAIL, "password": "definitely wrong one"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"
    r = await client.post("/auth/staff/login", json={"email": STAFF_EMAIL, "password": STAFF_PASSWORD})
    assert r.status_code == 200
    body = r.json()
    assert body["totp_required"] is False and body["kind"] == "staff" and "login_token" not in body
    me = await client.get("/me", headers=bearer(body))
    assert me.status_code == 200 and me.json()["kind"] == "staff"


async def test_step_up_send_shows_the_code_only_to_an_on_screen_email(client, world, caplog):
    tokens = await otp_login(client, world)
    unlisted = await client.post("/auth/step-up/send", headers=bearer(tokens))
    assert unlisted.status_code == 202 and unlisted.json() == {"status": "sent_if_registered"}
    world.identity.stepup.on_screen_emails = on_screen_emails(make_settings(otp_on_screen_emails=OWNER_EMAIL))
    with caplog.at_level(logging.DEBUG):
        listed = await client.post("/auth/step-up/send", headers=bearer(tokens))
    code = listed.json()["code"]
    assert listed.status_code == 202 and code in world.email.sent[-1].body_text
    assert code not in caplog.text and "step_up_send on_screen recipient_hash=" in caplog.text
    r = await client.post("/auth/step-up", headers=bearer(tokens), json={"method": "email_code", "code": code})
    assert r.status_code == 200


async def test_step_up_flow_and_gate(client, world):
    tokens = await otp_login(client, world)
    r = await client.post(f"/vehicles/{world.v1}/payment-target", json={"till": "123456"}, headers=bearer(tokens))
    assert r.status_code == 403 and r.json()["error"]["code"] == "step_up_required"
    r = await client.post("/auth/step-up/send", headers=bearer(tokens))
    assert r.status_code == 202
    code = email_code(world)
    r = await client.post("/auth/step-up", json={"method": "email_code", "code": code}, headers=bearer(tokens))
    assert r.status_code == 200 and "until" in r.json()
    r = await client.post(f"/vehicles/{world.v1}/payment-target", json={"till": "123456"}, headers=bearer(tokens))
    assert r.status_code == 204
    world.clock.advance(minutes=6)
    r = await client.post(f"/vehicles/{world.v1}/payment-target", json={"till": "123456"}, headers=bearer(tokens))
    assert r.status_code == 403 and r.json()["error"]["code"] == "step_up_required"


async def test_cooling_period_blocks_till_change_after_device_registration(client, world):
    tokens = await otp_login(client, world)
    r = await client.post("/devices/register", json={"name": "phone", "platform": "android"}, headers=bearer(tokens))
    assert r.status_code == 200 and r.json()["device_secret"].startswith("rada_ds_")
    await client.post("/auth/step-up/send", headers=bearer(tokens))
    code = email_code(world)
    await client.post("/auth/step-up", json={"method": "email_code", "code": code}, headers=bearer(tokens))
    r = await client.post(f"/vehicles/{world.v1}/payment-target", json={"till": "123456"}, headers=bearer(tokens))
    assert r.status_code == 403 and r.json()["error"]["code"] == "cooling_period"


async def test_pin_lockout_always_204_and_revokes_device_sessions(client, world):
    web = await otp_login(client, world, trusted=True)
    reg = (
        await client.post("/devices/register", json={"name": "phone", "platform": "ios"}, headers=bearer(web))
    ).json()
    world.clock.advance(hours=1)
    mobile = await otp_login(
        client, world, client="mobile", device_id=reg["device_id"], device_secret=reg["device_secret"]
    )
    assert mobile["kind"] == "mobile"
    r = await client.post("/auth/pin/lockout", json={"device_id": str(uuid4()), "device_secret": reg["device_secret"]})
    assert r.status_code == 204
    r = await client.post(
        "/auth/pin/lockout", json={"device_id": reg["device_id"], "device_secret": reg["device_secret"]}
    )
    assert r.status_code == 204
    assert (await client.get("/me", headers=bearer(mobile))).status_code == 401
    r = await client.post(
        "/auth/refresh",
        json={"refresh_token": mobile["refresh_token"]},
        headers={"X-Device-Secret": reg["device_secret"]},
    )
    assert r.status_code == 401
    r = await client.post("/auth/refresh", json={"refresh_token": web["refresh_token"]})
    assert r.status_code == 200 and r.json()["kind"] == "web"


async def test_mobile_refresh_needs_device_secret_header(client, world):
    web = await otp_login(client, world)
    reg = (
        await client.post("/devices/register", json={"name": "phone", "platform": "ios"}, headers=bearer(web))
    ).json()
    world.clock.advance(hours=1)
    mobile = await otp_login(
        client, world, client="mobile", device_id=reg["device_id"], device_secret=reg["device_secret"]
    )
    r = await client.post("/auth/refresh", json={"refresh_token": mobile["refresh_token"]})
    assert r.status_code == 401
    r = await client.post(
        "/auth/refresh",
        json={"refresh_token": mobile["refresh_token"]},
        headers={"X-Device-Secret": reg["device_secret"]},
    )
    assert r.status_code == 200 and r.json()["kind"] == "mobile"


async def test_support_grant_reads_are_audited(client, world):
    owner = await otp_login(client, world)
    r = await client.post("/support-grants", headers=bearer(owner))
    assert r.status_code == 403 and r.json()["error"]["code"] == "step_up_required"
    await client.post("/auth/step-up/send", headers=bearer(owner))
    code = email_code(world)
    await client.post("/auth/step-up", json={"method": "email_code", "code": code}, headers=bearer(owner))
    r = await client.post("/support-grants", headers=bearer(owner))
    assert r.status_code == 200
    staff = await staff_login(client, world)
    r = await client.get(f"/vehicles/{world.v1}", headers=bearer(staff, world.t1))
    assert r.status_code == 200 and r.json()["plate"] == "KDK 412B"
    views = [m for a, w, m in world.store.audit if w == "tenancy.support_view"]
    assert views and views[-1]["what"] == "GET /vehicles/{vehicle_id}"
    r = await client.post(f"/vehicles/{world.v1}/payment-target", json={"till": "1"}, headers=bearer(staff, world.t1))
    assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied"
    r = await client.delete("/support-grants/current", headers=bearer(owner))
    assert r.status_code == 204
    r = await client.get(f"/vehicles/{world.v1}", headers=bearer(staff, world.t1))
    assert r.status_code == 403 and r.json()["error"]["code"] == "tenant_forbidden"
    manager = await otp_login(client, world, email=MEMBER_EMAIL)
    r = await client.post("/support-grants", headers=bearer(manager))
    assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied"


async def test_tokens_never_in_urls(client, world):
    tokens = await otp_login(client, world)
    r = await client.get("/me", params={"access_token": tokens["access_token"]})
    assert r.status_code == 401
    r = await client.get("/me", params={"token": tokens["access_token"]})
    assert r.status_code == 401


async def test_other_tenant_owner_cannot_select_my_tenant(client, world):
    other = await otp_login(client, world, email=OTHER_OWNER_EMAIL)
    r = await client.get("/me", headers=bearer(other, world.t1))
    assert r.status_code == 403 and r.json()["error"]["code"] == "tenant_forbidden"
    r = await client.get("/me", headers=bearer(other, world.t2))
    assert r.status_code == 200 and r.json()["tenant_id"] == str(world.t2)


async def _mobile_session(client, world, email=OWNER_EMAIL):
    web = await otp_login(client, world, email=email)
    reg = (
        await client.post("/devices/register", json={"name": "phone", "platform": "android"}, headers=bearer(web))
    ).json()
    world.clock.advance(hours=1)
    mobile = await otp_login(
        client, world, email=email, client="mobile", device_id=reg["device_id"], device_secret=reg["device_secret"]
    )
    return await _refreshed(client, web), reg, mobile


async def _refreshed(client, session, device_secret=None):
    headers = {"X-Device-Secret": device_secret} if device_secret else {}
    r = await client.post("/auth/refresh", json={"refresh_token": session["refresh_token"]}, headers=headers)
    assert r.status_code == 200
    return r.json()


def _expo_token():
    return f"ExponentPushToken[{uuid4().hex[:22]}]"


async def test_push_token_is_set_only_from_the_callers_own_mobile_session(client, world):
    web, reg, mobile = await _mobile_session(client, world)
    token = _expo_token()
    assert (await client.put("/me/push-token", json={"token": token})).status_code == 401
    r = await client.put("/me/push-token", json={"token": token}, headers=bearer(web))
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_mobile_session"
    for body in ({"token": "https://evil.example/x"}, {"token": "ExponentPushToken[]"}, {}):
        assert (await client.put("/me/push-token", json=body, headers=bearer(mobile))).status_code == 400
    r = await client.put("/me/push-token", json={"token": token, "device_id": str(uuid4())}, headers=bearer(mobile))
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid"
    for _ in range(2):
        assert (await client.put("/me/push-token", json={"token": token}, headers=bearer(mobile))).status_code == 204
    assert world.store.push_tokens == {UUID(reg["device_id"]): token}
    assert [w for _, w, _ in world.store.audit].count("identity.push_token_set") == 1


async def test_push_token_moves_to_the_phone_that_sends_it_and_clears_on_sign_out(client, world):
    _, mine, owner = await _mobile_session(client, world)
    _, theirs, other = await _mobile_session(client, world, email=OTHER_OWNER_EMAIL)
    owner = await _refreshed(client, owner, mine["device_secret"])
    token = _expo_token()
    assert (await client.put("/me/push-token", json={"token": token}, headers=bearer(owner))).status_code == 204
    assert (await client.put("/me/push-token", json={"token": token}, headers=bearer(other))).status_code == 204
    assert world.store.push_tokens == {UUID(theirs["device_id"]): token}
    moved = [m for _, w, m in world.store.audit if w == "identity.push_token_set"][-1]
    assert moved["moved_from"] == mine["device_id"]
    assert (await client.delete("/me/push-token")).status_code == 401
    for _ in range(2):
        assert (await client.delete("/me/push-token", headers=bearer(other))).status_code == 204
    assert world.store.push_tokens == {}
    assert [w for _, w, _ in world.store.audit].count("identity.push_token_cleared") == 1
