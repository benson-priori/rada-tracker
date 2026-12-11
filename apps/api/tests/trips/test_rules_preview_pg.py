"""The rules preview's worker store on the real database: the proposal in force, its termini and the thresholds it
builds on are read as the replay needs them, a save is what the owner then reads, and a fleet saved since the operating
day began is no longer due. Which rows are saved and who reads them is pgTAP's (`db/tests/trips/rules_preview.sql`)."""

from datetime import UTC, datetime, timedelta

from rada.ops import migrate as m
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
        "stage_queue_ratio": 1.5,
        "stage_turn_m": 1500.0,
        "checkpoint_line_s": 30.0,
        "last_checkpoint_on_arrival": 1.0,
        "return_complete_m": 15000.0,
        "route_span_ratio": 3.0,
        "detour_ratio": 2.0,
        "turn_reach_m": 700.0,
        "late_arrival_m": 5000.0,
        "overnight_park_s": 14400.0,
        "overnight_start_m": 3000.0,
        "night_arrival": 1.0,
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


async def test_proposal_3_termini_are_copied_under_the_migration_role_with_a_fleets_own_kept(admin, api_db, db_ready):
    """On the server a fleet's proposal 2 termini were in before 0084 ran, and 0084, run as rada_owner under forced
    RLS with no fleet set, copied none of them. 0085 runs here the way the migration runner runs it, after the rows."""
    _, tenant = await owner_and_tenant(api_db)
    copy = next(f.text for version, f in m.migrations(db_ready.db_dir) if version == 85)
    insert = (
        "insert into trips.rules_proposal_termini(proposal_version, tenant_id, name, lat, lon, radius_m, kind) "
        "values ($1, $2, $3, $4, $5, $6, $7)"
    )
    termini = (
        "select proposal_version, name, lat, lon, radius_m, kind from trips.rules_proposal_termini "
        "where tenant_id = $1 order by 1, 2"
    )
    tx = admin.transaction()
    await tx.start()
    try:
        await admin.execute(insert, 2, tenant, "Odeon", -1.2829, 36.8253, 150, "terminus")
        await admin.execute(insert, 2, tenant, "Mirema", -1.2106, 36.8930, 120, "stage")
        await admin.execute(insert, 3, tenant, "Odeon", -1.2830, 36.8250, 200, "terminus")
        await admin.execute("set local role rada_owner")
        assert await admin.fetch(termini, tenant) == []

        await admin.execute(copy)
        await admin.execute(copy)
        assert await admin.fetchval("select current_setting('app.bypass_rls', true)") == ""

        await admin.execute("reset role")
        assert [tuple(r) for r in await admin.fetch(termini, tenant)] == [
            (2, "Mirema", -1.2106, 36.8930, 120, "stage"),
            (2, "Odeon", -1.2829, 36.8253, 150, "terminus"),
            (3, "Mirema", -1.2106, 36.8930, 120, "stage"),
            (3, "Odeon", -1.2830, 36.8250, 200, "terminus"),
        ]
    finally:
        await tx.rollback()
