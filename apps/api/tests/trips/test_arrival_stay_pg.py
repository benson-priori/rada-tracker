"""The stay and the stale job together, on the real database: a tracker that falls silent in the terminus it entered
arrived there, closed at the entry rather than as stale, and when it reports again the engine confirms the same
arrival and announces nothing twice."""

from datetime import timedelta
from uuid import uuid4

from rada.core.outbox import Outbox
from rada.trips.engine_store import EngineStore
from rada.trips.machine import run
from rada.trips.store import TripsStore
from rada.trips.trip import parse_time
from tests.events import collect_until
from tests.trips.test_arrival_stay import STAY, still, to_bravo, today
from tests.trips.test_engine_pg import DAY, a_vehicle, closes_of
from tests.trips.tracks import zones


async def test_a_tracker_silent_in_the_terminus_it_entered_is_closed_there_by_the_stale_job(api_db, worker_db):
    owner, tenant, vehicle = await a_vehicle(api_db)
    engine = EngineStore(worker_db)
    box = Outbox(worker_db, f"trips-test-{uuid4().hex[:8]}")

    track = still(to_bravo(), 30)
    [expected] = today(track)
    first = run(None, track.positions, zones(), STAY)
    assert (await engine.apply(vehicle, first)).events_written == 0, "the arrival waits on its stay"

    assert await worker_db.call_value("trips.job_close_stale_trips", timedelta(hours=6)) >= 1

    [trip] = await TripsStore(api_db).list_for_day(owner, tenant, DAY, vehicle)
    assert (trip.status, trip.close_reason, trip.stale_close, trip.end_zone) == (
        "done",
        "arrived",
        False,
        "Bravo Terminus",
    )
    assert (trip.ended_at, trip.distance_m) == (parse_time(expected["ended_at"]), expected["distance_m"])
    [close] = await collect_until(box, closes_of(vehicle), 1)
    assert (close.payload["trip_id"], close.payload["reason"]) == (str(trip.id), "arrived")

    cut = len(track.positions)
    track.at += timedelta(hours=7)
    still(track, 60)
    woke = run(first.state, track.positions[cut:], zones(), STAY, cursor=(first.cursor_time, first.cursor_seq))
    assert [t["started_at"] for t in woke.trips] == [expected["started_at"]]
    assert (await engine.apply(vehicle, woke)).events_written == 0, "the engine's own close is not announced again"
    [again] = await TripsStore(api_db).list_for_day(owner, tenant, DAY, vehicle)
    assert (again.id, again.status, again.close_reason, again.ended_at) == (
        trip.id,
        "done",
        "arrived",
        trip.ended_at,
    )
