"""Push follows the phone's session, driven through the identity, users and tenancy code against the real
procedures: once the mobile session on a member's only phone has ended, by any path, `notify_members` queues the SMS
alone, the channel the member gets without the app, and a push row queued before it ended is never sent. The rule
itself is pgTAP's (`db/tests/alerts/push_session_end.sql`)."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest

from rada.adapters.sms.wording import SeedWordings
from rada.alerts.notices import Notices
from rada.identity.actor import Actor
from rada.identity.devices import DeviceRegistration
from rada.identity.errors import Unauthenticated
from rada.identity.pg_store import PgIdentityStore
from rada.identity.service import Identity
from rada.identity.sessions import TokenPair
from rada.identity.testing import FakeBreachChecker, FakeSms
from rada.identity.users import IdentityUsers
from rada.tenancy.store import TenancyStore
from tests.identity.conftest import settings_for_tests

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")
IP, UA = "41.90.1.2", "pytest"


def new_phone() -> str:
    return f"+2547{uuid4().int % 10**8:08d}"


@dataclass(frozen=True)
class Phone:
    identity: Identity
    owner: UUID
    tenant: UUID
    who: UUID
    device: DeviceRegistration
    mobile: TokenPair

    async def actor(self) -> Actor:
        actor = await self.identity.actor_for(self.mobile.access_token, None)
        assert actor is not None
        return actor


async def signed_in_phone(api_db, admin) -> Phone:
    """A tenant whose manager is signed in on one phone that holds a push token."""
    users, tenancy = IdentityUsers(api_db), TenancyStore(api_db)
    owner = await users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Push Owner", None)
    tenant = (await tenancy.tenant_create(BOOTSTRAP, "owner", "Push Fleet", owner)).id
    who = await users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Push Manager", None)
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role) values ($1, $2, 'manager')", tenant, who
    )
    identity = Identity(
        PgIdentityStore(api_db),
        FakeSms(),
        settings_for_tests(),
        breach_checker=FakeBreachChecker(),
        wordings=SeedWordings(),
    )
    web = await identity.sessions.create(who, "web", device_id=None, trusted=False, ip=IP, user_agent=UA)
    web_actor = await identity.actor_for(web.access_token, None)
    assert web_actor is not None
    device = await identity.register_device(web_actor, "phone", "android")
    mobile = await identity.sessions.create(
        who, "mobile", device_id=device.device_id, trusted=False, ip=IP, user_agent=UA
    )
    phone = Phone(identity, owner, tenant, who, device, mobile)
    await identity.push_token_set(await phone.actor(), f"ExponentPushToken[{uuid4().hex}]")
    return phone


async def sign_out(p: Phone, api_db, admin) -> UUID:
    assert await p.identity.revoke(await p.actor(), p.mobile.session_id)
    return p.tenant


async def sign_out_everywhere(p: Phone, api_db, admin) -> UUID:
    assert await p.identity.revoke_all(await p.actor()) == 2
    return p.tenant


async def refresh_token_reused(p: Phone, api_db, admin) -> UUID:
    await p.identity.refresh(p.mobile.refresh_token, ip=IP, user_agent=UA, device_secret=p.device.device_secret)
    with pytest.raises(Unauthenticated):
        await p.identity.refresh(p.mobile.refresh_token, ip=IP, user_agent=UA, device_secret=p.device.device_secret)
    return p.tenant


async def pin_lockout(p: Phone, api_db, admin) -> UUID:
    assert await p.identity.pin_lockout(p.device.device_id, p.device.device_secret) == 1
    return p.tenant


async def disabled_and_enabled_again(p: Phone, api_db, admin) -> UUID:
    users = IdentityUsers(api_db)
    await users.user_set_status(BOOTSTRAP, p.who, "disabled")
    await users.user_set_status(BOOTSTRAP, p.who, "active")
    return p.tenant


async def removed_then_added_elsewhere(p: Phone, api_db, admin) -> UUID:
    tenancy = TenancyStore(api_db)
    assert await tenancy.member_remove(p.owner, p.tenant, p.who)
    other = await IdentityUsers(api_db).user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Other Owner", None)
    elsewhere = (await tenancy.tenant_create(BOOTSTRAP, "owner", "Other Fleet", other)).id
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role) values ($1, $2, 'manager')", elsewhere, p.who
    )
    return elsewhere


async def expired(p: Phone, api_db, admin) -> UUID:
    await admin.execute(
        "update identity.sessions set absolute_expires_at = now() - interval '1 second' where id = $1",
        p.mobile.session_id,
    )
    return p.tenant


SessionEnd = Callable[[Phone, object, object], Awaitable[UUID]]
PATHS: dict[str, SessionEnd] = {
    "sign_out": sign_out,
    "sign_out_everywhere": sign_out_everywhere,
    "refresh_token_reused": refresh_token_reused,
    "pin_lockout": pin_lockout,
    "disabled_and_enabled_again": disabled_and_enabled_again,
    "removed_then_added_elsewhere": removed_then_added_elsewhere,
    "expired": expired,
}


async def fanout(worker_db, admin, tenant: UUID, who: UUID, key: str) -> list[str]:
    """The channels `who` is queued on. Critical, so the claim takes the rows during quiet hours too."""
    await Notices(worker_db).notify_members(tenant, None, "vehicles_edit", "test.p", {}, key, severity="critical")
    rows = await admin.fetch(
        "select channel from alerts.notifications where tenant_id = $1 and user_id = $2 and dedupe_key = $3"
        " order by channel",
        tenant,
        who,
        key,
    )
    return [r["channel"] for r in rows]


async def claim_for(worker_db, tenants: set[UUID]) -> list[str]:
    claimed = await Notices(worker_db).claim(f"test-{uuid4().hex[:8]}", limit=500, lease_seconds=60)
    return sorted(c.channel for c in claimed if c.tenant_id in tenants)


@pytest.mark.parametrize("end", list(PATHS.values()), ids=list(PATHS))
async def test_a_phone_whose_session_ended_gets_the_sms_alone(api_db, worker_db, admin, end: SessionEnd):
    phone = await signed_in_phone(api_db, admin)
    assert await fanout(worker_db, admin, phone.tenant, phone.who, "before") == ["push", "sms"]

    tenant = await end(phone, api_db, admin)

    assert await fanout(worker_db, admin, tenant, phone.who, "after") == ["sms"]
    kept = await admin.fetchval(
        "select count(*) from identity.push_tokens where device_id = $1", phone.device.device_id
    )
    assert kept == 1, "the token is kept, only unused"

    assert "push" not in await claim_for(worker_db, {phone.tenant, tenant})
    queued_before = await admin.fetchval(
        "select status from alerts.notifications where user_id = $1 and channel = 'push' and dedupe_key = 'before'",
        phone.who,
    )
    assert queued_before == "failed"


async def test_a_phone_still_signed_in_keeps_its_push(api_db, worker_db, admin):
    phone = await signed_in_phone(api_db, admin)
    assert await fanout(worker_db, admin, phone.tenant, phone.who, "before") == ["push", "sms"]
    assert await claim_for(worker_db, {phone.tenant}) == ["push", "sms", "sms"]
