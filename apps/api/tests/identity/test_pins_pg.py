"""The PIN procedures behind the Postgres identity store: the calls match the SQL signatures and grants without a
database, and the whole sign-in, lock and reset run round trip on the local throwaway database."""

import re
from dataclasses import fields
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from rada.adapters.email import FakeEmailGateway
from rada.adapters.sms.wording import SeedWordings
from rada.core.errors import RadaError
from rada.identity.errors import TooManyAttempts, Unauthenticated
from rada.identity.pg_store import PgIdentityStore
from rada.identity.service import Identity
from rada.identity.store import PinTry
from rada.identity.testing import FakeBreachChecker, FakeSms
from tests.contract import RecordingDb, returns_columns, signatures
from tests.identity.conftest import IP, UA, settings_for_tests

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")
HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdHNhbHQ$aGFzaGhhc2hoYXNoaGFzaA"


async def test_the_pin_calls_are_on_the_contract_and_the_api_may_make_them():
    (begin,) = signatures()["identity.pin_verify_begin"]
    assert [n for n, _ in returns_columns(begin) or []] == [f.name for f in fields(PinTry)]
    db = RecordingDb("rada_api")
    store = PgIdentityStore(db)
    user, session, device = uuid4(), uuid4(), uuid4()
    await store.pin_status(user)
    await store.pin_set_first(user, session, HASH)
    assert db.args_of("identity.pin_set_first") == (user, session, HASH)
    attempt = await store.pin_verify_begin(device, "a" * 64, 3, 900, IP, UA)
    assert isinstance(attempt, PinTry)
    assert db.args_of("identity.pin_verify_begin")[2:4] == (3, timedelta(seconds=900))
    await store.pin_verify_end(user, False, device, IP, UA)
    assert db.args_of("identity.pin_verify_end") == (user, False, device, IP, UA)
    await store.pin_reset(user, device, "a" * 64, HASH, IP, UA)
    assert db.args_of("identity.pin_reset") == (user, device, "a" * 64, HASH, IP, UA)
    await store.rate_limit_clear("otp_send_gap:abc")
    assert db.args_of("identity.rate_limit_clear") == ("otp_send_gap:abc",)


@pytest.fixture
async def pg(api_db):
    try:
        await api_db.call_one("identity.pin_status", uuid4())
    except RadaError as e:
        if "does not exist" in str(e) or "permission denied" in str(e):
            pytest.skip("PIN procedures not published yet")
        raise
    return PgIdentityStore(api_db)


async def _code(identity, email_gw, email):
    sent = await identity.otp_send(email, IP)
    await sent.send()
    m = re.search(r"\b(\d{6})\b", email_gw.sent[-1].body_text)
    assert m is not None
    return m.group(1)


async def test_pin_sign_in_lock_and_reset_round_trip(pg, api_db):
    phone = f"+2547{uuid4().int % 10**8:08d}"
    email = f"pin-{uuid4().hex[:12]}@rada.example"
    user = await api_db.call_value("identity.user_create", BOOTSTRAP, "owner_user", phone, email, "Pin Owner", None)
    sms, email_gw = FakeSms(), FakeEmailGateway()
    identity = Identity(
        pg, sms, settings_for_tests(), email=email_gw, breach_checker=FakeBreachChecker(), wordings=SeedWordings()
    )
    web = await identity.sessions.create(user, "web", device_id=None, trusted=False, ip=IP, user_agent=UA)
    actor = await identity.actor_for(web.access_token, None)
    mine = await identity.register_device(actor, "phone", "android")
    theirs = await identity.register_device(actor, "tablet", "android")
    here = await identity.sessions.create(user, "mobile", device_id=mine.device_id, trusted=False, ip=IP, user_agent=UA)
    there = await identity.sessions.create(
        user, "mobile", device_id=theirs.device_id, trusted=False, ip=IP, user_agent=UA
    )
    on_phone = await identity.actor_for(here.access_token, None)
    before = await identity.pin_status(on_phone)
    assert not before.is_set and before.code_email == "pi***@rada.example"
    await identity.pin_set_first(on_phone, "1357")
    assert (await identity.pin_status(on_phone)).is_set

    opened = await identity.pin_verify(mine.device_id, mine.device_secret, "1357", ip=IP, user_agent=UA)
    assert opened.kind == "mobile"
    for _ in range(2):
        with pytest.raises(Unauthenticated) as e:
            await identity.pin_verify(theirs.device_id, theirs.device_secret, "2468", ip=IP, user_agent=UA)
        assert e.value.code == "invalid_pin"
    for pin in ("2468", "1357"):
        with pytest.raises(TooManyAttempts) as locked:
            await identity.pin_verify(theirs.device_id, theirs.device_secret, pin, ip=IP, user_agent=UA)
        assert locked.value.code == "pin_locked" and 1 <= locked.value.retry_after <= 900

    code = await _code(identity, email_gw, email)
    reset = await identity.pin_reset(email, code, mine.device_id, mine.device_secret, "2468", ip=IP, user_agent=UA)
    assert reset.others_signed_out == 2
    for old in (web, here, there, opened):
        assert await identity.actor_for(old.access_token, None) is None
    assert await identity.actor_for(reset.pair.access_token, None) is not None
    again = await identity.pin_verify(theirs.device_id, theirs.device_secret, "2468", ip=IP, user_agent=UA)
    assert again.kind == "mobile"
    with pytest.raises(RadaError):
        await identity.pin_reset(email, code, mine.device_id, mine.device_secret, "1357", ip=IP, user_agent=UA)
