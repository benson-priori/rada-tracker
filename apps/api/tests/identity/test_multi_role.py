"""One account may hold several kinds at once; what it may do is the union of what its roles grant, read from
permissions and never from a single kind."""

from uuid import uuid4

import pytest

from rada.core.errors import Forbidden
from rada.identity import passwords, policy
from rada.identity.actor import Actor
from rada.identity.errors import StaffOnlyAccount
from rada.identity.secretbox import SecretBox
from tests.identity.conftest import (
    EMAIL as OWNER_EMAIL,
    IP,
    STAFF_EMAIL,
    STAFF_PASSWORD,
    TOTP_KEY,
    UA,
    otp_code,
    sign_in,
)

EMAIL = "both@rada.example"
DUAL_EMAIL = "dual@rada.example"


@pytest.fixture
def both(store, tenant):
    return store.seed_user(
        "staff",
        email=EMAIL,
        role="support",
        memberships=[(tenant, "viewer", None)],
        also=[("owner_user", None), ("technician", "in_house")],
    )


async def actor_of(identity, store, email, tenant=None):
    pair = await sign_in(identity, None, email=email)
    return await identity.actor_for(pair.access_token, str(tenant) if tenant else None)


async def test_a_user_holds_several_kinds_at_once(identity, store, both):
    actor = await actor_of(identity, store, EMAIL)
    assert set(actor.kinds) == {"staff", "owner_user", "technician"}
    assert actor.kind == "staff"


async def test_an_email_code_session_carries_the_mobile_rights_and_no_staff_rights(identity, store, both):
    """The account holds a staff role too, but an email code proves the inbox, not the authenticator, so the office
    rights stay behind the password-and-authenticator sign-in. Otherwise an inbox alone would open the office."""
    actor = await actor_of(identity, store, EMAIL)
    assert actor.permissions == policy.TECHNICIAN_PERMISSIONS
    assert actor.can("jobs_execute") and not actor.can("fleet_view")
    assert not actor.can("customers_view")
    assert not actor.permissions & policy.STAFF_PERMISSIONS


async def test_inside_a_tenant_only_the_membership_role_applies(identity, store, both, tenant):
    actor = await actor_of(identity, store, EMAIL, tenant)
    assert actor.kind == "owner_user" and actor.tenant_id == tenant and actor.role == "viewer"
    assert actor.permissions == policy.TENANT_ROLES["viewer"]
    assert not actor.can("customers_view") and not actor.can("jobs_execute")
    assert set(actor.kinds) == {"staff", "owner_user", "technician"}


async def test_a_tenant_without_membership_or_grant_is_refused_even_for_a_staff_kind_user(identity, store, both):
    with pytest.raises(Forbidden) as e:
        await actor_of(identity, store, EMAIL, uuid4())
    assert e.value.code == "tenant_forbidden"


async def test_staff_rights_never_ride_on_a_phone_session(identity, store, both, tenant):
    web = await sign_in(identity, None, email=EMAIL)
    actor = await identity.actor_for(web.access_token, None)
    reg = await identity.register_device(actor, "Tecno Spark", "android")
    mobile = await sign_in(
        identity, None, email=EMAIL, client="mobile", device_id=reg.device_id, device_secret=reg.device_secret
    )
    phone = await identity.actor_for(mobile.access_token, None)
    assert phone.permissions == policy.TECHNICIAN_PERMISSIONS


@pytest.fixture
def dual(store, tenant, staff_secret):
    """One person who runs a fleet and also works in the office, with office credentials."""
    box = SecretBox.from_setting(TOTP_KEY)
    uid = uuid4()
    return store.seed_user(
        "staff",
        email=DUAL_EMAIL,
        role="support",
        user_id=uid,
        password_hash=passwords.hash_password(STAFF_PASSWORD),
        totp_secret_enc=box.encrypt(staff_secret, uid.bytes),
        memberships=[(tenant, "viewer", None)],
        also=[("owner_user", None), ("technician", "in_house")],
    )


async def test_the_same_person_gets_their_staff_rights_on_a_staff_session(identity, email, dual):
    """The other half of the rule: the password-and-authenticator sign-in still yields the office rights, so
    withholding them from an email-code session takes nothing away from the person."""
    pending = await identity.staff_login(DUAL_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    pair = await identity.staff_totp(pending.login_token, otp_code(email), ip=IP, user_agent=UA)
    assert pair.kind == "staff"
    actor = await identity.actor_for(pair.access_token, None)
    assert actor.can("customers_view")
    assert policy.STAFF_ROLES["support"] <= actor.permissions


async def test_a_staff_only_account_is_refused_an_email_code_session(identity, staff):
    with pytest.raises(StaffOnlyAccount):
        await sign_in(identity, None, email=STAFF_EMAIL)


async def test_a_staff_kind_user_may_register_a_phone_only_with_a_mobile_role(identity, email, staff):
    pending = await identity.staff_login(STAFF_EMAIL, STAFF_PASSWORD, ip=IP, user_agent=UA)
    pair = await identity.staff_totp(pending.login_token, otp_code(email), ip=IP, user_agent=UA)
    actor = await identity.actor_for(pair.access_token, None)
    with pytest.raises(Forbidden) as e:
        await identity.register_device(actor, "Tecno Spark", "android")
    assert e.value.code == "not_mobile_user"


async def test_a_lone_owner_with_one_membership_is_placed_in_it(identity, store, owner, tenant):
    actor = await actor_of(identity, store, OWNER_EMAIL)
    assert (
        actor.tenant_id == tenant
        and actor.kinds == ("owner_user",)
        and actor.permissions == policy.TENANT_ROLES["owner"]
    )


def test_account_wide_grants_never_include_tenant_permissions():
    actor = Actor(
        uuid4(), "staff", uuid4(), role="ops", granted=frozenset({"customers_view", "fleet_view", "nonsense"})
    )
    assert actor.permissions == frozenset({"customers_view"})


def test_an_actor_without_a_grant_set_keeps_its_legacy_role_permissions():
    actor = Actor(uuid4(), "technician", uuid4(), role="contractor")
    assert actor.permissions == policy.TECHNICIAN_PERMISSIONS and actor.kinds == ("technician",)


def test_an_unknown_kind_in_the_role_set_is_refused():
    with pytest.raises(ValueError):
        Actor(uuid4(), "staff", uuid4(), role="ops", kinds=("staff", "root"))


async def test_the_staff_lookup_finds_a_user_by_any_of_its_kinds(store, both):
    assert store.user_by_email(EMAIL).user_id == both
