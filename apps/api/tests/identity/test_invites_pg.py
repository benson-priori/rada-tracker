"""Team invites through `Invites` against the published procedures, with the Postgres guard. Skips while a procedure
is not published; runs against the local throwaway database only."""

import hashlib
import logging
import secrets
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from rada.core.errors import Forbidden, NotFound, RadaError
from rada.identity.actor import Actor, Membership
from rada.identity.errors import TooManyAttempts
from rada.identity.invites import ACCEPT_PER_USER_PER_HOUR, SEND_PER_TENANT_PER_DAY, Invites
from rada.identity.pg_store import PgIdentityStore, PgInviteStore
from rada.identity.store import Invite
from rada.identity.testing import FakeClock, FakeSms
from rada.identity.tokens import token_hash
from rada.identity.users import IdentityUsers, UserFilter
from rada.tenancy.store import TenancyStore
from tests.contract import assert_matches_type
from tests.identity.conftest import StoredWordings, settings_for_tests

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")
APP = "https://app.rada.example"


def new_phone() -> str:
    return f"+2547{uuid4().int % 10**8:08d}"


@dataclass
class Fleet:
    tenant: UUID
    owner: Actor
    invites: Invites
    sms: FakeSms
    clock: FakeClock


def service(api_db, sms: FakeSms, clock: FakeClock) -> Invites:
    settings = settings_for_tests().model_copy(update={"web_app_url": APP})
    return Invites(PgInviteStore(api_db), PgIdentityStore(api_db), sms, clock, settings, StoredWordings())


@pytest.fixture
async def fleet(api_db):
    try:
        await api_db.call_one("identity.user_get", BOOTSTRAP, BOOTSTRAP)
    except RadaError as e:
        if "does not exist" in str(e) or "permission denied" in str(e):
            pytest.skip("identity user procedures not published yet")
        raise
    owner = await IdentityUsers(api_db).user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Amina Owner", None)
    tenant = (await TenancyStore(api_db).tenant_create(BOOTSTRAP, "owner", "Amina Fleet", owner)).id
    clock, sms = FakeClock(), FakeSms()
    actor = Actor(
        user_id=owner,
        kind="owner_user",
        session_id=uuid4(),
        tenant_id=tenant,
        role="owner",
        memberships=(Membership(tenant, "owner"),),
        stepped_up_until=clock.now() + timedelta(minutes=5),
    )
    return Fleet(tenant, actor, service(api_db, sms, clock), sms, clock)


async def invite(fleet: Fleet, phone: str, role: str = "manager", scope: list[str] | None = None) -> tuple[Invite, str]:
    result = await fleet.invites.create(fleet.owner, phone, role, scope)
    assert await result.send() == "sent"
    return result.invite, fleet.sms.sent[-1]["body"].split("/invite#")[1].split(" ")[0]


async def signed_in(api_db, phone: str) -> Actor:
    """The owner user behind `phone`, as it would be after the OTP sign-in."""
    [user] = await IdentityUsers(api_db).users_list(BOOTSTRAP, UserFilter(kind="owner_user", q=phone, limit=5))
    return Actor(user_id=user.id, kind="owner_user", session_id=uuid4())


async def stranger(api_db) -> Actor:
    phone = new_phone()
    await IdentityUsers(api_db).user_create(BOOTSTRAP, "owner_user", phone, None, "Someone Else", None)
    return await signed_in(api_db, phone)


async def refused(call) -> tuple[type, str, str]:
    with pytest.raises(NotFound) as e:
        await call
    assert e.value.code == "invite_not_found" and e.value.__cause__ is None
    return type(e.value), e.value.code, str(e.value)


def test_the_invite_model_matches_the_published_shape():
    assert_matches_type(Invite, "tenancy.invite_t")


async def test_an_invitee_joins_once_with_the_role_and_scope_the_owner_chose(fleet, api_db):
    phone = new_phone()
    sent, token = await invite(fleet, phone, "viewer", ["kdm295m"])
    assert (sent.tenant_id, sent.phone, sent.role, sent.vehicle_scope, sent.invited_by) == (
        fleet.tenant,
        phone,
        "viewer",
        ["KDM295M"],
        fleet.owner.user_id,
    )
    assert fleet.sms.sent[-1]["to"] == phone
    assert [i.id for i in await fleet.invites.list(fleet.owner)] == [sent.id]

    joiner = await signed_in(api_db, phone)
    joined = await fleet.invites.accept(joiner, token)
    assert joined == Membership(fleet.tenant, "viewer", frozenset({"KDM295M"}))
    members = await TenancyStore(api_db).members_list(fleet.owner.user_id, fleet.tenant)
    assert [(m.user_id, m.role, m.vehicle_scope) for m in members if m.user_id == joiner.user_id] == [
        (joiner.user_id, "viewer", ["KDM295M"])
    ]
    assert await fleet.invites.list(fleet.owner) == []

    await refused(fleet.invites.accept(joiner, token))


