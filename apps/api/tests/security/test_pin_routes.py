"""PIN sign-in on an enrolled phone: first PIN, sign-in, lock after wrong tries, and the email-code reset."""

import asyncio
import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from rada.adapters.sms.wording import SeedWordings
from rada.identity import pin_signin
from rada.identity.memory_store import MemoryIdentityStore
from rada.identity.service import Identity
from rada.identity.testing import FakeClock, FakeSms
from rada.identity.tokens import new_token
from tests.security.conftest import (
    OTHER_OWNER_EMAIL,
    OWNER_EMAIL,
    bearer,
    email_code,
    make_settings,
    otp_login,
)

PINS = json.loads(
    (
        Path(__file__).resolve().parents[4] / "apps" / "frontend" / "packages" / "contracts" / "vectors" / "pins.json"
    ).read_text(encoding="utf-8")
)
FIRST, SECOND = PINS["fine"][0], PINS["fine"][1]
UNKNOWN_EMAIL = "unknown@rada.example"
MASKED_OWNER_EMAIL = "ow***@rada.example"


async def _register(client, web):
    r = await client.post("/devices/register", json={"name": "phone", "platform": "android"}, headers=bearer(web))
    assert r.status_code == 200, r.text
    return r.json()


async def _sign_in_on(client, world, phone, email=OWNER_EMAIL):
    return await otp_login(
        client, world, email=email, client="mobile", device_id=phone["device_id"], device_secret=phone["device_secret"]
    )


