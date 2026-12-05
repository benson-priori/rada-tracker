"""A run that drives round a town's termini without standing in any, and turns for home there, arrived in town: at
the first terminus it entered, and the vehicle leaves from the last one it left. The town here copies the shape of
Nairobi's Ronald Ngala, Kencom and Odeon on 2026-11-28 to 12-03: three 150 m circles 120 m apart edge to edge, a
morning run in from home past each with stops of a minute or less, its farthest point within 50 m of one circle's edge,
just outside it or just inside, then out by another road toward home. A run that leaves town on the far side drove
through. Every track here is synthetic."""

import json
from itertools import pairwise

import pytest

from rada.core.geo import distance_m
from rada.trips.events import CloseReason
from rada.trips.outings import GROUP_GAP_M, NoiseConfig, run
from rada.trips.zones import Zone, ZoneKind, ZoneSet
from tests.trips.scenarios.cbd import through, v3
from tests.trips.tracks import BASE, Track, offset

HOME, NEAR, MIDDLE, FAR, BEYOND = "Home Terminus", "Near Stage", "Middle Terminus", "Far Terminus", "Beyond Terminus"
RADIUS = 150
NEAR_E, MIDDLE_E, FAR_E = 9700, 10120, 10540
"""Each town circle's centre, metres east of home: 420 m apart, so 120 m apart edge to edge."""
PROPOSAL = {
    "arrive_min_stay_s": 60,
    "stage_min_stay_s": 300,
    "stage_hop_m": 3000,
    "arrive_stay_m": 50,
    "park_radius_m": 4000,
    "edge_m": 150,
}
"""Rules proposal 3."""


def town(gap_m: float = 0) -> ZoneSet:
    def at(name: str, east_m: float, kind: str = "") -> Zone:
        lat, lon = offset(BASE, east_m=east_m)
        return Zone(name, lat, lon, RADIUS, True, kind)

    return ZoneSet(
        1,
        (
            at(HOME, 0),
            at(NEAR, NEAR_E, ZoneKind.STAGE),
            at(MIDDLE, MIDDLE_E),
            at(FAR, FAR_E),
            at(BEYOND, 16000),
        ),
    )


def legs(trips: list[dict]) -> list[tuple[str | None, str | None, str]]:
    return [(t["start_zone"], t["end_zone"], t["reason"]) for t in trips]


def into_town(far_e: float) -> Track:
    """From home east into town, a 40 s stop at the near stage when the run gets that far, on to `far_e`."""
    track = Track(here=BASE).dwell(120).drive(east_m=NEAR_E - 100, kmh=50).drive(east_m=100, kmh=20).dwell(40)
    return track.drive(east_m=far_e - NEAR_E, kmh=20)


def home_from(track: Track, far_e: float) -> Track:
    """From `far_e` out by a road north-west, then straight home, standing there."""
    track.drive(east_m=-360, north_m=480, kmh=25)
    return track.drive(east_m=-(far_e - 360), north_m=-480, kmh=50).dwell(180)


def proposal(**changed: float) -> object:
    return v3(**(PROPOSAL | {"group_gap_m": GROUP_GAP_M} | changed))


def entry_close(track: Track) -> dict:
    """The trip as arriving on entering the near stage closes it."""
    return through(proposal(arrive_min_stay_s=0, stage_min_stay_s=0), track.positions, town()).trips[0]


TURNS = {
    "just outside the far circle": (FAR_E + RADIUS + 50, FAR),
    "just outside the middle circle": (MIDDLE_E + RADIUS + 20, MIDDLE),
    "just outside the near stage": (NEAR_E + RADIUS + 33, NEAR),
    "just outside the near stage, barely": (NEAR_E + RADIUS + 8, NEAR),
    "clipping the middle circle's side": (MIDDLE_E + RADIUS - 6, MIDDLE),
    "inside the far circle": (FAR_E + RADIUS - 22, FAR),
}
"""Where the run's farthest point lay, metres east of home, and the last terminus it left: the far points of the real
runs, measured from the nearest circle's edge."""


@pytest.mark.parametrize(("far_e", "last"), TURNS.values(), ids=TURNS.keys())
def test_turning_for_home_in_town_arrived_at_the_first_terminus_and_left_from_the_last(far_e, last):
    track = home_from(into_town(far_e), far_e)
    out = through(proposal(), track.positions, town())
    assert legs(out.trips) == [(HOME, NEAR, "arrived"), (last, HOME, "arrived")]
    assert out.trips[0] == entry_close(track), "closed at the entry with the figures it had then"
    assert out.trips[1]["started_at"] > out.trips[0]["ended_at"]
    assert out.noise == []


def test_a_turn_in_town_is_the_rule_proposal_3_missed():
    """Without the group, a turn just outside a circle is no turn: the run passes through town and goes home as one
    trip, and the morning's trip into town is lost."""
    track = home_from(into_town(FAR_E + RADIUS + 50), FAR_E + RADIUS + 50)
    out = through(proposal(group_gap_m=0), track.positions, town())
    assert legs(out.trips) == [(HOME, HOME, CloseReason.RETURNED_TO_ORIGIN.value)]


