"""Staff onboarding of users against the published procedures. Skips while a procedure is not published; runs
against the local throwaway database only."""

from uuid import UUID, uuid4

import pytest

from rada.core.errors import RadaError
from rada.identity.users import IdentityUsers, User, UserFilter
from tests.contract import assert_matches_type

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")


def new_phone() -> str:
    return f"+2547{uuid4().int % 10**8:08d}"


@pytest.fixture
async def users(api_db):
    try:
        await api_db.call_one("identity.user_get", BOOTSTRAP, BOOTSTRAP)
    except RadaError as e:
        if "does not exist" in str(e) or "permission denied" in str(e):
            pytest.skip("identity user procedures not published yet")
        raise
    return IdentityUsers(api_db)


async def refused(call, code: str) -> None:
    with pytest.raises(RadaError) as e:
        await call
    assert e.value.code == code


def test_the_user_model_matches_the_published_shape():
    assert_matches_type(User, "identity.user_t")


async def test_staff_create_read_list_and_disable_a_technician(users):
    phone = new_phone()
    tech = await users.user_create(BOOTSTRAP, "technician", phone, None, "Wanjiku Tech", "in_house")

    got = await users.user_get(BOOTSTRAP, tech)
    assert (got.id, got.kind, got.phone, got.name, got.role, got.status) == (
        tech,
        "technician",
        phone,
        "Wanjiku Tech",
        "in_house",
        "active",
    )
    assert not got.has_password and not got.has_totp

    listed = await users.users_list(BOOTSTRAP, UserFilter(kind="technician", q=phone, limit=5))
    assert [u.id for u in listed] == [tech]

    await users.user_set_status(BOOTSTRAP, tech, "disabled")
    assert (await users.user_get(BOOTSTRAP, tech)).status == "disabled"
    assert tech in {u.id for u in await users.users_list(BOOTSTRAP, UserFilter(status="disabled", q=phone))}
    assert tech not in {u.id for u in await users.users_list(BOOTSTRAP, UserFilter(status="active", q=phone))}

    await users.user_set_status(BOOTSTRAP, tech, "active")
    assert (await users.user_get(BOOTSTRAP, tech)).status == "active"


async def test_an_owner_user_reads_itself_and_nothing_else(users):
    owner = await users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Owner One", None)
    other = await users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Owner Two", None)

    me = await users.user_get(owner, owner)
    assert (me.id, me.kind, me.role) == (owner, "owner_user", None)
    await refused(users.user_get(owner, other), "permission_denied")
    await refused(users.users_list(owner), "not_staff")
    await refused(users.user_set_status(owner, other, "disabled"), "not_staff")
    await refused(users.user_create(owner, "owner_user", new_phone(), None, "Owner Three", None), "not_staff")


@pytest.mark.parametrize(
    "bad",
    [UserFilter(limit=0), UserFilter(limit=501), UserFilter(q="k" * 121)],
    ids=["limit-0", "limit-501", "q-121-chars"],
)
async def test_a_filter_out_of_range_is_refused(users, bad):
    await refused(users.users_list(BOOTSTRAP, bad), "filter_invalid")


async def test_staff_cannot_disable_themselves(users):
    await refused(users.user_set_status(BOOTSTRAP, BOOTSTRAP, "disabled"), "self_disable")
    assert (await users.user_get(BOOTSTRAP, BOOTSTRAP)).status == "active"


async def test_an_unknown_user_is_not_found(users):
    await refused(users.user_get(BOOTSTRAP, uuid4()), "user_unknown")
    await refused(users.user_set_status(BOOTSTRAP, uuid4(), "disabled"), "user_unknown")
