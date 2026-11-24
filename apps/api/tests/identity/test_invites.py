import hashlib
import logging
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from rada.adapters.sms import BudgetExceeded
from rada.adapters.sms.wording import RenderRefused
from rada.core.errors import Forbidden, Invalid, NotFound, StepUpRequired
from rada.core.settings import Settings
from rada.identity.actor import Actor, Membership
from rada.identity.errors import TooManyAttempts, Unavailable
from rada.identity.invites import (
    ACCEPT_PER_USER_PER_HOUR,
    SEND_PER_TENANT_PER_DAY,
    TOKEN,
    Invites,
    may_invite,
    sms_text,
)
from rada.identity.store import InviteNames
from rada.identity.testing import FakeSms
from tests.identity.conftest import OTHER_PHONE, StoredWordings, settings_for_tests
from tests.identity.invite_store import MemoryInviteStore

APP = "https://app.rada.example"
INVITEE = "+254733000444"


def settings(url: str | None = APP) -> Settings:
    return settings_for_tests().model_copy(update={"web_app_url": url})


@pytest.fixture
def owner_id():
    return uuid4()


@pytest.fixture
def owner(clock, tenant, owner_id):
    return Actor(
        user_id=owner_id,
        kind="owner_user",
        session_id=uuid4(),
        tenant_id=tenant,
        role="owner",
        memberships=(Membership(tenant, "owner"),),
        stepped_up_until=clock.now() + timedelta(minutes=5),
    )


@pytest.fixture
def invites_store(clock, tenant, owner_id):
    return MemoryInviteStore(clock, tenant, owner_id)


@pytest.fixture
def invites(invites_store, store, sms, clock, wordings):
    return Invites(invites_store, store, sms, clock, settings(), wordings)


def invitee(invites_store, phone=INVITEE) -> Actor:
    return Actor(user_id=invites_store.add_user(phone), kind="owner_user", session_id=uuid4())


def token_of(sms) -> str:
    return sms.sent[-1]["body"].split("/invite#")[1].split(" ")[0]


async def invite(invites, owner, sms, phone=INVITEE, role="manager", scope=None) -> str:
    result = await invites.create(owner, phone, role, scope)
    assert await result.send() == "sent"
    return token_of(sms)


async def test_the_sms_is_the_approved_wording_with_the_token_in_the_link_fragment(invites, owner, sms, wordings):
    result = await invites.create(owner, INVITEE, "manager")
    assert sms.sent == []
    assert await result.send() == "sent"
    token = token_of(sms)
    assert TOKEN.fullmatch(token)
    assert sms.sent == [
        {
            "to": INVITEE,
            "key": f"invite:{result.invite.id}",
            "body": "Rada: Test Owner invited you to Kamau Transport as manager. "
            f"Open {APP}/invite#{token} and sign in with this number. The invite expires in 3 days.",
        }
    ]
    assert wordings.read == ["identity.invite"]


async def test_only_the_sha256_of_the_token_is_stored_and_it_never_shows_in_a_repr(invites, invites_store, owner, sms):
    result = await invites.create(owner, INVITEE, "viewer")
    await result.send()
    token = token_of(sms)
    (row,) = invites_store.rows.values()
    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in repr(result) and token not in repr(result.invite)


async def test_each_invite_gets_a_fresh_token(invites, owner, sms):
    tokens = {await invite(invites, owner, sms, phone=f"+25473300{i:04d}") for i in range(5)}
    assert len(tokens) == 5


async def test_the_invitee_joins_with_the_role_and_scope_of_the_invite(invites, invites_store, owner, sms, tenant):
    token = await invite(invites, owner, sms, role="viewer", scope=["KDA 123A"])
    joined = await invites.accept(invitee(invites_store), token)
    assert joined == Membership(tenant, "viewer", frozenset({"KDA 123A"}))


@pytest.mark.parametrize("case", ["unknown", "malformed", "used", "expired", "revoked", "wrong_phone", "suspended"])
async def test_every_refused_accept_answers_the_same(invites, invites_store, owner, sms, clock, case, caplog):
    token = await invite(invites, owner, sms)
    actor = invitee(invites_store)
    if case == "unknown":
        token = "A" * 22
    elif case == "malformed":
        token = token + "'--"
    elif case == "used":
        await invites.accept(actor, token)
        actor = invitee(invites_store, OTHER_PHONE)
    elif case == "expired":
        clock.advance(hours=72)
    elif case == "revoked":
        (row,) = invites_store.rows.values()
        assert await invites.revoke(owner, row.invite.id)
    elif case == "wrong_phone":
        actor = invitee(invites_store, OTHER_PHONE)
    elif case == "suspended":
        invites_store.tenant_status = "suspended"
    with caplog.at_level(logging.WARNING, logger="rada.identity.invites"), pytest.raises(NotFound) as e:
        await invites.accept(actor, token)
    assert (e.value.code, str(e.value), e.value.detail) == ("invite_not_found", "not_found", {})
    assert e.value.__cause__ is None
    assert "invite_accept_refused" in caplog.text


async def test_the_token_never_reaches_the_log(invites, invites_store, owner, sms, caplog):
    with caplog.at_level(logging.DEBUG):
        token = await invite(invites, owner, sms)
        await invites.accept(invitee(invites_store), token)
        with pytest.raises(NotFound):
            await invites.accept(invitee(invites_store, OTHER_PHONE), token)
    assert token not in caplog.text
    assert hashlib.sha256(token.encode()).hexdigest() not in caplog.text


async def test_accept_is_limited_per_user_and_counts_refusals(invites, invites_store, owner, sms):
    actor = invitee(invites_store)
    for _ in range(ACCEPT_PER_USER_PER_HOUR):
        with pytest.raises(NotFound):
            await invites.accept(actor, "B" * 22)
    token = await invite(invites, owner, sms)
    with pytest.raises(TooManyAttempts):
        await invites.accept(actor, token)


