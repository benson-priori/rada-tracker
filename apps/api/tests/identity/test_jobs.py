"""The identity housekeeping wrappers: offline against the published SQL surface, then on the local throwaway
database for the bounds the worker's settings rely on (a `timedelta` reaches Postgres as days)."""

from datetime import timedelta
from uuid import uuid4

import pytest

from rada.core.errors import Invalid
from rada.identity.jobs import AlertRecipient, CountersPruned, IdentityJobs, PhoneChangeNotice
from rada.identity.users import IdentityUsers
from tests.api.world import BOOTSTRAP, new_email, new_phone
from tests.contract import RecordingDb, assert_matches_returns, grants

JOBS = {"identity.job_prune_rate_limits", "identity.job_prune_login_events"}


def test_these_wrappers_cover_every_worker_job_of_identity():
    worker = {fn for (fn, _), roles in grants().items() if "rada_worker" in roles}
    assert {fn for fn in worker if fn.startswith("identity.job_")} == JOBS


async def test_every_call_is_on_the_contract_for_the_worker():
    db = RecordingDb("rada_worker")
    j = IdentityJobs(db)
    await j.prune_rate_limits()
    assert db.args_of("identity.job_prune_rate_limits") == (timedelta(days=1), 10_000)
    await j.prune_rate_limits(keep=timedelta(days=2), limit=500)
    assert db.args_of("identity.job_prune_rate_limits") == (timedelta(days=2), 500)
    await j.prune_login_events(keep=timedelta(days=90))
    assert db.args_of("identity.job_prune_login_events") == (timedelta(days=90), 10_000)
    assert {fn for fn, _ in db.calls} == JOBS


def test_the_counters_match_the_procedure():
    assert_matches_returns(CountersPruned, "identity.job_prune_rate_limits")


async def test_the_old_number_read_is_on_the_contract_and_no_change_on_file_reads_as_none():
    assert_matches_returns(PhoneChangeNotice, "identity.phone_change_notice")
    user = uuid4()
    db = RecordingDb("rada_worker", {"identity.phone_change_notice": []})
    assert await IdentityJobs(db).phone_change_notice(user) is None
    assert db.args_of("identity.phone_change_notice") == (user,)


async def test_the_security_alert_recipients_read_is_on_the_contract_and_none_means_the_supers():
    assert_matches_returns(AlertRecipient, "identity.security_alert_recipients")
    users = [uuid4(), uuid4()]
    db = RecordingDb("rada_worker", {"identity.security_alert_recipients": []})
    j = IdentityJobs(db)
    assert await j.security_alert_recipients(None) == []
    assert db.args_of("identity.security_alert_recipients") == (None,)
    await j.security_alert_recipients(tuple(users))
    assert db.args_of("identity.security_alert_recipients") == (users,)


async def test_the_recipients_are_the_active_staff_named_or_every_active_super(worker_db, api_db, admin):
    people = IdentityUsers(api_db)
    ops = await people.user_create(BOOTSTRAP, "staff", None, new_email(), "Ops On Call", "ops")
    phone = new_phone()
    await admin.execute("update identity.users set phone = $2 where id = $1", ops, phone)
    quiet = await people.user_create(BOOTSTRAP, "staff", None, new_email(), "Ops No Phone", "ops")
    gone = await people.user_create(BOOTSTRAP, "staff", None, new_email(), "Ops Gone", "ops")
    await admin.execute("update identity.users set status = 'disabled' where id = $1", gone)
    owner = await people.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Fleet Owner", None)

    found = await IdentityJobs(worker_db).security_alert_recipients([gone, owner, uuid4(), quiet, ops])
    assert found == sorted([AlertRecipient(ops, phone), AlertRecipient(quiet, None)], key=lambda r: r.user_id)
    assert await IdentityJobs(worker_db).security_alert_recipients([]) == []
    supers = await admin.fetch(
        "select id, phone from identity.users where kind = 'staff' and status = 'active' and staff_role = 'super' "
        "order by id"
    )
    assert await IdentityJobs(worker_db).security_alert_recipients(None) == [
        AlertRecipient(r["id"], r["phone"]) for r in supers
    ]


async def test_rate_limit_hits_and_budgets_go_a_page_at_a_time_and_a_live_window_stays(worker_db, admin):
    j = IdentityJobs(worker_db)
    await j.prune_rate_limits(limit=100_000)
    old, live, principal = f"tp:old:{uuid4()}", f"tp:live:{uuid4()}", uuid4()
    await admin.execute(
        "insert into identity.rate_limit_hits(key, at) select $1, now() - interval '2 days' from generate_series(1, 3)",
        old,
    )
    await admin.execute("insert into identity.rate_limit_hits(key, at) values ($1, now() - interval '23 hours')", live)
    await admin.execute(
        "insert into identity.budget_hits(principal, day, count) values ($1, core.operating_day(now()) - 5, 2)",
        principal,
    )
    assert await j.prune_rate_limits(limit=2) == CountersPruned(hits=2, budgets=1)
    assert await j.prune_rate_limits(limit=2) == CountersPruned(hits=1, budgets=0)
    left = "select count(*) from identity.rate_limit_hits where key = $1"
    assert (await admin.fetchval(left, old), await admin.fetchval(left, live)) == (0, 1)


@pytest.mark.parametrize(
    ("keep", "limit", "code"),
    [
        (timedelta(hours=23), 10_000, "window_invalid"),
        (timedelta(days=31), 10_000, "window_invalid"),
        (timedelta(days=1), 0, "limit_invalid"),
    ],
)
async def test_a_rate_limit_keep_or_limit_out_of_range_is_refused(worker_db, keep, limit, code):
    with pytest.raises(Invalid) as e:
        await IdentityJobs(worker_db).prune_rate_limits(keep=keep, limit=limit)
    assert e.value.code == code


async def test_login_events_go_a_page_at_a_time_and_the_keep_is_30_to_730_days(worker_db, admin):
    j = IdentityJobs(worker_db)
    await j.prune_login_events(keep=timedelta(days=30), limit=100_000)
    await admin.execute(
        "insert into identity.login_events(kind, outcome, at)"
        " select 'otp_verify', 'ok', now() - d * interval '1 day' from unnest(array[31, 100, 101, 102]) d"
    )
    assert await j.prune_login_events(keep=timedelta(days=90), limit=2) == 2
    assert await j.prune_login_events(keep=timedelta(days=90), limit=2) == 1
    assert await j.prune_login_events(keep=timedelta(days=730)) == 0
    for keep in (timedelta(days=29), timedelta(days=731)):
        with pytest.raises(Invalid) as e:
            await j.prune_login_events(keep=keep)
        assert e.value.code == "window_invalid"
    assert await admin.fetchval("select count(*) from identity.login_events where at < now() - interval '30 days'") == 1