async def _refreshed(client, session, device_secret=None):
    headers = {"X-Device-Secret": device_secret} if device_secret else {}
    r = await client.post("/auth/refresh", json={"refresh_token": session["refresh_token"]}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def _enrolled(client, world, email=OWNER_EMAIL):
    web = await otp_login(client, world, email=email)
    phone = await _register(client, web)
    world.clock.advance(hours=1, seconds=1)
    mobile = await _sign_in_on(client, world, phone, email)
    return await _refreshed(client, web), phone, mobile


async def _with_pin(client, world, pin=FIRST):
    web, phone, mobile = await _enrolled(client, world)
    assert (await client.put("/me/pin", json={"pin": pin}, headers=bearer(mobile))).status_code == 204
    return web, phone, mobile


async def _pin(client, phone, pin, ip="41.90.1.2"):
    body = {"device_id": phone["device_id"], "device_secret": phone["device_secret"], "pin": pin}
    return await client.post("/auth/pin/verify", json=body, headers={"X-Real-IP": ip})


def _held(phone):
    return {"device_id": phone["device_id"], "device_secret": phone["device_secret"]}


def _code(world):
    return email_code(world)


def _other_than(code):
    return f"{(int(code) + 1) % 1_000_000:06d}"


def _error(r):
    return r.status_code, r.json()["error"]["code"]


async def test_the_first_pin_is_set_once_from_the_callers_own_phone_and_stored_only_as_argon2id(client, world):
    web, _, mobile = await _enrolled(client, world)
    assert (await client.get("/me/pin", headers=bearer(mobile))).json() == {
        "set": False,
        "code_email": MASKED_OWNER_EMAIL,
    }
    assert (await client.put("/me/pin", json={"pin": FIRST})).status_code == 401
    assert _error(await client.put("/me/pin", json={"pin": FIRST}, headers=bearer(web))) == (403, "not_mobile_session")
    for pin in PINS["easy"]:
        assert _error(await client.put("/me/pin", json={"pin": pin}, headers=bearer(mobile))) == (400, "pin_too_easy")
    for pin in PINS["invalid"]:
        assert (await client.put("/me/pin", json={"pin": pin}, headers=bearer(mobile))).status_code == 400, pin
    r = await client.put("/me/pin", json={"pin": FIRST, "user_id": str(world.other)}, headers=bearer(mobile))
    assert _error(r) == (400, "invalid")
    assert world.store.pins == {}
    assert (await client.put("/me/pin", json={"pin": FIRST}, headers=bearer(mobile))).status_code == 204
    for token in (mobile, web):
        r = await client.get("/me/pin", headers=bearer(token))
        assert r.json() == {"set": True, "code_email": MASKED_OWNER_EMAIL}
        # The screen that offers to email a code names the address, so the route must hand over the mask and never
        # the address itself: a phone that can read it back is a phone that can leak it.
        assert OWNER_EMAIL not in r.text
    r = await client.put("/me/pin", json={"pin": SECOND}, headers=bearer(mobile))
    assert _error(r) == (409, "pin_already_set")
    stored = world.store.pins[world.owner].pin_hash
    assert stored.startswith("$argon2id$") and FIRST not in stored
    assert [w for _, w, _ in world.store.audit].count("identity.pin_set") == 1


async def test_a_right_pin_opens_a_mobile_session_on_that_phone(client, world):
    _, phone, _ = await _with_pin(client, world)
    r = await _pin(client, phone, FIRST)
    assert r.status_code == 200 and r.json()["kind"] == "mobile"
    me = await client.get("/me", headers=bearer(r.json()))
    assert me.status_code == 200 and me.json()["device_id"] == phone["device_id"]
    again = await _refreshed(client, r.json(), phone["device_secret"])
    assert again["kind"] == "mobile"


async def test_three_wrong_pins_lock_pin_sign_in_for_the_configured_time(client, world):
    _, phone, _ = await _with_pin(client, world)
    for _ in range(2):
        r = await _pin(client, phone, SECOND)
        assert _error(r) == (401, "invalid_pin") and r.headers["www-authenticate"] == "Bearer"
    r = await _pin(client, phone, SECOND)
    assert _error(r) == (429, "pin_locked") and r.headers["retry-after"] == "900"
    r = await _pin(client, phone, FIRST)
    assert _error(r) == (429, "pin_locked") and r.headers["retry-after"] == "900"
    world.clock.advance(seconds=899)
    r = await _pin(client, phone, FIRST)
    assert _error(r) == (429, "pin_locked") and r.headers["retry-after"] == "1"
    world.clock.advance(seconds=1)
    assert (await _pin(client, phone, FIRST)).status_code == 200
    assert [a["rule"] for a in world.store.alerts].count("pin_locked") == 1


async def test_a_right_pin_clears_the_wrong_count(client, world):
    _, phone, _ = await _with_pin(client, world)
    for _ in range(2):
        assert _error(await _pin(client, phone, SECOND)) == (401, "invalid_pin")
    assert (await _pin(client, phone, FIRST)).status_code == 200
    for _ in range(2):
        assert _error(await _pin(client, phone, SECOND)) == (401, "invalid_pin")


async def test_parallel_wrong_pins_never_check_more_than_the_limit(client, world, monkeypatch):
    _, phone, _ = await _with_pin(client, world)
    checked = []
    real = pin_signin.verify_pin

    async def counting(stored_hash, pin):
        checked.append(pin)
        return await real(stored_hash, pin)

    monkeypatch.setattr(pin_signin, "verify_pin", counting)
    answers = await asyncio.gather(*(_pin(client, phone, SECOND) for _ in range(8)))
    assert {_error(r) for r in answers} <= {(401, "invalid_pin"), (429, "pin_locked")}
    assert sum(r.status_code == 429 for r in answers) >= 5
    assert len(checked) == 3 and world.store.pins[world.owner].wrong == 3
    assert _error(await _pin(client, phone, FIRST)) == (429, "pin_locked")


async def test_pin_sign_in_refuses_anything_but_the_phones_own_secret_and_says_why_only_to_it(client, world):
    _, phone, mobile = await _enrolled(client, world)
    stranger = {"device_id": str(uuid4()), "device_secret": new_token("ds")}
    wrong_secret = {"device_id": phone["device_id"], "device_secret": new_token("ds")}
    for device in (stranger, wrong_secret):
        r = await _pin(client, device, FIRST)
        assert _error(r) == (401, "invalid_device") and r.headers["www-authenticate"] == "Bearer"
    assert _error(await _pin(client, phone, FIRST)) == (409, "pin_not_set")
    assert (await client.put("/me/pin", json={"pin": FIRST}, headers=bearer(mobile))).status_code == 204
    body = {"device_id": phone["device_id"], "device_secret": phone["device_secret"]}
    assert (await client.post("/auth/pin/lockout", json=body)).status_code == 204
    assert _error(await _pin(client, phone, FIRST)) == (401, "phone_locked")
    assert _error(await _pin(client, wrong_secret, FIRST)) == (401, "invalid_device")
    for bad in ("12a4", "123", ""):
        assert (await _pin(client, phone, bad)).status_code == 400
    assert world.store.pins[world.owner].wrong == 0


async def test_a_reset_sets_a_new_pin_ends_the_lock_and_signs_out_everything_else(client, world):
    web = await otp_login(client, world)
    mine, theirs = await _register(client, web), await _register(client, web)
    world.clock.advance(hours=1, seconds=1)
    here = await _sign_in_on(client, world, mine)
    there = await _sign_in_on(client, world, theirs)
    assert (await client.put("/me/pin", json={"pin": FIRST}, headers=bearer(here))).status_code == 204
    tokens = {}
    for session, phone in ((here, mine), (there, theirs)):
        tokens[phone["device_id"]] = f"ExponentPushToken[{uuid4().hex[:22]}]"
        r = await client.put("/me/push-token", json={"token": tokens[phone["device_id"]]}, headers=bearer(session))
        assert r.status_code == 204
    world.clock.advance(hours=1, seconds=1)
    web = await _refreshed(client, web)
    here = await _refreshed(client, here, mine["device_secret"])
    there = await _refreshed(client, there, theirs["device_secret"])
    for _ in range(3):
        await _pin(client, theirs, SECOND)
    assert _error(await _pin(client, theirs, FIRST)) == (429, "pin_locked")

    assert (await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})).status_code == 202
    code = _code(world)
    body = {"email": OWNER_EMAIL.upper(), "device_id": mine["device_id"], "device_secret": mine["device_secret"]}
    r = await client.post("/auth/pin/reset", json={**body, "code": code, "pin": "1984"})
    assert _error(r) == (400, "pin_too_easy")
    r = await client.post("/auth/pin/reset", json={**body, "code": _other_than(code), "pin": SECOND})
    assert _error(r) == (401, "invalid_code")
    r = await client.post("/auth/pin/reset", json={**body, "code": code, "pin": SECOND})
    assert r.status_code == 200, r.text
    reset = r.json()
    assert reset["kind"] == "mobile" and reset["others_signed_out"] == 2
    me = await client.get("/me", headers=bearer(reset))
    assert me.status_code == 200 and me.json()["device_id"] == mine["device_id"]

    for session, secret in ((web, None), (here, mine["device_secret"]), (there, theirs["device_secret"])):
        assert (await client.get("/me", headers=bearer(session))).status_code == 401
        headers = {"X-Device-Secret": secret} if secret else {}
        r = await client.post("/auth/refresh", json={"refresh_token": session["refresh_token"]}, headers=headers)
        assert r.status_code == 401
    assert world.store.push_tokens == {UUID(mine["device_id"]): tokens[mine["device_id"]]}
    assert _error(await _pin(client, theirs, FIRST)) == (401, "invalid_pin")
    assert (await _pin(client, theirs, SECOND)).status_code == 200
    r = await client.post("/auth/pin/reset", json={**body, "code": code, "pin": SECOND})
    assert _error(r) == (401, "invalid_code")
    audit = [m for _, w, m in world.store.audit if w == "identity.pin_reset"]
    assert audit == [{"device_id": mine["device_id"], "sessions_ended": 2, "push_tokens_removed": 1}]


