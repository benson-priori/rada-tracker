"""The public first-password link routes: the check names the account, the redeem sets the password once, every dead
link answers one way, a token is limited on its own, and no token reaches the log."""

import logging
import re
from datetime import timedelta
from uuid import uuid4

import pytest

from rada.identity.actor import Actor
from rada.identity.tokens import new_token
from tests.security.conftest import email_code

NEW_EMAIL = "frank@rada.example"
NEW_PASSWORD = "a long first passphrase 2026"
IP = {"X-Real-IP": "41.90.1.9"}


@pytest.fixture
def newcomer(world):
    return world.store.seed_user("staff", email=NEW_EMAIL, role="ops", name="Frank")


async def send_link(world, user) -> str:
    boss = world.store.seed_user("staff", email=f"boss-{uuid4().hex[:6]}@rada.example", role="super")
    actor = Actor(
        user_id=boss,
        kind="staff",
        session_id=uuid4(),
        role="super",
        stepped_up_until=world.clock.now() + timedelta(minutes=5),
    )
    world.identity.staff_links.office_app_url = "https://office.rada.example"
    await world.identity.staff_password_link_send(actor, user)
    m = re.search(r"#(rada_pl_[A-Za-z0-9_-]{43})\b", world.email.sent[-1].body_text)
    assert m is not None
    return m.group(1)


async def test_the_link_names_the_account_sets_the_password_once_and_sign_in_follows(client, world, newcomer):
    token = await send_link(world, newcomer)
    r = await client.post("/auth/staff/password-link/check", json={"token": token}, headers=IP)
    assert r.status_code == 200, r.text
    assert r.json()["email"] == NEW_EMAIL and r.json()["name"] == "Frank"
    r = await client.post(
        "/auth/staff/password-link/redeem", json={"token": token, "password": NEW_PASSWORD}, headers=IP
    )
    assert r.status_code == 204, r.text
    r = await client.post(
        "/auth/staff/password-link/redeem", json={"token": token, "password": NEW_PASSWORD}, headers=IP
    )
    assert r.status_code == 404 and r.json()["error"]["code"] == "link_invalid"
    r = await client.post("/auth/staff/login", json={"email": NEW_EMAIL, "password": NEW_PASSWORD}, headers=IP)
    assert r.status_code == 200 and "login_token" in r.json()
    r = await client.post(
        "/auth/staff/totp", json={"login_token": r.json()["login_token"], "code": email_code(world)}, headers=IP
    )
    assert r.status_code == 200 and r.json()["kind"] == "staff"


async def test_an_unknown_link_and_a_used_one_answer_alike(client, world, newcomer):
    unknown = await client.post("/auth/staff/password-link/check", json={"token": new_token("pl")}, headers=IP)
    token = await send_link(world, newcomer)
    await send_link(world, newcomer)
    voided = await client.post("/auth/staff/password-link/check", json={"token": token}, headers=IP)
    assert unknown.status_code == voided.status_code == 404
    assert unknown.json()["error"]["code"] == voided.json()["error"]["code"] == "link_invalid"


async def test_a_token_of_another_kind_never_reaches_the_store(client, world):
    r = await client.post("/auth/staff/password-link/check", json={"token": new_token("lt")}, headers=IP)
    assert r.status_code == 400


async def test_a_short_password_is_refused_before_the_link_is_spent(client, world, newcomer):
    token = await send_link(world, newcomer)
    r = await client.post(
        "/auth/staff/password-link/redeem", json={"token": token, "password": "too short"}, headers=IP
    )
    assert r.status_code == 400
    r = await client.post("/auth/staff/password-link/check", json={"token": token}, headers=IP)
    assert r.status_code == 200


async def test_one_token_is_limited_on_its_own(client, world, newcomer):
    token = await send_link(world, newcomer)
    for n in range(10):
        r = await client.post(
            "/auth/staff/password-link/check", json={"token": token}, headers={"X-Real-IP": f"41.90.2.{n}"}
        )
        assert r.status_code == 200, r.text
    r = await client.post("/auth/staff/password-link/check", json={"token": token}, headers={"X-Real-IP": "41.90.3.1"})
    assert r.status_code == 429 and "Retry-After" in r.headers


async def test_no_token_reaches_the_log(client, world, newcomer, caplog):
    caplog.set_level(logging.DEBUG)
    token = await send_link(world, newcomer)
    dead = new_token("pl")
    await client.post("/auth/staff/password-link/check", json={"token": dead}, headers=IP)
    await client.post("/auth/staff/password-link/redeem", json={"token": token, "password": NEW_PASSWORD}, headers=IP)
    assert token not in caplog.text and dead not in caplog.text
    assert "staff_password_link_refused reason=not_open" in caplog.text
