"""Both Postgres adapters' calls checked offline against `db/`: procedure, arity, argument types and grant.

`RecordingDb` raises on any call `db/` does not publish for the role, so a renamed parameter, a widened type or
a revoked grant fails here before it fails in production.
"""

from uuid import UUID

import pytest

from rada.adapters.geocoder.pg_store import PgPlaceStore
from rada.adapters.geocoder.port import Place, cell_for
from rada.adapters.sms.meter import BudgetExceeded, MeterUnavailable
from rada.adapters.sms.pg_meter import PgCostMeter
from tests.contract import ContractViolation, RecordingDb, check_call

ROLES = ["rada_api", "rada_worker"]
KEY = "notif:1001"
STAFF = UUID("00000000-0000-4000-8000-000000000001")
REFUSED = {"allowed": False, "refusal": "notice_share", "spent_cents": 700, "messages": 7, "retry_after": 3600}


@pytest.mark.parametrize("role", ROLES)
async def test_a_notice_calls_only_what_db_publishes_and_grants_to_both_processes(role):
    db = RecordingDb(role)
    m = PgCostMeter(db)
    await m.reserve(KEY, 80, "notice")
    await m.settle(KEY, 80, "accepted")
    await m.settle(KEY + ":lost", None, "indeterminate")
    assert (await m.healthcheck()).ok
    assert [fn for fn, _ in db.calls] == [
        "alerts.sms_budget_reserve_notice",
        "alerts.sms_budget_settle",
        "alerts.sms_budget_settle",
        "alerts.sms_budget_status",
    ]


async def test_an_otp_reserves_through_the_general_entry_which_the_api_holds():
    db = RecordingDb("rada_api")
    await PgCostMeter(db).reserve(KEY, 80, "otp")
    assert [fn for fn, _ in db.calls] == ["alerts.sms_budget_reserve"]


async def test_the_worker_cannot_reserve_as_otp_so_a_worker_bug_cannot_spend_the_login_reserve():
    with pytest.raises(ContractViolation):
        check_call("rada_worker", "alerts.sms_budget_reserve", (KEY, 80, "otp"))
    with pytest.raises(MeterUnavailable):
        await PgCostMeter(RecordingDb("rada_worker")).reserve(KEY, 80, "otp")


async def test_a_refusal_row_in_the_published_shape_becomes_budget_exceeded():
    m = PgCostMeter(RecordingDb("rada_worker", {"alerts.sms_budget_reserve_notice": REFUSED}))
    with pytest.raises(BudgetExceeded) as e:
        await m.reserve(KEY, 80, "notice")
    assert e.value.detail["refusal"] == "notice_share" and e.value.retry_after == 3600


def test_the_release_job_is_the_workers_alone():
    """The stale-reservation release settles other processes' keys, so the API role must not hold it."""
    check_call("rada_worker", "alerts.job_release_stale_sms_reservations", ())
    with pytest.raises(ContractViolation):
        check_call("rada_api", "alerts.job_release_stale_sms_reservations", ())


@pytest.mark.parametrize("role", ROLES)
async def test_the_place_store_calls_only_what_db_publishes_and_grants_to_both_processes(role):
    db = RecordingDb(role)
    s = PgPlaceStore(db)
    cell = cell_for(-1.286389, 36.817223)
    await s.get("nominatim", cell)
    await s.put("nominatim", cell, Place("Kencom Stage", "stage", "nominatim"), 3600, lat=-1.286389, lon=36.817223)
    assert [fn for fn, _ in db.calls] == ["fleet.place_cache_get", "fleet.place_cache_put"]


async def test_the_place_cache_prune_is_the_workers_alone():
    await PgPlaceStore(RecordingDb("rada_worker")).prune(limit=500)
    with pytest.raises(ContractViolation):
        check_call("rada_api", "fleet.job_prune_place_cache", (500,))


async def test_the_place_cache_purge_is_the_apis_alone_where_staff_sign_in():
    db = RecordingDb("rada_api")
    s = PgPlaceStore(db)
    await s.purge_cell(STAFF, "nominatim", cell_for(-1.286389, 36.817223), block_days=30)
    await s.purge_name(STAFF, "nominatim", "Kencom", block_days=0, apply=True)
    assert [fn for fn, _ in db.calls] == ["fleet.place_cache_purge", "fleet.place_cache_purge"]
    with pytest.raises(ContractViolation):
        check_call("rada_worker", "fleet.place_cache_purge", db.calls[0][1])