async def test_a_reset_needs_the_users_own_active_phone_and_still_spends_the_code(client, world):
    _, mine, _ = await _with_pin(client, world)
    _, theirs, _ = await _enrolled(client, world, OTHER_OWNER_EMAIL)
    for device in (theirs, {"device_id": mine["device_id"], "device_secret": new_token("ds")}):
        world.clock.advance(seconds=31)
        await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})
        code = _code(world)
        body = {"email": OWNER_EMAIL, "code": code, "pin": SECOND, **_held(device)}
        assert _error(await client.post("/auth/pin/reset", json=body)) == (401, "invalid_device")
        body = {**body, **_held(mine)}
        assert _error(await client.post("/auth/pin/reset", json=body)) == (401, "invalid_code")
    assert (await _pin(client, mine, FIRST)).status_code == 200


async def test_a_right_code_on_a_refused_phone_ends_the_resend_gap(client, world):
    _, mine, _ = await _with_pin(client, world)
    stranger = {"device_id": mine["device_id"], "device_secret": new_token("ds")}
    world.clock.advance(hours=1, seconds=1)
    assert (await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})).status_code == 202
    for route, extra in (("/auth/otp/verify", {"client": "mobile"}), ("/auth/pin/reset", {"pin": SECOND})):
        body = {"email": OWNER_EMAIL, "code": _code(world), **extra, **stranger}
        assert _error(await client.post(route, json=body)) == (401, "invalid_device")
        assert (await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})).status_code == 202