async def test_every_failed_accept_gets_one_answer_and_only_the_log_says_why(fleet, api_db, admin, caplog):
    caplog.set_level(logging.WARNING, logger="rada.identity.invites")
    other = await stranger(api_db)
    answers = [
        await refused(fleet.invites.accept(other, secrets.token_urlsafe(16))),
        await refused(fleet.invites.accept(other, "not a token")),
    ]

    phone = new_phone()
    _, token = await invite(fleet, phone)
    answers.append(await refused(fleet.invites.accept(other, token)))
    invitee = await signed_in(api_db, phone)
    await fleet.invites.accept(invitee, token)
    answers.append(await refused(fleet.invites.accept(invitee, token)))

    phone = new_phone()
    revoked, token = await invite(fleet, phone)
    assert await fleet.invites.revoke(fleet.owner, revoked.id)
    assert not await fleet.invites.revoke(fleet.owner, revoked.id)
    answers.append(await refused(fleet.invites.accept(await signed_in(api_db, phone), token)))

    phone = new_phone()
    _, first = await invite(fleet, phone)
    _, second = await invite(fleet, phone)
    invitee = await signed_in(api_db, phone)
    answers.append(await refused(fleet.invites.accept(invitee, first)))
    assert (await fleet.invites.accept(invitee, second)).tenant_id == fleet.tenant

    phone = new_phone()
    expired, token = await invite(fleet, phone)
    await admin.execute("update tenancy.invites set expires_at = now() - interval '1 second' where id = $1", expired.id)
    answers.append(await refused(fleet.invites.accept(await signed_in(api_db, phone), token)))
    assert expired.id not in {i.id for i in await fleet.invites.list(fleet.owner)}

    phone = new_phone()
    _, token = await invite(fleet, phone)
    await TenancyStore(api_db).tenant_set_status(BOOTSTRAP, fleet.tenant, "suspended")
    answers.append(await refused(fleet.invites.accept(await signed_in(api_db, phone), token)))

    assert len(set(answers)) == 1
    reasons = [r.getMessage().split("reason=")[1].split(" ")[0] for r in caplog.records]
    assert reasons == [
        "invite_not_found",
        "malformed",
        "invite_phone_mismatch",
        "invite_not_found",
        "invite_not_found",
        "invite_not_found",
        "invite_not_found",
        "tenant_inactive",
    ]
    tokens = [m["body"].split("/invite#")[1].split(" ")[0] for m in fleet.sms.sent]
    assert len(tokens) == 6
    assert not any(t in caplog.text or token_hash(t) in caplog.text for t in tokens)


async def test_a_manager_is_refused_by_the_database_not_only_by_the_service(fleet, api_db):
    phone = new_phone()
    _, token = await invite(fleet, phone, "manager")
    manager = await signed_in(api_db, phone)
    await fleet.invites.accept(manager, token)
    store = PgInviteStore(api_db)

    with pytest.raises(Forbidden) as e:
        await store.invite_create(
            manager.user_id, fleet.tenant, new_phone(), "viewer", None, token_hash(secrets.token_urlsafe(16))
        )
    assert e.value.code == "permission_denied"
    with pytest.raises(Forbidden) as e:
        await store.invites_list(manager.user_id, fleet.tenant)
    assert e.value.code == "permission_denied"

    as_manager = Actor(
        user_id=manager.user_id,
        kind="owner_user",
        session_id=uuid4(),
        tenant_id=fleet.tenant,
        role="manager",
        memberships=(Membership(fleet.tenant, "manager"),),
        stepped_up_until=fleet.clock.now() + timedelta(minutes=5),
    )
    with pytest.raises(Forbidden) as e:
        await fleet.invites.create(as_manager, new_phone(), "viewer")
    assert e.value.code == "permission_denied"


async def test_the_database_keeps_only_the_hash_of_the_token(fleet, admin):
    sent, token = await invite(fleet, new_phone())
    row = await admin.fetchrow("select * from tenancy.invites where id = $1", sent.id)
    assert row["token_hash"] == hashlib.sha256(token.encode("ascii")).hexdigest()
    assert not any(token in str(v) for v in row.values())
    audit = await admin.fetch("select meta::text from audit.log where tenant = $1", fleet.tenant)
    assert audit and not any(token in r["meta"] or sent.phone in r["meta"] for r in audit)


async def test_the_limits_are_counted_in_the_database(fleet, api_db):
    other = await stranger(api_db)
    for _ in range(ACCEPT_PER_USER_PER_HOUR):
        await refused(fleet.invites.accept(other, secrets.token_urlsafe(16)))
    with pytest.raises(TooManyAttempts):
        await fleet.invites.accept(other, secrets.token_urlsafe(16))

    for _ in range(SEND_PER_TENANT_PER_DAY):
        await fleet.invites.create(fleet.owner, new_phone(), "viewer")
    fresh = service(api_db, FakeSms(), fleet.clock)
    with pytest.raises(TooManyAttempts):
        await fresh.create(fleet.owner, new_phone(), "viewer")
