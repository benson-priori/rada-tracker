"""The worker's housekeeping wrappers against the published SQL surface, offline: every call is checked by
`tests.contract`, and together with the outbox and the domain jobs they cover every job granted to `rada_worker`."""

from datetime import UTC, datetime, timedelta

from rada.core.maintenance import CoreJobs
from rada.devices.jobs import DeviceJobs, PartitionStatus
from rada.trips.telemetry import PositionReader
from tests.contract import RecordingDb, assert_matches_returns, grants

AT = datetime(2026, 10, 24, 1, tzinfo=UTC)
JOBS = {"core.job_prune_events", "telemetry.job_ensure_partitions", "telemetry.job_apply_retention"}
JOBS |= {"telemetry.job_prune_device_events"}
JOBS |= {"telemetry.partition_status", "devices.job_prune_rejected", "telemetry.positions_since"}


def test_these_wrappers_cover_every_worker_job_of_core_telemetry_and_devices():
    worker = {fn for (fn, _), roles in grants().items() if "rada_worker" in roles}
    jobs_of_these_schemas = {fn for fn in worker if fn.split(".")[1].startswith("job_")} & {
        fn for fn in worker if fn.split(".")[0] in {"core", "telemetry", "devices"}
    }
    assert jobs_of_these_schemas <= JOBS


async def test_every_call_is_on_the_contract_for_the_worker():
    db = RecordingDb("rada_worker")
    d = DeviceJobs(db)
    await CoreJobs(db).prune_events(keep=timedelta(days=7))
    await d.ensure_partitions(months_ahead=3)
    await d.apply_retention(keep_months=13, keep_raw_months=3)
    await d.prune_device_events(keep_months=13)
    await d.partition_status()
    await d.prune_rejected(older_than=AT - timedelta(days=30))
    await PositionReader(db).since("352093081452991", AT, limit=500)
    assert {fn for fn, _ in db.calls} == JOBS


def test_partition_status_matches_the_procedure():
    assert_matches_returns(PartitionStatus, "telemetry.partition_status")
