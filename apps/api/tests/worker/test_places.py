import asyncio
import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from rada.adapters.clock import FakeClock
from rada.adapters.geocoder import FakeGeocoder, cell_for
from rada.core.errors import DbUnavailable, Invalid, NotFound
from rada.core.outbox import Event
from rada.fleet.jobs import FleetJobs
from rada.fleet.models import Observed
from rada.worker.places import QUIET_S, PlaceLearner
from tests.contract import RecordingDb
from tests.worker.support import AT, records

TRIP = UUID("6f1c0d2e-0000-4000-8000-000000000001")
TENANT = UUID("6f1c0d2e-0000-4000-8000-000000000002")
VEHICLE = UUID("6f1c0d2e-0000-4000-8000-000000000003")
END = (-1.28333, 36.81667)
ENDED = "2026-10-23T07:40:00.000000+00:00"


class Fleet:
    def __init__(self, *errors: Exception):
        self.calls: list[dict] = []
        self.errors = list(errors)

    async def observe_place(self, **kw) -> Observed:
        self.calls.append(kw)
        if self.errors:
            raise self.errors.pop(0)
        return Observed(uuid4(), True, 1)


class Stalled(FakeGeocoder):
    async def reverse(self, lat: float, lon: float):
        await asyncio.sleep(5)
        return await super().reverse(lat, lon)


def closed(reason: str = "turned_back", end: tuple[float, float] | None = END, **payload) -> Event:
    body = {
        "trip_id": str(TRIP),
        "tenant_id": str(TENANT),
        "vehicle_id": str(VEHICLE),
        "reason": reason,
        "status": "short",
        "ended_at": ENDED,
        "at": ENDED,
        "end": None if end is None else {"lat": end[0], "lon": end[1]},
    }
    return Event(7, f"vehicle:{VEHICLE}", "trips.trip_closed", body | payload, AT)


def learner(fleet: Fleet | None = None, geocoder: FakeGeocoder | None = None, **kw):
    fleet, geocoder, clock = fleet or Fleet(), geocoder or FakeGeocoder(), FakeClock(AT)
    return PlaceLearner(fleet, geocoder, clock, **kw), fleet, geocoder, clock


@pytest.mark.parametrize(("reason", "kind"), [("turned_back", "turn"), ("long_stop", "stop")])
async def test_a_turn_back_or_a_long_stop_is_counted_at_its_end_cell_with_the_geocoders_name(reason, kind):
    lp, fleet, geo, _ = learner()
    geo.add(*END, "Kencom Stage")
    await lp.handlers["trips.trip_closed"](closed(reason))
    assert fleet.calls == [
        {
            "tenant": TENANT,
            "vehicle": VEHICLE,
            "trip": TRIP,
            "kind": kind,
            "cell": cell_for(*END),
            "lat": END[0],
            "lon": END[1],
            "at": datetime(2026, 10, 23, 7, 40, tzinfo=UTC),
            "name": "Kencom Stage",
        }
    ]


@pytest.mark.parametrize(
    ("ended", "asked"),
    [
        ("2026-10-23T16:59:00+00:00", True),
        ("2026-10-23T17:00:00+00:00", False),
        ("2026-10-23T23:30:00+00:00", False),
        ("2026-10-23T01:59:00+00:00", False),
        ("2026-10-23T02:00:00+00:00", True),
    ],
)
async def test_a_long_stop_that_starts_at_night_is_counted_unnamed_without_a_lookup(ended, asked):
    lp, fleet, geo, _ = learner()
    geo.add(*END, "Kencom Stage")
    await lp.trip_closed(closed("long_stop", ended_at=ended))
    assert ([c["name"] for c in fleet.calls], len(geo.calls) == 1) == (["Kencom Stage" if asked else None], asked)


async def test_a_turn_back_at_night_is_still_named_because_it_is_on_the_road():
    lp, fleet, geo, _ = learner()
    geo.add(*END, "Kencom Stage")
    await lp.trip_closed(closed("turned_back", ended_at="2026-10-23T19:30:00+00:00"))
    assert [c["name"] for c in fleet.calls] == ["Kencom Stage"]


@pytest.mark.parametrize("reason", ["arrived", "short_turn", "gap", "stale"])
async def test_every_other_close_is_passed_over_without_a_lookup(reason):
    lp, fleet, geo, _ = learner()
    await lp.trip_closed(closed(reason))
    assert (fleet.calls, geo.calls) == ([], [])


async def test_a_close_with_no_end_point_is_passed_over():
    lp, fleet, geo, _ = learner()
    await lp.trip_closed(closed("long_stop", end=None))
    assert (fleet.calls, geo.calls) == ([], [])