async def test_another_users_active_phone_is_refused_even_with_its_own_secret(client, world):
    _, mine, _ = await _with_pin(client, world)
    _, theirs, _ = await _enrolled(client, world, OTHER_OWNER_EMAIL)
    world.clock.advance(hours=1, seconds=1)
    assert (await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})).status_code == 202
    for route, extra in (("/auth/otp/verify", {"client": "mobile"}), ("/auth/pin/reset", {"pin": SECOND})):
        body = {"email": OWNER_EMAIL, "code": _code(world), **extra}
        assert _error(await client.post(route, json={**body, **_held(theirs)})) == (401, "invalid_device")
        assert _error(await client.post(route, json={**body, **_held(mine)})) == (401, "invalid_code")
        assert (await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})).status_code == 202
    assert (await _pin(client, mine, FIRST)).status_code == 200


async def test_a_wrong_code_or_an_easy_pin_keeps_the_resend_gap_and_the_code(client, world):
    _, mine, _ = await _with_pin(client, world)
    world.clock.advance(seconds=31)
    assert (await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})).status_code == 202
    code = _code(world)
    for wrong in ({"code": _other_than(code), "pin": SECOND}, {"code": code, "pin": PINS["easy"][0]}):
        r = await client.post("/auth/pin/reset", json={"email": OWNER_EMAIL, **wrong, **_held(mine)})
        assert r.status_code in (400, 401)
        assert (await client.post("/auth/otp/send", json={"email": OWNER_EMAIL})).status_code == 429
    body = {"email": OWNER_EMAIL, "code": code, "pin": SECOND, **_held(mine)}
    assert (await client.post("/auth/pin/reset", json=body)).status_code == 200


async def test_a_reset_tells_nothing_about_whether_an_email_is_registered(client, world):
    device = {"device_id": str(uuid4()), "device_secret": new_token("ds")}
    answers = []
    for email in (OWNER_EMAIL, UNKNOWN_EMAIL):
        sent = len(world.email.sent)
        r = await client.post("/auth/otp/send", json={"email": email})
        wrong = _other_than(_code(world)) if len(world.email.sent) > sent else "000000"
        seen = [(r.status_code, r.json())]
        for _ in range(6):
            r = await client.post("/auth/pin/reset", json={"email": email, "code": wrong, "pin": FIRST, **device})
            seen.append((*_error(r), r.headers.get("retry-after")))
        answers.append(seen)
    assert answers[0] == answers[1]
    assert answers[0][-1] == (429, "too_many_attempts", "1800")


def test_the_lock_follows_the_settings_and_refuses_nonsense():
    clock, settings = FakeClock(), make_settings(pin_max_wrong=5, pin_lock_seconds=120)
    identity = Identity(MemoryIdentityStore(clock), FakeSms(), settings, clock=clock, wordings=SeedWordings())
    assert (identity.pins.max_wrong, identity.pins.lock_seconds) == (5, 120)
    assert (make_settings().pin_max_wrong, make_settings().pin_lock_seconds) == (3, 900)
    for bad in ({"pin_max_wrong": 0}, {"pin_max_wrong": 11}, {"pin_lock_seconds": 59}, {"pin_lock_seconds": 86401}):
        with pytest.raises(ValidationError):
            make_settings(**bad)