def test_the_next_trip_counts_the_road_driven_from_the_last_terminus():
    far_e = FAR_E + RADIUS + 50
    positions = home_from(into_town(far_e), far_e).positions
    far, home = (offset(BASE, east_m=e) for e in (FAR_E, 0))
    inside = [distance_m(*far, p.lat, p.lon) <= RADIUS for p in positions]
    out_of_far = max(i for i, x in enumerate(inside) if x) + 1
    at_home = [i for i, p in enumerate(positions) if i > out_of_far and distance_m(*home, p.lat, p.lon) <= RADIUS][1]
    road = sum(distance_m(a.lat, a.lon, b.lat, b.lon) for a, b in pairwise(positions[out_of_far : at_home + 1]))
    back = through(proposal(), positions, town()).trips[1]
    assert abs(back["distance_m"] - road) <= 1, "the road from the far circle home, not the straight line from it"


def test_driving_through_town_and_out_the_far_side_is_one_trip():
    track = into_town(FAR_E).drive(east_m=16000 - FAR_E, kmh=40).dwell(180)
    out = through(proposal(), track.positions, town())
    [trip] = out.trips
    assert (trip["start_zone"], trip["end_zone"], trip["reason"]) == (HOME, BEYOND, "arrived")
    assert {NEAR, MIDDLE, FAR} <= set(trip["via"])
    assert out.trips == through(proposal(group_gap_m=0), track.positions, town()).trips


def test_leaving_town_sideways_away_from_home_drives_through():
    track = into_town(FAR_E).drive(north_m=3000, kmh=40)
    batch = run(None, track.positions, town(), NoiseConfig(**PROPOSAL))
    assert [t["status"] for t in batch.trips] == ["live"]


def test_a_departure_from_a_town_terminus_out_through_the_others_is_one_trip():
    track = Track(here=offset(BASE, east_m=FAR_E)).dwell(120).drive(east_m=-FAR_E, kmh=40).dwell(180)
    out = through(proposal(), track.positions, town())
    assert legs(out.trips) == [(FAR, HOME, "arrived")]


def test_standing_for_the_stay_in_town_still_arrives_where_it_stood():
    track = home_from(into_town(MIDDLE_E).dwell(90), MIDDLE_E)
    out = through(proposal(), track.positions, town())
    assert legs(out.trips) == [(HOME, MIDDLE, "arrived"), (MIDDLE, HOME, "arrived")]


def stored(state: dict) -> dict:
    return json.loads(json.dumps(state))


def test_a_machine_stopped_at_any_fix_in_town_and_restored_ends_the_same():
    config = NoiseConfig(loop_max_m=1500, loop_merge_s=900, **PROPOSAL)
    track = into_town(FAR_E + RADIUS + 50)
    town_from = len(track.positions) - 60
    positions = home_from(track, FAR_E + RADIUS + 50).positions
    whole = run(None, positions, town(), config)
    saw_group = False
    for k in range(town_from, town_from + 140):
        first = run(None, positions[:k], town(), config)
        saw_group = saw_group or "group" in first.state
        rest = run(stored(first.state), positions[k:], town(), config, (first.cursor_time, first.cursor_seq))
        assert rest.reset is None, k
        done = [t for t in first.trips if t["status"] != "live"]
        assert done + rest.trips == whole.trips, k
        assert first.events + rest.events == whole.events, k
        assert rest.state == whole.state, k
    assert saw_group, "some cut fell while the run was driving round town"


def test_a_state_saved_before_groups_counted_reads_as_no_group():
    config = NoiseConfig(loop_max_m=1500, loop_merge_s=900, **PROPOSAL)
    first = run(None, into_town(MIDDLE_E + RADIUS + 20).positions, town(), config)
    assert "group" in first.state
    state = stored(first.state)
    del state["group"]
    again = run(state, [], town(), config, (first.cursor_time, first.cursor_seq))
    assert again.reset is None and "group" not in again.state


@pytest.mark.parametrize(
    ("state", "why"),
    [
        ({"members": [NEAR]}, "one member"),
        ({"last": None}, "no last terminus"),
    ],
)
def test_a_group_pass_that_cannot_be_read_starts_the_machine_fresh(state, why):
    config = NoiseConfig(loop_max_m=1500, loop_merge_s=900, **PROPOSAL)
    first = run(None, into_town(MIDDLE_E + RADIUS + 20).positions, town(), config)
    saved = stored(first.state)
    saved["group"] |= state
    again = run(saved, [], town(), config, (first.cursor_time, first.cursor_seq))
    assert again.reset is not None, why


def test_groups_chain_termini_within_the_link_and_leave_the_rest_alone():
    zones = town()
    [group] = zones.groups(GROUP_GAP_M)
    assert group.names == {NEAR, MIDDLE, FAR}, "the near stage and the far circle link through the middle one"
    assert zones.groups(100) == (), "120 m apart is beyond a 100 m link"
    assert zones.groups(0) == ()
    lat, lon = offset(BASE, east_m=FAR_E + RADIUS + GROUP_GAP_M / 2 - 1)
    assert group.holds(lat, lon) and not group.holds(*offset(BASE, east_m=FAR_E + RADIUS + GROUP_GAP_M / 2 + 1))


def test_a_service_place_or_a_zone_that_is_not_a_terminus_is_in_no_group():
    lat, lon = offset(BASE, east_m=MIDDLE_E, north_m=RADIUS * 2 + 50)
    wash = Zone("Wash", lat, lon, RADIUS, True, ZoneKind.CAR_WASH)
    plain = Zone("Plain", *offset(BASE, east_m=MIDDLE_E, north_m=-(RADIUS * 2 + 50)), RADIUS, False)
    zones = ZoneSet(1, (*town().zones, wash, plain))
    [group] = zones.groups(GROUP_GAP_M)
    assert group.names == {NEAR, MIDDLE, FAR}
