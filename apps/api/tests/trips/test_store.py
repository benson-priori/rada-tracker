"""Trips wrappers against the published SQL surface, offline: every call is checked by `tests.contract`."""

import json
import math
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from rada.trips.engine import ENGINE_VERSION, run
from rada.trips.engine_store import EngineStore
from rada.trips.evaluation import Window as CompareWindow
from rada.trips.history import PgHistory
from rada.trips.machine import MachineConfig, run as run_v2
from rada.trips.models import (
    Applied,
    EngineBehind,
    EngineState,
    EngineWork,
    Expected,
    LearningTrip,
    Refreshed,
    Thresholds,
    ThresholdsSet,
    Trip,
    TripCheckpoint,
)
from rada.trips.noise import KindLayers, KindShown, NoiseRun, NoiseStore
from rada.trips.norms import NormTrip, RouteNorm
from rada.trips.rerun import STAGE, Applied as RerunApplied, PgRerun, Plan, Window
from rada.trips.rules_preview import PgRulesPreview, Preview
from rada.trips.store import PgNorms, TripsStore
from tests.contract import RecordingDb, assert_matches_returns, assert_matches_type, grants, returns_columns, signatures
from tests.trips.tracks import ALPHA, Track, zones

ACTOR, TENANT, VEHICLE, TRIP = uuid4(), uuid4(), uuid4(), uuid4()
AT = datetime(2026, 10, 24, 6, tzinfo=UTC)


def granted(role: str) -> set[str]:
    return {fn for (fn, _), roles in grants().items() if fn.startswith("trips.") and role in roles}


async def test_every_api_call_is_on_the_contract_and_every_api_procedure_is_wrapped():
    db = RecordingDb("rada_api")
    s = TripsStore(db)
    await s.list_for_day(ACTOR, TENANT, AT.date())
    await s.list_for_day(ACTOR, TENANT, AT.date(), VEHICLE)
    await s.day_page(ACTOR, TENANT, AT.date(), VEHICLE, TRIP, 50)
    assert db.args_of("trips.list_for_day") == (ACTOR, TENANT, AT.date(), VEHICLE, TRIP, 51)
    await s.trip_get(ACTOR, TENANT, TRIP)
    await s.checkpoints(ACTOR, TENANT, TRIP)
    await s.track(ACTOR, TENANT, TRIP)
    await s.live_for_tenant(ACTOR, TENANT)
    await s.expected_for_route(ACTOR, TENANT, "githurai-kencom")
    await s.expected_for_route(ACTOR, TENANT, "githurai-kencom", AT)
    await s.thresholds_list(ACTOR)
    await s.thresholds_list(ACTOR, 3, 20)
    await s.thresholds_set(ACTOR, 1, {"confirm_travel_m": 1500, "max_hdop": None}, "longer runs")
    await s.rerun_back_fill(ACTOR, 28)
    await s.engine_version_set(ACTOR, TENANT, 3)
    await s.route_norms(ACTOR, TENANT)
    await s.route_norms(ACTOR, TENANT, "githurai-kencom")
    assert db.args_of("trips.route_norms_for") == (ACTOR, TENANT, "githurai-kencom")
    h = PgHistory(db, ACTOR)
    await h.plan(VEHICLE)
    await h.positions(VEHICLE, AT, 5000)
    await h.apply(VEHICLE, [], 2)
    n = NoiseStore(db)
    await n.visible_kinds(ACTOR, TENANT)
    await n.layers(ACTOR)
    await n.layers(ACTOR, TENANT)
    await n.set_platform(ACTOR, "fuel", True)
    await n.set_for_fleet(ACTOR, TENANT, "fuel", None)
    await n.set_by_owner(ACTOR, TENANT, "fuel", False)
    await n.runs_for_day(ACTOR, TENANT, VEHICLE, AT.date())
    assert (await s.rules_preview(ACTOR, TENANT)).preview is not None
    await s.rules_preview_day(ACTOR, TENANT, VEHICLE, AT.date())
    assert db.args_of("trips.rules_preview_day") == (ACTOR, TENANT, VEHICLE, AT.date())
    await s.rules_adopt(ACTOR, TENANT, 1, AT)
    assert db.args_of("trips.rules_adopt") == (ACTOR, TENANT, 1, AT)
    await s.rules_adopt_back(ACTOR, TENANT, 1, AT)
    assert db.args_of("trips.rules_adopt_back") == (ACTOR, TENANT, 1, AT)
    await s.rules_adoptions(ACTOR, TENANT)
    assert {fn for fn, _ in db.calls} == granted("rada_api")


