"""Install wrappers against the published SQL surface, offline: every call is checked by `tests.contract`."""

import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from rada.install import checks
from rada.install.checks import TrackerFix, TrackerState
from rada.install.models import (
    EVERY_TENANT,
    IdentifyReply,
    InstallRequest,
    Job,
    JobCheck,
    JobDeviceStatus,
    JobFilter,
    JobPhoto,
    Photo,
    RequestFilter,
    Technician,
)
from rada.install.store import InstallStore
from tests.contract import RecordingDb, assert_matches_returns, assert_matches_type, grants

ACTOR, TENANT, REQUEST, JOB, USER = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
AT = datetime(2026, 10, 24, 9, tzinfo=UTC)
PHOTO = Photo("before", "jobs/j1/before.jpg", "a" * 64, 123456, "image/jpeg")
PASSED = checks.sim(TrackerState(True, AT, "8925402", "8925402", False, AT), AT, AT)


async def exercise(db: RecordingDb) -> None:
    s = InstallStore(db)
    await s.request_create(ACTOR, TENANT, "KDA 001A", "+254712345678")
    await s.request_create(ACTOR, TENANT, "KDA 002A", "+254712345678", "gate code 4411")
    await s.requests_list(ACTOR, TENANT)
    await s.requests_list(ACTOR, None, RequestFilter(status="new", limit=20))
    await s.request_cancel(ACTOR, TENANT, REQUEST)
    await s.request_cancel(ACTOR, None, REQUEST)
    await s.technician_upsert(ACTOR, USER, "Rada", fleets_allowed=EVERY_TENANT, active=True)
    await s.technician_upsert(ACTOR, USER, "FitCo", fleets_allowed=[TENANT], active=False)
    await s.technicians_list(ACTOR)
    await s.job_create(ACTOR, REQUEST, USER, AT)
    await s.job_cancel(ACTOR, JOB, "customer away")
    await s.jobs_list(ACTOR)
    await s.jobs_list(ACTOR, JobFilter(technician_id=USER, since=AT))
    await s.jobs_count(ACTOR, JobFilter(q="kda", limit=20, offset=40))
    await s.job_get(ACTOR, JOB)
    await s.job_scan(ACTOR, JOB, "352093081452991")
    await s.job_identify(ACTOR, JOB)
    await s.job_identify_get(ACTOR, JOB, 7)
    await s.job_check_begin(ACTOR, JOB, "sim", restart=False)
    await s.job_device_status(ACTOR, JOB)
    await s.job_positions(ACTOR, JOB, AT)
    await s.job_record_check(ACTOR, JOB, PASSED)
    await s.job_photo_record(ACTOR, JOB, PHOTO)
    await s.job_activate(ACTOR, JOB)
    await s.job_return(ACTOR, JOB, "no ignition wire")
    await s.job_checks_list(ACTOR, JOB)
    await s.job_photos_list(ACTOR, JOB)


async def test_every_call_is_on_the_contract_and_every_install_procedure_is_wrapped():
    db = RecordingDb("rada_api")
    await exercise(db)
    called = {fn for fn, _ in db.calls}
    published = {fn for (fn, _), roles in grants().items() if fn.startswith("install.") and "rada_api" in roles}
    assert called == published


def test_models_match_the_composite_types():
    assert_matches_type(InstallRequest, "install.request_t")
    assert_matches_type(Technician, "install.technician_t")
    assert_matches_type(Job, "install.job_t")
    assert_matches_type(JobCheck, "install.job_check_t")
    assert_matches_type(JobPhoto, "install.job_photo_t")
    assert_matches_returns(JobDeviceStatus, "install.job_device_status")
    assert_matches_returns(IdentifyReply, "install.job_identify_get")
    assert_matches_returns(TrackerFix, "install.job_positions")


async def test_the_job_filter_uses_the_contract_key_names():
    db = RecordingDb("rada_api")
    await InstallStore(db).jobs_list(
        ACTOR, JobFilter(status="scheduled", since=AT, until=AT, q="kda", limit=5, offset=10)
    )
    sent = json.loads(db.args_of("install.jobs_list")[1])
    assert sent == {
        "status": "scheduled",
        "from": AT.isoformat(),
        "to": AT.isoformat(),
        "q": "kda",
        "limit": 5,
        "offset": 10,
    }


async def test_a_check_is_recorded_from_its_outcome():
    db = RecordingDb("rada_api")
    await InstallStore(db).job_record_check(ACTOR, JOB, PASSED)
    _, _, kind, result, value = db.args_of("install.job_record_check")
    assert (kind, result, json.loads(value)) == ("sim", "pass", {"reason": "attested"})


async def test_a_pending_check_never_reaches_the_database():
    db = RecordingDb("rada_api")
    pending = checks.sim(TrackerState(True, AT, "8925402", None, False), AT, AT)
    with pytest.raises(ValueError, match="check_pending"):
        await InstallStore(db).job_record_check(ACTOR, JOB, pending)
    assert db.calls == []


async def test_check_values_decode_from_json():
    row = {"id": uuid4(), "job_id": JOB, "kind": "gps", "result": "pass", "value": '{"distance_m": 12}', "at": AT}
    db = RecordingDb("rada_api", {"install.job_checks_list": [row | {"by_user": USER}]})
    (check,) = await InstallStore(db).job_checks_list(ACTOR, JOB)
    assert check.value == {"distance_m": 12}


async def test_a_technician_write_states_every_field_and_every_tenant_is_said_explicitly():
    db = RecordingDb("rada_api")
    s = InstallStore(db)
    with pytest.raises(TypeError):
        await s.technician_upsert(ACTOR, USER, "Rada")
    with pytest.raises(TypeError):
        await s.technician_upsert(ACTOR, USER, "Rada", fleets_allowed=EVERY_TENANT)
    assert db.calls == []

    await s.technician_upsert(ACTOR, USER, "Rada", fleets_allowed=EVERY_TENANT, active=True)
    assert db.args_of("install.technician_upsert")[3:] == (None, True)
    await s.technician_upsert(ACTOR, USER, "FitCo", fleets_allowed=(TENANT,), active=False)
    assert db.args_of("install.technician_upsert")[3:] == ([TENANT], False)
