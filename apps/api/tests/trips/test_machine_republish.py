from dataclasses import replace
from typing import Any

import pytest

from rada.core.geo import distance_m
from rada.trips.machine import Batch, MachineConfig, State, TripMachine, run
from rada.trips.positions import Position
from rada.trips.routes import Checkpoint, Route
from rada.trips.zones import ZoneSet
from tests.trips.test_machine_routes import (
    ON_THE_ROAD,
    A,
    B,
    at_alpha,
    kinds,
    route,
    stored,
    to_bravo,
    verdict,
    with_routes,
)
from tests.trips.tracks import Track, offset, zones

REPUBLISHED = pytest.mark.parametrize("after_id", ["r1", "r2"], ids=["same_ids", "new_ids"])


def published(r: Route, version: int) -> ZoneSet:
    return replace(with_routes(r), version=version)


def across_a_republish(positions: list[Position], k: int, before: Route, after: Route) -> tuple[Batch, Batch]:
    """The positions before `k` under version 1 of the set and the rest under version 2. As
    `fleet.zone_routes_auto_publish` and `fleet.zone_routes_carry` write a set again, version 2 has the same zones by
    name and place, which is all of a zone the machine sees, and its routes under new ids."""
    first = run(None, positions[:k], published(before, 1))
    cursor = (first.cursor_time, first.cursor_seq)
    rest = run(stored(first.state), positions[k:], published(after, 2), cursor=cursor)
    assert rest.reset is None
    return first, rest


def only_trip(rest: Batch) -> dict[str, Any]:
    assert rest.excursions == []
    [trip] = rest.trips
    return trip


@REPUBLISHED
def test_a_trip_open_across_a_republish_of_its_routes_keeps_the_checkpoints_it_passed_before(after_id):
    track = at_alpha().drive(east_m=4500)
    k = len(track.positions)
    positions = track.drive(east_m=5500).dwell(60).positions
    first, rest = across_a_republish(positions, k, route("r1", A, B, *ON_THE_ROAD), route(after_id, A, B, *ON_THE_ROAD))
    assert first.state["state"] == State.EN_ROUTE
    trip = only_trip(rest)
    assert verdict(trip) == ("done", "arrived", [], 4, 4)
    assert kinds(trip) == ["departed", "checkpoint", "checkpoint", "checkpoint", "checkpoint", "arrived"]


def departure(track: Track) -> int:
    m = TripMachine(MachineConfig())
    for k, p in enumerate(track.positions):
        m.observe(p, zones())
        if m.state is State.CANDIDATE:
            return k
    raise AssertionError("the track never leaves Alpha")


@REPUBLISHED
def test_a_candidate_that_passed_the_first_checkpoint_before_a_republish_is_confirmed_by_it_after(after_id):
    """The first checkpoint is beside the ping that leaves Alpha and no other, so the candidate holds it unconfirmed
    when the batch ends there, and only `reached_first` can confirm it under the republished set."""
    track = to_bravo()
    k = departure(track)
    left = track.positions[k]
    beside_the_exit = Checkpoint(*offset((left.lat, left.lon), north_m=90))
    near = [p.seq for p in track.positions if distance_m(beside_the_exit.lat, beside_the_exit.lon, p.lat, p.lon) <= 100]
    assert near == [left.seq]
    checkpoints = (beside_the_exit, *route("r", A, B, *ON_THE_ROAD).checkpoints[1:])
    before, after = (Route(id_, A, B, checkpoints, 0.9) for id_ in ("r1", after_id))
    first, rest = across_a_republish(track.positions, k + 1, before, after)
    assert first.state["state"] == State.CANDIDATE
    assert verdict(only_trip(rest)) == ("done", "arrived", [], 4, 4)