async def test_every_worker_call_is_on_the_contract_and_every_worker_procedure_is_wrapped():
    window = {"imei": "x", "from_at": AT, "until": AT, "late_from": AT, "revision": 1, "zone_set_version": 1}
    proposal = {"version": 1, "engine_version": 3, "overrides": '{"edge_m": 150}'}
    terminus = {"name": "Mirema", "lat": -1.2, "lon": 36.9, "radius_m": 150, "kind": "stage"}
    db = RecordingDb(
        "rada_worker",
        {
            "trips.rerun_window": {**window, "zones": "[]", "trips": "[]", "routes": "[]"},
            "trips.rules_proposal_active": proposal,
            "trips.rules_proposal_termini": terminus,
            "trips.rules_in_force_for": {
                "proposal_version": 1,
                "engine_version": 3,
                "overrides": "{}",
                "live_from": AT,
                "termini": "[]",
            },
        },
    )
    s = EngineStore(db)
    await s.work_list()
    await s.attempt_failed(VEHICLE)
    await s.state(VEHICLE)
    await s.apply(VEHICLE, run(None, Track().dwell(300).drive(east_m=10000).dwell(300).positions, zones()))
    await s.apply(VEHICLE, run(None, [], zones()))
    await s.refresh_expected_takings()
    await s.close_stale_trips(timedelta(hours=2))
    await s.engine_behind(timedelta(minutes=30), 100)
    await s.thresholds()
    await s.engine_version(TENANT)
    assert (await s.rules_in_force(TENANT, AT)) is not None
    await s.route_learning_trips(TENANT, AT - timedelta(days=28), AT)
    await s.route_learning_trips(TENANT, AT - timedelta(days=28), AT, AT - timedelta(days=3), TRIP, 100)
    norms = PgNorms(db)
    page = (TENANT, AT - timedelta(days=28), AT, AT - timedelta(days=3), TRIP, 1000)
    await norms.trips(*page)
    assert db.args_of("trips.route_norm_trips") == page
    await norms.apply(TENANT, [])
    assert db.args_of("trips.route_norms_apply") == (TENANT, "[]")
    r = PgRerun(db)
    await r.work(10)
    window = await r.window(VEHICLE, AT.date())
    await r.positions(VEHICLE, window.from_at, window.until, 5000)
    await r.apply(VEHICLE, window, Plan((), ()), 2)
    await r.attempt_failed(VEHICLE, AT.date())
    p = PgRulesPreview(db)
    await p.tenants(AT, 100)
    offer = await p.proposal()
    assert (offer.engine_version, offer.overrides) == (3, {"edge_m": 150.0})
    [terminus] = await p.termini(TENANT, offer.version)
    assert (terminus.name, terminus.main) == ("Mirema", True)
    assert db.args_of("trips.rules_proposal_termini") == (TENANT, 1)
    compared = CompareWindow(AT - timedelta(days=7), AT, 7)
    await p.save(TENANT, Preview(compared, 18, 2, 1, offer, [VEHICLE], []))
    assert db.args_of("trips.rules_preview_save")[:3] == (TENANT, compared.from_at, AT)
    assert {fn for fn, _ in db.calls} == granted("rada_worker")


def test_models_match_the_composite_types():
    assert_matches_type(Trip, "trips.trip_t")
    assert_matches_returns(TripCheckpoint, "trips.trip_checkpoints_get")
    assert_matches_returns(NormTrip, "trips.route_norm_trips")
    assert_matches_returns(RouteNorm, "trips.route_norms_for")
    assert_matches_returns(EngineWork, "trips.engine_work_list")
    assert_matches_returns(EngineState, "trips.engine_state_get")
    assert_matches_returns(Applied, "trips.engine_apply")
    assert_matches_returns(RerunApplied, "trips.rerun_apply")
    assert_matches_returns(Refreshed, "trips.job_refresh_expected_takings")
    assert_matches_returns(EngineBehind, "trips.job_engine_behind")
    assert_matches_returns(Expected, "trips.expected_for_route")
    assert_matches_returns(Thresholds, "trips.thresholds_list")
    assert_matches_returns(ThresholdsSet, "trips.thresholds_set")
    assert_matches_returns(LearningTrip, "trips.route_learning_trips")
    assert_matches_returns(KindShown, "trips.noise_visibility_get")
    assert_matches_returns(KindLayers, "trips.noise_visibility_detail")
    assert_matches_returns(NoiseRun, "trips.noise_runs_for_day")


def test_every_machine_setting_is_a_column_of_the_thresholds_the_worker_reads():
    (sig,) = signatures()["trips.thresholds_active"]
    columns = {name for name, _ in returns_columns(sig) or []}
    assert {f.name for f in fields(MachineConfig)} - MachineConfig.seeded <= columns


async def test_a_visibility_change_is_one_kind_as_compact_json_and_null_clears_a_layer():
    db = RecordingDb("rada_api")
    await NoiseStore(db).set_by_owner(ACTOR, TENANT, "car_wash", True)
    assert db.args_of("trips.noise_visibility_set") == (ACTOR, TENANT, '{"car_wash":true}')
    await NoiseStore(db).set_for_fleet(ACTOR, TENANT, "loop", None)
    assert db.args_of("trips.noise_visibility_fleet_set") == (ACTOR, TENANT, '{"loop":null}')


