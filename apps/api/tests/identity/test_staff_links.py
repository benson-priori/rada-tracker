"""First-password links for staff: who may send one, what the email carries, one answer for every dead link, single
use, and the password rules of `radactl staff password` on the way in."""

import re
from datetime import timedelta
from uuid import uuid4

import pytest

from rada.adapters.breach.port import BreachCheckTemporary
from rada.core.errors import Conflict, Forbidden, Invalid, NotFound, StepUpRequired
from rada.identity import passwords
from rada.identity.actor import Actor
from rada.identity.errors import TooManyAttempts, Unavailable
from rada.identity.staff_links import SEND_PER_USER_PER_HOUR, StaffPasswordLinks
from rada.identity.tokens import new_token

OFFICE = "https://office.rada.example"
NEW_EMAIL = "frank@rada.example"
NEW_PASSWORD = "a long first passphrase 2026"


@pytest.fixture
def links(store, email, clock, breach):
    return StaffPasswordLinks(store, email, clock, breach, OFFICE)


@pytest.fixture
def boss(store):
    return store.seed_user(
        "staff", email="boss@rada.example", role="super", password_hash=passwords.hash_password("x" * 20)
    )


@pytest.fixture
def newcomer(store):
    return store.seed_user("staff", email=NEW_EMAIL, role="ops", name="Frank")


def stepped_up(store, clock, user, role="super"):
    return Actor(
        user_id=user, kind="staff", session_id=uuid4(), role=role, stepped_up_until=clock.now() + timedelta(minutes=5)
    )


def token_in(email_gw) -> str:
    m = re.search(r"/set-password#(rada_pl_[A-Za-z0-9_-]{43})\b", email_gw.sent[-1].body_text)
    assert m is not None
    return m.group(1)


async def test_the_link_goes_to_the_staff_users_own_inbox_and_never_back(links, store, email, clock, boss, newcomer):
    sent = await links.send(stepped_up(store, clock, boss), newcomer)
    assert email.sent[-1].to == NEW_EMAIL
    assert sent.sent_to == "fr***@rada.example"
    assert sent.expires_at == clock.now() + timedelta(hours=24)
    token = token_in(email)
    assert f"{OFFICE}/set-password#{token}" in email.sent[-1].body_html
    assert token not in repr(sent)
    assert "identity.staff_password_link_issued" in [what for _, what, _ in store.audit]


async def test_only_a_stepped_up_staff_manager_sends_one(links, store, clock, boss, newcomer):
    with pytest.raises(Forbidden):
        await links.send(stepped_up(store, clock, boss, role="ops"), newcomer)
    cold = Actor(user_id=boss, kind="staff", session_id=uuid4(), role="super")
    with pytest.raises(StepUpRequired):
        await links.send(cold, newcomer)


async def test_a_staff_user_with_a_password_gets_no_link(links, store, clock, boss):
    with pytest.raises(Conflict) as e:
        await links.send(stepped_up(store, clock, boss), boss)
    assert e.value.code == "password_set"


async def test_no_office_address_sends_nothing(store, email, clock, breach, boss, newcomer):
    unset = StaffPasswordLinks(store, email, clock, breach, None)
    with pytest.raises(Unavailable) as e:
        await unset.send(stepped_up(store, clock, boss), newcomer)
    assert e.value.code == "office_app_url_unset" and email.sent == []


async def test_an_email_that_cannot_go_says_so(links, store, email, clock, boss, newcomer):
    email.fail_next("permanent")
    with pytest.raises(Invalid) as e:
        await links.send(stepped_up(store, clock, boss), newcomer)
    assert e.value.code == "email_undeliverable"
    for ours in ("temporary", "refused"):
        email.fail_next(ours)
        with pytest.raises(Unavailable) as e:
            await links.send(stepped_up(store, clock, boss), newcomer)
        assert e.value.code == "email_unavailable"


async def test_sends_to_one_person_are_limited_each_hour(links, store, clock, boss, newcomer):
    actor = stepped_up(store, clock, boss)
    for _ in range(SEND_PER_USER_PER_HOUR):
        await links.send(actor, newcomer)
    with pytest.raises(TooManyAttempts):
        await links.send(actor, newcomer)


async def test_the_link_names_the_account_then_sets_the_password_once(links, store, email, clock, boss, newcomer):
    await links.send(stepped_up(store, clock, boss), newcomer)
    token = token_in(email)
    holder = await links.check(token)
    assert (holder.user_id, holder.email, holder.name) == (newcomer, NEW_EMAIL, "Frank")
    assert await links.redeem(token, NEW_PASSWORD) == newcomer
    assert passwords.verify_password(store.users[newcomer].password_hash, NEW_PASSWORD)[0]
    with pytest.raises(NotFound) as e:
        await links.redeem(token, "another long passphrase 2026")
    assert e.value.code == "link_invalid"


async def test_every_dead_link_answers_alike(links, store, email, clock, boss, newcomer):
    actor = stepped_up(store, clock, boss)
    await links.send(actor, newcomer)
    first = token_in(email)
    await links.send(actor, newcomer)
    second = token_in(email)
    codes = []
    for token in (first, new_token("pl"), new_token("lt"), "rada_pl_short"):
        with pytest.raises(NotFound) as e:
            await links.check(token)
        codes.append(e.value.code)
    clock.advance(hours=25)
    with pytest.raises(NotFound) as e:
        await links.check(second)
    codes.append(e.value.code)
    assert set(codes) == {"link_invalid"}


async def test_a_refused_password_leaves_the_link_open(links, store, email, clock, breach, boss, newcomer):
    await links.send(stepped_up(store, clock, boss), newcomer)
    token = token_in(email)
    with pytest.raises(Invalid) as e:
        await links.redeem(token, "frank-is-my-name-2026")
    assert e.value.code == "password_contains_email"
    with pytest.raises(Invalid) as e:
        await links.redeem(token, "password123456")
    assert e.value.code == "password_breached"
    breach.fail = BreachCheckTemporary("http_503", "hibp is down")
    with pytest.raises(Unavailable) as e:
        await links.redeem(token, NEW_PASSWORD)
    assert e.value.code == "breach_check_unavailable"
    assert store.users[newcomer].password_hash is None
    breach.fail = None
    assert await links.redeem(token, NEW_PASSWORD) == newcomer


async def test_a_password_set_meanwhile_closes_the_link(links, store, email, clock, boss, newcomer):
    await links.send(stepped_up(store, clock, boss), newcomer)
    token = token_in(email)
    store.users[newcomer].password_hash = passwords.hash_password("set on the host 2026")
    with pytest.raises(NotFound) as e:
        await links.redeem(token, NEW_PASSWORD)
    assert e.value.code == "link_invalid"
