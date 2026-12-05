"""A matatu that leaves its stage touting creeps up the road for passengers, often for longer than the first checkpoint
window, before it drives off to town. The shape copies Githurai 45 on 2026-12-04: a 200 m stage, about 800 m crawled in
over ten minutes with short stands, then the run to town past a learned route's first checkpoint. Under a stay the
window starts again each time the crawl gets farther from the stage while it is within the loop radius, so the run is
a trip from the stage; standing by the stage, or crawling on beyond the loop radius, still runs the window out. Every
track here is synthetic."""

import json
from datetime import datetime, timedelta

import pytest

from rada.trips.events import CloseReason, NoiseKind, StateReset
from rada.trips.outings import NoiseConfig, run
from rada.trips.positions import Position
from rada.trips.routes import Checkpoint, Route
from rada.trips.zones import Zone, ZoneKind, ZoneSet
from tests.trips.scenarios.cbd import LOOP_MAX_M, LOOP_MERGE_S, Outcome, through, v3
from tests.trips.tracks import ALPHA, Track, offset

STAGE, TOWN = "Home Stage", "Town Terminus"
STAGE_RADIUS = 200
CHECKPOINT_N, TOWN_N = 3000, 12000
"""The route's first checkpoint and the town terminus, metres north of the stage: the checkpoint lies beyond the loop
radius, as route learning places it."""
CONFIG = {
    "zone_debounce_pings": 2,
    "first_checkpoint_window_s": 600,
    "confirm_travel_m": 1000,
    "arrive_min_stay_s": 60,
    "arrive_stay_m": 50,
    "stage_min_stay_s": 300,
    "stage_hop_m": 3000,
}
NO_STAY = CONFIG | {"arrive_min_stay_s": 0, "stage_min_stay_s": 0}


def north(m: float) -> tuple[float, float]:
    return offset(ALPHA, north_m=m)


ZONES = ZoneSet(
    1,
    (
        Zone(STAGE, *ALPHA, STAGE_RADIUS, True, ZoneKind.STAGE.value),
        Zone(TOWN, *north(TOWN_N), 150, True, ZoneKind.TERMINUS.value),
    ),
    (Route("r-home-town", STAGE, TOWN, (Checkpoint(*north(CHECKPOINT_N)), Checkpoint(*north(7000))), 0.9),),
)


def replay(track: Track, config: dict[str, float] = CONFIG) -> Outcome:
    return through(v3(**config), track.positions, ZONES)


def legs(outcome: Outcome) -> list[tuple[str | None, str | None, str]]:
    return [(t["start_zone"], t["end_zone"], t["reason"]) for t in outcome.trips]


def noise(outcome: Outcome) -> list[tuple[str, str, bool]]:
    return [(n["zone"], n["kind"], n["returned_at"] is not None) for n in outcome.noise]


def out_of_the_stage() -> Track:
    return Track(here=ALPHA).dwell(60).drive(north_m=STAGE_RADIUS, kmh=20)


def crawl(track: Track) -> Track:
    """Four creeps of 200 m at walking pace, a minute's stand after each: 800 m in 13.6 minutes."""
    for _ in range(4):
        track.drive(north_m=200, kmh=5).dwell(60)
    return track


def crawled_m() -> float:
    return STAGE_RADIUS + 800


def to_town(track: Track, from_m: float) -> Track:
    return track.drive(north_m=TOWN_N - from_m, kmh=40).dwell(400)


def test_a_crawl_out_of_the_stage_then_the_run_to_town_is_one_trip_from_the_stage():
    track = out_of_the_stage()
    left_by = track.at
    outcome = replay(to_town(crawl(track), crawled_m()))
    assert legs(outcome) == [(STAGE, TOWN, CloseReason.ARRIVED.value)]
    assert outcome.noise == []
    started = datetime.fromisoformat(outcome.trips[0]["started_at"])
    assert started <= left_by + timedelta(seconds=10), "the trip starts where it left the stage"


def test_without_a_stay_the_window_runs_from_leaving_as_before_and_the_run_is_lost():
    """What the engine in force makes of it: the window ends while the matatu crawls, the departure ends as nothing,
    and the run to town that follows is no trip."""
    outcome = replay(to_town(crawl(out_of_the_stage()), crawled_m()), NO_STAY)
    assert legs(outcome) == []
    assert noise(outcome) == [(STAGE, NoiseKind.LOOP.value, False)]


