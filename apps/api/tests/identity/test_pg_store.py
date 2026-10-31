"""The Postgres identity store against the published procedures, same scenarios as the memory store. Skips while a
procedure is not published; runs against the local throwaway database only."""

import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from rada.adapters.sms.wording import SeedWordings
from rada.core.errors import RadaError
from rada.core.outbox import Outbox
from rada.identity import passwords, tokens
from rada.identity.pg_store import PgIdentityStore
from rada.identity.service import Identity
from rada.identity.sessions import TokenPair
from rada.identity.staff import PendingLogin
from rada.identity.testing import FakeBreachChecker, FakeSms
from tests.events import collect_until
from tests.identity.conftest import settings_for_tests

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")
PHONE = "+254712345678"


@pytest.fixture
async def pg(api_db):
    store = PgIdentityStore(api_db)
    try:
        await api_db.call_one("identity.user_contact", uuid4())
    except RadaError as e:
        if "does not exist" in str(e) or "permission denied" in str(e):
            pytest.skip("identity procedures not published yet")
        raise
    return store


async def seed_owner(api_db, phone=PHONE):
    try:
        return await api_db.call_value("identity.user_create", BOOTSTRAP, "owner_user", phone, None, "Test Owner", None)
    except RadaError as e:
        if e.code == "phone_in_use":
            pytest.skip("phone already seeded by another test run")
        raise


async def test_otp_issue_and_verify_roundtrip(pg, api_db):
    user = await seed_owner(api_db, "+254712000001")
    code = tokens.new_code()
    pepper = b"pepper-for-tests-only-0123456789"
    issued = await pg.otp_issue("+254712000001", "41.90.1.2", tokens.code_hash(code, "+254712000001", pepper), 300)
    assert issued.outcome == "sent" and issued.user_id == user
    unknown = await pg.otp_issue("+254799000000", "41.90.1.2", "0" * 64, 300)
    assert unknown.outcome == "unknown_phone"
    wrong = await pg.otp_verify("+254712000001", "1" * 64, "41.90.1.2", "pytest")
    assert wrong.outcome == "wrong"
    ok = await pg.otp_verify("+254712000001", tokens.code_hash(code, "+254712000001", pepper), "41.90.1.2", "pytest")
    assert ok.outcome == "ok" and ok.user_id == user and ok.kind == "owner_user"
    again = await pg.otp_verify("+254712000001", tokens.code_hash(code, "+254712000001", pepper), "41.90.1.2", "pytest")
    assert again.outcome in ("unknown", "wrong", "expired")


async def test_session_lifecycle_with_rotation_and_reuse(pg, api_db):
    user = await seed_owner(api_db, "+254712000002")
    identity = Identity(
        pg, FakeSms(), settings_for_tests(), breach_checker=FakeBreachChecker(), wordings=SeedWordings()
    )
    pair = await identity.sessions.create(
        user, "web", device_id=None, trusted=False, ip="41.90.1.2", user_agent="pytest"
    )
    actor = await identity.actor_for(pair.access_token, None)
    assert actor is not None and actor.user_id == user and actor.kind == "owner_user"
    rotated = await identity.refresh(pair.refresh_token, ip="41.90.1.2", user_agent="pytest")
    assert rotated.session_id == pair.session_id
    with pytest.raises(RadaError) as e:
        await identity.refresh(pair.refresh_token, ip="41.90.1.2", user_agent="pytest")
    assert e.value.code == "invalid_refresh"
    assert await identity.actor_for(rotated.access_token, None) is None


async def test_rate_limit_and_budget_procedures(pg):
    key = f"test:{uuid4().hex}"
    for i in range(3):
        hit = await pg.rate_limit_hit(key, 60, 3)
        assert hit.allowed and hit.count == i + 1
    denied = await pg.rate_limit_hit(key, 60, 3)
    assert not denied.allowed and denied.retry_after >= 1
    principal = uuid4()
    day = "2026-10-16"
    assert (await pg.budget_hit(principal, day, 2)).allowed
    assert (await pg.budget_hit(principal, day, 2)).allowed
    assert not (await pg.budget_hit(principal, day, 2)).allowed


async def test_security_alert_lands_in_the_outbox(pg, worker_db):
    box = Outbox(worker_db, f"security-test-{uuid4().hex[:8]}")
    await box.register("tail")
    event_id = await pg.security_alert("test_rule", "low", "subject", {"k": 1})
    assert isinstance(event_id, int)
    found = await collect_until(box, lambda e: e.id == event_id, 1)
    assert [(e.id, e.type) for e in found] == [(event_id, "security.alert")]


def tenant_id_of(row) -> UUID:
    as_dict = dict(row)
    for key in ("tenant_id", "id"):
        if isinstance(as_dict.get(key), UUID):
            return as_dict[key]
    found = [v for v in as_dict.values() if isinstance(v, UUID)]
    if not found:
        pytest.skip(f"tenancy.tenant_t has no uuid column: {sorted(as_dict)}")
    return found[0]


async def test_support_grant_requires_owner_and_staff_permission(pg, api_db):
    owner = await seed_owner(api_db, "+254712000003")
    row = await api_db.call_one("tenancy.tenant_create", BOOTSTRAP, "owner", "Grant Test", owner)
    tenant = tenant_id_of(row)
    until = datetime.now(UTC) + timedelta(hours=24)
    grant = await pg.support_grant_create(owner, tenant, until)
    assert grant.grant_id is not None
    active = await pg.support_grant_active(BOOTSTRAP, tenant)
    assert active is not None and active.grant_id == grant.grant_id
    await pg.support_view_record(grant.grant_id, BOOTSTRAP, "GET /vehicles")
    assert await pg.support_grant_end(owner, tenant)
    assert await pg.support_grant_active(BOOTSTRAP, tenant) is None
    with pytest.raises(RadaError):
        await pg.support_grant_create(uuid4(), tenant, until)


async def test_a_password_only_staff_user_signs_in_without_the_totp_step(pg, api_db, admin):
    email = f"pwonly-{uuid4().hex[:12]}@tap.invalid"
    staff = await api_db.call_value("identity.user_create", BOOTSTRAP, "staff", None, email, "Password Only", "ops")
    password = secrets.token_urlsafe(18)
    await admin.execute(
        "update identity.users set password_hash = $1 where id = $2", passwords.hash_password(password), staff
    )
    identity = Identity(
        pg, FakeSms(), settings_for_tests(), breach_checker=FakeBreachChecker(), wordings=SeedWordings()
    )
    assert isinstance(await identity.staff_login(email, password, ip="41.90.1.2", user_agent="pytest"), PendingLogin)
    await admin.execute("select identity.staff_password_only_set($1, $2, true)", BOOTSTRAP, staff)
    pair = await identity.staff_login(email, password, ip="41.90.1.2", user_agent="pytest")
    assert isinstance(pair, TokenPair) and pair.kind == "staff"
    actor = await identity.actor_for(pair.access_token, None)
    assert actor is not None and actor.user_id == staff and actor.kind == "staff"
    with pytest.raises(RadaError) as e:
        await api_db.call_one("identity.staff_password_only_set", BOOTSTRAP, staff, False)
    assert "permission denied" in str(e.value)