async def test_a_thresholds_change_is_sent_as_json_numbers_and_a_non_finite_one_never_leaves():
    db = RecordingDb("rada_api")
    await TripsStore(db).thresholds_set(ACTOR, 4, {"confirm_travel_m": 1500.5, "max_hdop": None})
    assert db.args_of("trips.thresholds_set") == (ACTOR, 4, '{"confirm_travel_m":1500.5,"max_hdop":null}', None)
    with pytest.raises(ValueError, match="JSON"):
        await TripsStore(db).thresholds_set(ACTOR, 4, {"jump_kmh": math.inf})


async def test_a_batch_is_sent_as_the_engine_wrote_it():
    batch = run(None, Track().dwell(300).drive(east_m=10000).dwell(300).positions, zones())
    db = RecordingDb("rada_worker")
    await EngineStore(db).apply(VEHICLE, batch)

    vehicle, state, cursor_time, cursor_seq, version, trips, events, excursions = db.args_of("trips.engine_apply")
    assert (vehicle, cursor_time, cursor_seq, version) == (VEHICLE, batch.cursor_time, batch.cursor_seq, ENGINE_VERSION)
    assert (json.loads(state), json.loads(trips), json.loads(events)) == (batch.state, batch.trips, batch.events)
    assert json.loads(excursions) == []


async def test_each_writer_sends_version_2s_excursions_with_only_the_keys_the_database_reads():
    track = Track(here=ALPHA).dwell(60).drive(east_m=400).drive(east_m=-400).dwell(60)
    batch = run_v2(None, track.positions, zones())
    assert len(batch.excursions) == 1
    worker, api = RecordingDb("rada_worker"), RecordingDb("rada_api")
    window = Window("x", AT.date(), AT, AT + timedelta(hours=1), zones(), (), AT, 1)

    await EngineStore(worker).apply(VEHICLE, batch)
    await PgRerun(worker).apply(VEHICLE, window, Plan((), (), tuple(batch.excursions)), 2)
    await PgHistory(api, ACTOR).apply(VEHICLE, [], 2, batch.excursions)

    assert json.loads(worker.args_of("trips.engine_apply")[7]) == batch.excursions
    *_, stage, excursions = worker.args_of("trips.rerun_apply")
    assert (stage, json.loads(excursions)) == (STAGE, batch.excursions)
    assert json.loads(api.args_of("trips.history_apply")[4]) == batch.excursions


async def test_a_non_finite_number_never_reaches_the_database_as_invalid_json():
    batch = run(None, Track().dwell(300).drive(east_m=3000).positions, zones())
    poisoned = replace(batch, state={**batch.state, "jumps": math.nan})
    with pytest.raises(ValueError, match="JSON"):
        await EngineStore(RecordingDb("rada_worker")).apply(VEHICLE, poisoned)


async def test_the_work_list_asks_for_one_page_and_keeps_each_links_bounds():
    imei = "354002396111001"
    rows = [
        {"vehicle_id": VEHICLE, "tenant_id": TENANT, "imei": imei, "after": AT, "until": AT + timedelta(hours=4)},
        {"vehicle_id": TRIP, "tenant_id": TENANT, "imei": imei, "after": AT + timedelta(hours=4), "until": None},
    ]
    db = RecordingDb("rada_worker", {"trips.engine_work_list": rows})
    work = await EngineStore(db).work_list(limit=50)

    assert db.args_of("trips.engine_work_list") == (50,)
    assert [(w.vehicle_id, w.after, w.until) for w in work] == [
        (VEHICLE, AT, AT + timedelta(hours=4)),
        (TRIP, AT + timedelta(hours=4), None),
    ]


async def test_a_vehicle_the_engine_never_saw_has_no_state_and_a_known_one_decodes():
    none = RecordingDb("rada_worker", {"trips.engine_state_get": []})
    assert await EngineStore(none).state(VEHICLE) is None

    live = {"started_at": "2026-10-24T06:00:00.000000+00:00", "status": "live"}
    row = {
        "state": json.dumps({"schema": 1}),
        "cursor_time": AT,
        "cursor_seq": 7,
        "engine_version": 1,
        "live_trip": json.dumps(live),
    }
    found = await EngineStore(RecordingDb("rada_worker", {"trips.engine_state_get": [row]})).state(VEHICLE)
    assert (found.state, found.cursor, found.live_trip) == ({"schema": 1}, (AT, 7), live)


async def test_a_route_with_too_few_trips_has_no_expectation():
    db = RecordingDb("rada_api", {"trips.expected_for_route": []})
    assert await TripsStore(db).expected_for_route(ACTOR, TENANT, "githurai-kencom") is None