def test_a_crawl_then_back_to_the_stage_is_a_holding_loop_not_a_trip():
    track = crawl(out_of_the_stage()).drive(north_m=-crawled_m(), kmh=20).dwell(600)
    outcome = replay(track)
    assert legs(outcome) == []
    assert noise(outcome) == [(STAGE, NoiseKind.LOOP.value, True)], "back where it left, not dropped on the way"


def test_standing_by_the_stage_runs_the_window_out_whatever_the_gps_jitter():
    """It stands 600 m out for eleven minutes, its fixes wandering sideways a little farther each time: farther from
    the stage by a fraction of a metre, never by `arrive_stay_m`."""
    track = out_of_the_stage().drive(north_m=400, kmh=20)
    for i in range(11):
        track.dwell(55).glitch(east_m=10 + 2 * i)
    outcome = replay(to_town(track, STAGE_RADIUS + 400))
    assert legs(outcome) == []
    assert noise(outcome) == [(STAGE, NoiseKind.LOOP.value, False)]


def test_crawling_on_beyond_the_loop_radius_runs_the_window_out():
    """It creeps without stopping from the stage to 2.6 km out: past the loop radius the pace no longer starts the
    window again, and ten minutes on it is still short of the checkpoint."""
    track = out_of_the_stage().drive(north_m=2400, kmh=5)
    outcome = replay(to_town(track, STAGE_RADIUS + 2400))
    assert legs(outcome) == []
    assert noise(outcome) == [(STAGE, NoiseKind.LOOP.value, False)]
    assert LOOP_MAX_M + 600 * 5 / 3.6 < STAGE_RADIUS + 2400 < CHECKPOINT_N - 100


def stored(state: dict) -> dict:
    return json.loads(json.dumps(state))


def config() -> NoiseConfig:
    return NoiseConfig(loop_max_m=LOOP_MAX_M, loop_merge_s=LOOP_MERGE_S, **CONFIG)


def test_a_machine_stopped_at_any_fix_of_the_crawl_and_restored_ends_the_same():
    start = len(out_of_the_stage().positions)
    positions = to_town(crawl(out_of_the_stage()), crawled_m()).positions
    whole = run(None, positions, ZONES, config())
    assert [(t["start_zone"], t["end_zone"]) for t in whole.trips] == [(STAGE, TOWN)]
    saw_crawl = False
    for k in range(start, start + 200):
        first = run(None, positions[:k], ZONES, config())
        saw_crawl = saw_crawl or "crawl" in first.state
        rest = run(stored(first.state), positions[k:], ZONES, config(), (first.cursor_time, first.cursor_seq))
        assert rest.reset is None, k
        done = [t for t in first.trips if t["status"] != "live"]
        assert done + rest.trips == whole.trips, k
        assert first.events + rest.events == whole.events, k
        assert rest.state == whole.state, k
    assert saw_crawl, "some cut fell while the window had started again"


def early_in_the_crawl() -> tuple[list[Position], dict, tuple[datetime, int]]:
    """The machine stopped five minutes into the crawl, its window still running."""
    positions = to_town(crawl(out_of_the_stage()), crawled_m()).positions
    k = len(out_of_the_stage().positions) + 60
    first = run(None, positions[:k], ZONES, config())
    assert first.state["state"] == "candidate" and "crawl" in first.state and "through_at" not in first.state
    return positions[k:], stored(first.state), (first.cursor_time, first.cursor_seq)


def test_a_state_saved_before_crawls_counted_resumes_the_same():
    rest, state, cursor = early_in_the_crawl()
    del state["crawl"]
    again = run(state, rest, ZONES, config(), cursor)
    assert again.reset is None
    assert [(t["start_zone"], t["end_zone"]) for t in again.trips] == [(STAGE, TOWN)]


@pytest.mark.parametrize(("crawl", "why"), [(["noon", 300.0], "time"), ([None, "far"], "metres"), ([], "shape")])
def test_a_crawl_that_cannot_be_read_starts_the_machine_fresh(crawl, why):
    rest, state, cursor = early_in_the_crawl()
    if crawl and crawl[0] is None:
        crawl = [state["crawl"][0], crawl[1]]
    state["crawl"] = crawl
    again = run(state, rest, ZONES, config(), cursor)
    assert again.reset is StateReset.STATE_INVALID, why


def test_a_crawl_outside_a_departure_starts_the_machine_fresh():
    rest, state, cursor = early_in_the_crawl()
    at_end = run(None, to_town(crawl(out_of_the_stage()), crawled_m()).positions, ZONES, config())
    assert at_end.state["state"] == "at_terminus"
    again = run(stored(at_end.state) | {"crawl": state["crawl"]}, [], ZONES, config(), cursor)
    assert again.reset is StateReset.STATE_INVALID
