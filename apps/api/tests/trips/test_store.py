"""Trips wrappers against the published SQL surface, offline: every call is checked by `tests.contract`."""

import json
import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from rada.trips.engine import ENGINE_VERSION, run
from rada.trips.engine_store import EngineStore
from rada.trips.history import PgHistory
from rada.trips.models import Applied, EngineState, EngineWork, Expected, Refreshed, Trip
from rada.trips.store import TripsStore
from tests.contract import RecordingDb, assert_matches_returns, assert_matches_type, grants
from tests.trips.tracks import Track, zones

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
    await s.live_for_tenant(ACTOR, TENANT)
    await s.expected_for_route(ACTOR, TENANT, "githurai-kencom")
    await s.expected_for_route(ACTOR, TENANT, "githurai-kencom", AT)
    h = PgHistory(db, ACTOR)
    await h.plan(VEHICLE)
    await h.positions(VEHICLE, AT, 5000)
    await h.apply(VEHICLE, [])
    assert {fn for fn, _ in db.calls} == granted("rada_api")


async def test_every_worker_call_is_on_the_contract_and_every_worker_procedure_is_wrapped():
    db = RecordingDb("rada_worker")
    s = EngineStore(db)
    await s.work_list()
    await s.attempt_failed(VEHICLE)
    await s.state(VEHICLE)
    await s.apply(VEHICLE, run(None, Track().dwell(300).drive(east_m=10000).dwell(300).positions, zones()))
    await s.apply(VEHICLE, run(None, [], zones()))
    await s.refresh_expected_takings()
    await s.close_stale_trips(timedelta(hours=2))
    assert {fn for fn, _ in db.calls} == granted("rada_worker")


def test_models_match_the_composite_types():
    assert_matches_type(Trip, "trips.trip_t")
    assert_matches_returns(EngineWork, "trips.engine_work_list")
    assert_matches_returns(EngineState, "trips.engine_state_get")
    assert_matches_returns(Applied, "trips.engine_apply")
    assert_matches_returns(Refreshed, "trips.job_refresh_expected_takings")
    assert_matches_returns(Expected, "trips.expected_for_route")


async def test_a_batch_is_sent_as_the_engine_wrote_it():
    batch = run(None, Track().dwell(300).drive(east_m=10000).dwell(300).positions, zones())
    db = RecordingDb("rada_worker")
    await EngineStore(db).apply(VEHICLE, batch)

    vehicle, state, cursor_time, cursor_seq, version, trips, events = db.args_of("trips.engine_apply")
    assert (vehicle, cursor_time, cursor_seq, version) == (VEHICLE, batch.cursor_time, batch.cursor_seq, ENGINE_VERSION)
    assert (json.loads(state), json.loads(trips), json.loads(events)) == (batch.state, batch.trips, batch.events)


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