async def test_sending_is_limited_per_tenant_and_counts_refusals(invites, owner, sms):
    for i in range(SEND_PER_TENANT_PER_DAY):
        await invites.create(owner, f"+25473311{i:04d}", "viewer")
    with pytest.raises(TooManyAttempts):
        await invites.create(owner, "+254733119999", "viewer")


async def test_a_stale_step_up_is_refused_before_anything_is_written(invites, invites_store, owner, clock):
    clock.advance(minutes=6)
    with pytest.raises(StepUpRequired):
        await invites.create(owner, INVITEE, "manager")
    assert invites_store.rows == {}


@pytest.mark.parametrize("role", ["manager", "viewer", "member"])
async def test_without_team_manage_nobody_invites_lists_or_revokes(invites, owner, tenant, role):
    actor = replace(owner, role=role)
    for call in (invites.create(actor, INVITEE, "viewer"), invites.list(actor), invites.revoke(actor, uuid4())):
        with pytest.raises(Forbidden) as e:
            await call
        assert e.value.code == "permission_denied"


async def test_an_actor_outside_any_tenant_cannot_invite(invites, owner):
    with pytest.raises(Forbidden):
        await invites.create(replace(owner, tenant_id=None), INVITEE, "viewer")


async def test_the_owner_role_is_never_invited(invites, owner):
    with pytest.raises(Invalid) as e:
        await invites.create(owner, INVITEE, "owner")
    assert e.value.code == "role_invalid"


def test_an_invite_never_grants_more_than_the_inviter_holds(owner):
    scoped = replace(owner, vehicle_scope=frozenset({"KDA 123A", "KDB 456B"}))
    assert may_invite(owner, "manager", None)
    assert may_invite(scoped, "manager", ["kda 123a"])
    assert not may_invite(scoped, "manager", None)
    assert not may_invite(scoped, "viewer", ["KDC 789C"])
    assert may_invite(replace(owner, role="manager"), "manager", None)
    assert not may_invite(replace(owner, role="viewer"), "member", None)


async def test_an_unset_app_url_refuses_before_anything_is_written(invites_store, store, sms, clock, owner):
    invites = Invites(invites_store, store, sms, clock, settings(None), StoredWordings())
    with pytest.raises(Unavailable) as e:
        await invites.create(owner, INVITEE, "viewer")
    assert e.value.code == "web_app_url_unset"
    assert invites_store.rows == {} and store.windows == {}


@pytest.mark.parametrize(
    "url",
    ["http://app.rada.example", "https://app.rada.example/", "javascript:alert(1)", "https://a.example/x?y=1"],
)
def test_the_app_url_setting_refuses_unsafe_values(url):
    with pytest.raises(ValidationError):
        settings_for_tests().model_validate({"web_app_url": url})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Kamau Transport", "Kamau Transport"),
        ("Kamau\nTransport", "Kamau Transport"),
        ("Ka" + chr(0x202E) + "mau", "Kamau"),
        ("A" * 40, "A" * 27 + "..."),
        ("Call 0712 345 678", "a Rada fleet"),
        ("Pay at evil.example", "a Rada fleet"),
        ("Café 😀 ✓", "Café ? ?"),
        ("", "a Rada fleet"),
        (None, "a Rada fleet"),
    ],
)
def test_names_in_the_sms_are_one_line_gsm7_bounded_and_never_a_lure(raw, expected):
    assert sms_text(raw, 30, "a Rada fleet") == expected


async def test_a_long_or_hostile_name_keeps_the_sms_to_two_segments(invites, invites_store, owner, sms):
    invites_store.names = InviteNames("N" * 120, "F" * 120)
    await invite(invites, owner, sms)
    body = sms.sent[-1]["body"]
    assert len(body) <= 306
    assert "N" * 28 not in body and "F" * 28 not in body


async def test_the_invite_goes_out_in_the_words_staff_saved(invites, owner, sms, wordings):
    wordings.saved["identity.invite"] = (
        "Rada: {name} has asked you to join {fleet} as {role}. Open {link} and sign in with this number. "
        "The invite lasts 3 days."
    )
    result = await invites.create(owner, INVITEE, "viewer")
    assert await result.send() == "sent"
    assert sms.sent[-1]["body"] == (
        "Rada: Test Owner has asked you to join Kamau Transport as viewer. "
        f"Open {APP}/invite#{token_of(sms)} and sign in with this number. The invite lasts 3 days."
    )


async def test_an_invite_whose_sms_cannot_render_is_never_written(invites, invites_store, owner, sms, wordings):
    wordings.refuse = True
    with pytest.raises(RenderRefused):
        await invites.create(owner, INVITEE, "viewer")
    assert invites_store.rows == {} and sms.sent == []


async def test_a_spent_sms_budget_is_reported_and_raises_the_alert(invites_store, store, clock, owner):
    invites = Invites(
        invites_store, store, FakeSms(fail=BudgetExceeded("daily_budget")), clock, settings(), StoredWordings()
    )
    result = await invites.create(owner, INVITEE, "viewer")
    assert await result.send() == "budget_exhausted"
    assert [a["rule"] for a in store.alerts] == ["sms_budget_exhausted"]
    assert store.alerts[0]["subject"] == f"invite:{result.invite.id}"


async def test_list_and_revoke_stay_in_the_actors_tenant(invites, invites_store, owner, sms):
    await invite(invites, owner, sms)
    (listed,) = await invites.list(owner)
    assert listed.phone == INVITEE
    assert await invites.revoke(owner, listed.id)
    assert not await invites.revoke(owner, listed.id)
    assert await invites.list(owner) == []
