"""A place renamed while a trip is open is still the same place. Every track is cut wherever the engine's saved state
changes shape, the rest is read under the set with the place renamed, and the batch must be the one the old names would
have made, with the new name in it: the trips, the events, the noise runs and the state left behind."""

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime
from typing import Any

import pytest

from rada.trips.engines import V1, V2, V3, TripEngine
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
from rada.trips.renames import renamed
from rada.trips.zones import Zone, ZoneSet
from tests.trips.tracks import ALPHA, Track, zones

OLD, NEW, OLD_SLUG, NEW_SLUG = "Alpha Stage", "Kwa Alpha", "alpha-stage", "kwa-alpha"
STAY = 120
ENGINES = pytest.mark.parametrize(
    "engine",
    [V1(), V2(), V3(), V2(MachineConfig(arrive_min_stay_s=STAY)), V3(NoiseConfig(arrive_min_stay_s=STAY))],
    ids=["v1", "v2", "v3", "v2_stay", "v3_stay"],
)
TRACKS = {
    "out_and_back": lambda: Track(here=ALPHA).dwell(300).drive(east_m=6000).drive(east_m=-6000).dwell(300),
    "to_bravo_and_home": lambda: (
        Track(here=ALPHA).dwell(300).drive(east_m=10000).dwell(300).drive(east_m=-10000).dwell(300)
    ),
    "a_short_loop": lambda: Track(here=ALPHA).dwell(300).drive(east_m=900).drive(east_m=-900).dwell(300),
}


def with_alpha_called(name: str, *aliases: str, of: ZoneSet | None = None) -> ZoneSet:
    of = of or zones()
    return replace(of, zones=tuple(replace(z, name=name, aliases=aliases) if z.name == OLD else z for z in of.zones))


def shape(value: Any) -> Any:
    """What a state holds, without its figures: its keys, its flags and its words, but no number or time."""
    if isinstance(value, dict):
        return {k: shape(v) for k, v in value.items() if k != "stay"}
    return value if value is None or isinstance(value, bool) or (isinstance(value, str) and ":" not in value) else "~"


def cuts(engine: TripEngine, positions: list[Position]) -> Iterator[tuple[int, dict[str, Any], tuple[datetime, int]]]:
    """Each position whose saved state has another shape than the one before, with that state and its cursor."""
    state: dict[str, Any] | None = None
    cursor = None
    last = None
    for k, p in enumerate(positions[:-1], start=1):
        batch = engine.run(state, [p], zones(), cursor)
        state, cursor = json.loads(json.dumps(batch.state)), (batch.cursor_time, batch.cursor_seq)
        if (now := shape(state)) != last:
            last = now
            yield k, state, cursor


def as_json(engine: TripEngine, state, positions, zone_set: ZoneSet, cursor) -> str:
    batch = engine.run(state, positions, zone_set, cursor)
    assert batch.reset is None
    return json.dumps([batch.state, batch.trips, batch.events, batch.excursions], sort_keys=True)


@ENGINES
@pytest.mark.parametrize("track", TRACKS)
@pytest.mark.parametrize("aliases", [(OLD,), ()], ids=["kept_as_other_name", "told_by_its_place"])
def test_a_rename_at_any_moment_of_a_run_changes_nothing_but_the_name(engine, track, aliases):
    positions = TRACKS[track]().positions
    after = with_alpha_called(NEW, *aliases)
    tried = 0
    for k, state, cursor in cuts(engine, positions):
        tried += 1
        expected = as_json(engine, state, positions[k:], zones(), cursor)
        got = as_json(engine, state, positions[k:], after, cursor)
        assert got == expected.replace(OLD, NEW).replace(OLD_SLUG, NEW_SLUG), f"renamed after position {k}"
    assert tried >= 4


@ENGINES
def test_a_vehicle_back_where_it_started_has_not_arrived_somewhere_new(engine):
    positions = TRACKS["out_and_back"]().positions
    k = len(positions) // 2
    first = engine.run(None, positions[:k], zones())
    rest = engine.run(first.state, positions[k:], with_alpha_called(NEW, OLD), (first.cursor_time, first.cursor_seq))
    ends = {(t["start_zone"], t["end_zone"]) for t in rest.trips if t["end_zone"]}
    assert ends <= {(NEW, NEW), (None, NEW)}


def test_a_state_in_the_names_of_the_set_is_the_very_same_object():
    state = V3().run(None, TRACKS["to_bravo_and_home"]().positions[:40], zones()).state
    assert renamed(state, zones()) is state
    assert renamed(None, zones()) is None


def test_the_other_names_decide_before_the_place_where_two_zones_share_a_centre():
    town = Zone("Town", *ALPHA, 2000, True)
    stage = Zone("Stage", *ALPHA, 100, True)
    after = ZoneSet(2, (replace(town, name="Mji", aliases=("Town",)), stage))
    assert after.called_now("Town", *ALPHA) == "Mji"
    assert after.called_now("Stage", *ALPHA) == "Stage"


def test_a_name_kept_by_two_places_is_told_by_the_place_and_one_whose_place_is_gone_stays():
    a, b = zones().zones[:2]
    both = ZoneSet(2, (replace(a, name="A", aliases=("Old",)), replace(b, name="B", aliases=("Old",))))
    assert both.called_now("Old", b.lat, b.lon) == "B"
    assert both.called_now("Old", a.lat + 1, a.lon) == "Old"


def test_gaining_an_other_name_is_not_a_change_of_place():
    assert with_alpha_called(OLD, "Kwa Alpha").zones == zones().zones


@pytest.mark.parametrize(
    "state", [{"schema": 1, "trip": {"route_key": 5, "start_zone": OLD, "origin": list(ALPHA)}}, {"zone": [1, "x"]}]
)
def test_a_state_no_engine_can_read_is_left_for_the_engine_to_refuse(state):
    renamed(state, with_alpha_called(NEW))
    assert V2().run(state, [], with_alpha_called(NEW)).reset is not None
