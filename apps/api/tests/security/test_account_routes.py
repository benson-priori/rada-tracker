"""Settings routes: the caller's own profile and the phone change, the factor an owner signs in with."""

import logging

import pytest

from rada.core.errors import Forbidden
from tests.security.conftest import MANAGER_PHONE, OWNER_EMAIL, OWNER_PHONE, bearer, email_code, otp_login, staff_login

NEW_PHONE = "+254711222333"


def last_code(world) -> str:
    return world.sms.sent[-1]["body"].split("Rada code: ")[1][:6]


async def stepped_up(client, world, email=OWNER_EMAIL) -> dict:
    tokens = await otp_login(client, world, email=email)
    assert (await client.post("/auth/step-up/send", headers=bearer(tokens))).status_code == 202
    r = await client.post(
        "/auth/step-up", json={"method": "email_code", "code": email_code(world)}, headers=bearer(tokens)
    )
    assert r.status_code == 200, r.text
    return tokens


async def test_profile_is_the_callers_own_and_carries_no_secret(client, world):
    tokens = await otp_login(client, world)
    r = await client.get("/me/profile", headers=bearer(tokens))
    assert r.status_code == 200
    body = r.json()
    assert body["user_id"] == str(world.owner) and body["phone"] == OWNER_PHONE and body["kind"] == "owner_user"
    assert body["has_totp"] is False and body["cooling_until"] is None
    assert not any("hash" in k or "secret" in k for k in body)
    assert (await client.get("/me/profile")).status_code == 401


async def test_phone_change_needs_a_fresh_step_up(client, world):
    tokens = await otp_login(client, world)
    r = await client.post("/me/phone", json={"phone": NEW_PHONE}, headers=bearer(tokens))
    assert r.status_code == 403 and r.json()["error"]["code"] == "step_up_required"


async def test_phone_change_end_to_end_moves_sign_in_to_the_new_number(client, world, caplog):
    caplog.set_level(logging.DEBUG)
    tokens = await stepped_up(client, world)
    r = await client.post("/me/phone", json={"phone": "0711 222 333"}, headers=bearer(tokens))
    assert r.status_code == 202 and r.json() == {"status": "sent_if_available"}
    assert world.sms.sent[-1]["to"] == NEW_PHONE
    code = last_code(world)
    r = await client.post("/me/phone/verify", json={"code": "000000"}, headers=bearer(tokens))
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_code"
    r = await client.post("/me/phone/verify", json={"code": code}, headers=bearer(tokens))
    assert r.status_code == 200, r.text
    assert r.json()["phone"] == NEW_PHONE and r.json()["cooling_until"] is not None
    assert code not in caplog.text
    prof = await client.get("/me/profile", headers=bearer(tokens))
    assert prof.status_code == 200 and prof.json()["phone"] == NEW_PHONE
    assert (await otp_login(client, world, email=OWNER_EMAIL))["kind"] == "web"


async def test_a_taken_number_answers_like_a_free_one_and_sends_nothing(client, world):
    tokens = await stepped_up(client, world)
    sent = len(world.sms.sent)
    r = await client.post("/me/phone", json={"phone": MANAGER_PHONE}, headers=bearer(tokens))
    assert r.status_code == 202 and r.json() == {"status": "sent_if_available"}
    assert len(world.sms.sent) == sent


async def test_the_limit_counts_taken_numbers_too_so_it_is_no_oracle(client, world):
    tokens = await stepped_up(client, world)
    for phone in ("+254711000001", MANAGER_PHONE, "+254711000002"):
        assert (await client.post("/me/phone", json={"phone": phone}, headers=bearer(tokens))).status_code == 202
    for phone in (MANAGER_PHONE, "+254711000003"):
        r = await client.post("/me/phone", json={"phone": phone}, headers=bearer(tokens))
        assert r.status_code == 429 and "retry-after" in r.headers


async def test_cooling_after_a_change_blocks_the_next_one(client, world):
    tokens = await stepped_up(client, world)
    await client.post("/me/phone", json={"phone": NEW_PHONE}, headers=bearer(tokens))
    await client.post("/me/phone/verify", json={"code": last_code(world)}, headers=bearer(tokens))
    world.clock.advance(minutes=6)
    await client.post("/auth/step-up/send", headers=bearer(tokens))
    await client.post("/auth/step-up", json={"method": "email_code", "code": email_code(world)}, headers=bearer(tokens))
    r = await client.post("/me/phone", json={"phone": "+254711999888"}, headers=bearer(tokens))
    assert r.status_code == 403 and r.json()["error"]["code"] == "cooling_period"


async def test_the_store_refuses_a_begin_during_cooling_behind_the_route_guard(client, world):
    tokens = await stepped_up(client, world)
    await client.post("/me/phone", json={"phone": NEW_PHONE}, headers=bearer(tokens))
    await client.post("/me/phone/verify", json={"code": last_code(world)}, headers=bearer(tokens))
    with pytest.raises(Forbidden) as e:
        await world.store.phone_change_begin(world.owner, "+254711999888", "x", 600)
    assert e.value.code == "cooling_period"


async def test_five_wrong_codes_lock_the_change(client, world):
    tokens = await stepped_up(client, world)
    await client.post("/me/phone", json={"phone": NEW_PHONE}, headers=bearer(tokens))
    code = last_code(world)
    for _ in range(4):
        r = await client.post("/me/phone/verify", json={"code": "000000"}, headers=bearer(tokens))
        assert r.status_code == 400
    r = await client.post("/me/phone/verify", json={"code": "000000"}, headers=bearer(tokens))
    assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_attempts"
    r = await client.post("/me/phone/verify", json={"code": code}, headers=bearer(tokens))
    assert r.status_code == 429


async def test_verify_without_a_pending_change_is_an_invalid_code(client, world):
    tokens = await otp_login(client, world)
    r = await client.post("/me/phone/verify", json={"code": "123456"}, headers=bearer(tokens))
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_code"


async def test_staff_cannot_change_a_phone(client, world):
    staff = await staff_login(client, world)
    r = await client.post("/me/phone", json={"phone": NEW_PHONE}, headers=bearer(staff))
    assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied"
    r = await client.post("/me/phone/verify", json={"code": "123456"}, headers=bearer(staff))
    assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied"


async def test_inputs_are_validated_at_the_server(client, world):
    tokens = await stepped_up(client, world)
    for body in ({"phone": "12345"}, {"phone": NEW_PHONE, "user_id": str(world.manager)}, {}):
        r = await client.post("/me/phone", json=body, headers=bearer(tokens))
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid", body
    for body in ({"code": "12345a"}, {"code": "123456", "phone": NEW_PHONE}):
        r = await client.post("/me/phone/verify", json=body, headers=bearer(tokens))
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid", body
