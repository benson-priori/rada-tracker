"""Two supers disabling or demoting each other at once leave one active super. Each needs two sessions, so pgTAP
cannot hold it: session A's call holds the super-cap advisory lock, session B's call waits on it, A commits, and B is
refused on its own actor check, which reads A's change because it runs under the lock. Runs against the test
fixtures' own database only, since it disables every existing super for its run."""

import asyncio
from uuid import uuid4

import pytest

from rada.core.errors import Forbidden

HELD = 1.0
DISABLE = ("identity.user_set_status", "disabled")
DEMOTE = ("identity.staff_role_set", "ops")
ACTIVE_SUPERS = (
    "select count(*) from identity.users where kind = 'staff' and staff_role = 'super' and status = 'active'"
)


@pytest.fixture
async def supers(admin):
    """Two fresh active supers and no other. The supers that were active before come back afterwards with their
    trust intact, set in a second update because the trust trigger restarts it on any status change."""
    before = await admin.fetch(
        "update identity.users set status = 'disabled' where kind = 'staff' and staff_role = 'super'"
        " and status = 'active' returning id, trusted_from, updated_at"
    )
    pair = [
        await admin.fetchval(
            "insert into identity.users(kind, email, name, staff_role) values ('staff', $1, $2, 'super') returning id",
            f"race-{uuid4().hex}@tap.invalid",
            f"race {n}",
        )
        for n in (1, 2)
    ]
    try:
        yield pair
    finally:
        await admin.execute("update identity.users set status = 'disabled' where id = any($1::uuid[])", pair)
        await admin.execute(
            "update identity.users set status = 'active' where id = any($1::uuid[])", [r["id"] for r in before]
        )
        await admin.executemany(
            "update identity.users set trusted_from = $2, updated_at = $3 where id = $1",
            [(r["id"], r["trusted_from"], r["updated_at"]) for r in before],
        )


@pytest.mark.parametrize(
    ("first", "second", "refusal", "code"),
    [
        (DISABLE, DISABLE, Forbidden, "actor_disabled"),
        (DEMOTE, DEMOTE, Forbidden, "permission_denied"),
        (DISABLE, DEMOTE, Forbidden, "actor_disabled"),
        (DEMOTE, DISABLE, Forbidden, "permission_denied"),
    ],
    ids=["disable_vs_disable", "demote_vs_demote", "disable_then_demote", "demote_then_disable"],
)
async def test_two_supers_turning_on_each_other_at_once_leave_one_active(
    admin, api_db, supers, first, second, refusal, code
):
    a, b = supers
    await admin.execute("begin")
    later = None
    try:
        await admin.execute(f"select {first[0]}($1::uuid, $2::uuid, $3::text)", a, b, first[1])
        later = asyncio.create_task(api_db.call_value(second[0], b, a, second[1]))
        await asyncio.sleep(HELD)
        assert not later.done(), "the second call did not wait on the first"
        await admin.execute("commit")
        with pytest.raises(refusal) as e:
            await asyncio.wait_for(later, 10)
        assert e.value.code == code
        assert await admin.fetchval(ACTIVE_SUPERS) == 1
    finally:
        if admin.is_in_transaction():
            await admin.execute("rollback")
        if later is not None:
            await asyncio.gather(later, return_exceptions=True)
