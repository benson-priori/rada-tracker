"""The rules preview's worker store on the real database: the proposal in force, its termini and the thresholds it
builds on are read as the replay needs them, a save is what the owner then reads, and a fleet saved since the operating
day began is no longer due. Which rows are saved and who reads them is pgTAP's (`db/tests/trips/rules_preview.sql`)."""

from datetime import UTC, datetime, timedelta

from rada.trips.evaluation import Window
from rada.trips.rules_preview import PgRulesPreview, Preview
from rada.trips.store import TripsStore
from tests.fleet.test_fleet_pg import owner_and_tenant

UNTIL = datetime(2026, 10, 23, tzinfo=UTC)


async def test_a_saved_preview_is_the_owners_to_read_and_the_fleet_is_no_longer_due(api_db, worker_db):
    owner, tenant = await owner_and_tenant(api_db)
    store = PgRulesPreview(worker_db)
    proposal, thresholds = await store.proposal(), await store.thresholds()
    assert (proposal.version, proposal.engine_version) == (3, 3)
    assert proposal.overrides == {
        "arrive_min_stay_s": 60.0,
        "stage_min_stay_s": 300.0,
        "stage_hop_m": 3000.0,
        "arrive_stay_m": 50.0,
        "park_radius_m": 4000.0,
        "edge_m": 150.0,
    }
    assert int(thresholds["version"]) >= 1
    assert await store.termini(tenant, proposal.version) == ()
    live = await store.engine_version(tenant)
    since = datetime.now(UTC) - timedelta(minutes=1)

    window = Window(UNTIL - timedelta(days=7), UNTIL, 7)
    saved = await store.save(tenant, Preview(window, 18, live, int(thresholds["version"]), proposal, [], []))

    summary = await TripsStore(api_db).rules_preview(owner, tenant)
    assert summary.preview is not None and summary.preview.preview_id == saved
    assert (summary.preview.from_at, summary.preview.until_at, summary.preview.proposed_engine) == (
        window.from_at,
        UNTIL,
        3,
    )
    assert summary.days == []
    assert tenant not in await store.tenants(since, 1000)