async def test_a_place_the_geocoder_cannot_name_is_counted_unnamed():
    lp, fleet, geo, _ = learner()
    geo.nothing_at(*END)
    await lp.trip_closed(closed())
    assert [c["name"] for c in fleet.calls] == [None]


@pytest.mark.parametrize("failure", ["temporary", "permanent", "indeterminate"])
async def test_a_geocoder_failure_counts_the_visit_unnamed_and_stops_asking_for_a_while(failure, caplog):
    lp, fleet, geo, clock = learner()
    geo.fail_next(failure)
    await lp.trip_closed(closed())
    await lp.trip_closed(closed())
    assert [c["name"] for c in fleet.calls] == [None, None]
    assert geo.calls == []
    clock.advance(QUIET_S)
    await lp.trip_closed(closed())
    assert fleet.calls[-1]["name"] is not None
    assert len(geo.calls) == 1
    (line,) = records(caplog, "places.geocoder_failed")
    assert (line.levelname, line.code) == ("WARNING", f"fake_{failure}")


async def test_a_lookup_past_its_bound_counts_the_visit_unnamed_instead_of_reaching_the_handler_timeout():
    lp, fleet, _, _ = learner(geocoder=Stalled(), name_timeout=0.01)
    async with asyncio.timeout(1):
        await lp.trip_closed(closed())
    assert [c["name"] for c in fleet.calls] == [None]


async def test_a_name_the_database_refuses_is_dropped_and_the_visit_still_counts(caplog):
    lp, fleet, geo, _ = learner(Fleet(Invalid("bad name", code="name_invalid")))
    geo.add(*END, "Stage 7")
    await lp.trip_closed(closed())
    assert [c["name"] for c in fleet.calls] == ["Stage 7", None]
    (line,) = records(caplog, "places.name_refused")
    assert (line.levelname, line.event_id) == ("WARNING", 7)
    assert "Stage 7" not in caplog.text


@pytest.mark.parametrize(
    "error",
    [
        NotFound("no trip", code="trip_not_found"),
        Invalid("off the cell", code="point_invalid"),
        Invalid("kind", code="kind_invalid"),
        DbUnavailable("down"),
    ],
)
async def test_a_refusal_or_an_outage_is_raised_for_the_outbox_to_judge(error):
    lp, fleet, _, _ = learner(Fleet(error))
    with pytest.raises(type(error)):
        await lp.trip_closed(closed())
    assert len(fleet.calls) == 1


async def test_a_refused_name_is_not_retried_twice():
    lp, fleet, geo, _ = learner(Fleet(*[Invalid("bad name", code="name_invalid")] * 2))
    geo.add(*END, "Stage 7")
    with pytest.raises(Invalid):
        await lp.trip_closed(closed())
    assert [c["name"] for c in fleet.calls] == ["Stage 7", None]


@pytest.mark.parametrize(
    "payload",
    [
        {"trip_id": None},
        {"tenant_id": "not-a-uuid"},
        {"ended_at": "2026-10-23T00:40:00"},
        {"ended_at": "yesterday"},
        {"end": {"lat": "north", "lon": 36.8}},
        {"end": {"lon": 36.8}},
    ],
)
async def test_a_malformed_event_fails_as_poison_before_any_write(payload):
    lp, fleet, _, _ = learner()
    with pytest.raises((TypeError, ValueError, KeyError)):
        await lp.trip_closed(closed(**payload))
    assert fleet.calls == []


async def test_an_unnamed_visit_reaches_the_procedure_as_the_worker_with_a_null_name():
    db = RecordingDb(
        "rada_worker", {"fleet.learned_place_observe": {"place_id": uuid4(), "is_new": False, "visits": 4}}
    )
    geo = FakeGeocoder()
    geo.nothing_at(*END)
    await PlaceLearner(FleetJobs(db), geo, FakeClock(AT)).trip_closed(closed("long_stop"))
    cell = cell_for(*END)
    assert db.args_of("fleet.learned_place_observe") == (
        TENANT,
        VEHICLE,
        TRIP,
        "stop",
        cell.size,
        cell.lat,
        cell.lon,
        END[0],
        END[1],
        datetime(2026, 10, 23, 7, 40, tzinfo=UTC),
        None,
    )


def test_the_bounds_must_be_positive():
    for kw in ({"name_timeout": 0}, {"quiet": -1}):
        with pytest.raises(ValueError, match="place_learner_invalid"):
            learner(**kw)


async def test_the_log_carries_no_coordinates_or_names(caplog):
    caplog.set_level(logging.INFO, "rada.worker.places")
    lp, _, geo, _ = learner()
    geo.fail_next("temporary")
    await lp.trip_closed(closed())
    assert str(END[0]) not in caplog.text
