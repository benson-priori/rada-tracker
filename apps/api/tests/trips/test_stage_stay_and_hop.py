"""Rules proposal 3: the five-minute stay applies at a stage only, so a short drop at a town terminus arrives again,
and a hop from one stage up to the next to load is a positioning run, not a trip, with the trip starting where the
vehicle loaded. A matatu that stands at Githurai 44, moves up to Mirema and stands again made one run from Mirema.
Every track here is synthetic."""

from rada.trips.events import CloseReason, NoiseKind
from rada.trips.machine import MachineConfig
from rada.trips.zones import Zone, ZoneKind, ZoneSet
from tests.trips.scenarios.cbd import Outcome, through, v3
from tests.trips.tracks import ALPHA, Track, offset

ALPHA_STAGE, NEXT_STAGE, FAR_STAGE = "Alpha Stage", "Next Stage", "Far Stage"
TOWN, NEAR_TOWN = "Town Terminus", "Near Terminus"
PROPOSAL_3 = {
    "arrive_min_stay_s": 60,
    "arrive_stay_m": 50,
    "stage_min_stay_s": 300,
    "stage_hop_m": 3000,
}


def zone(name: str, east_m: float, north_m: float, kind: ZoneKind) -> Zone:
    lat, lon = offset(ALPHA, east_m=east_m, north_m=north_m)
    return Zone(name, lat, lon, 150, True, kind.value)


ZONES = ZoneSet(
    1,
    (
        zone(ALPHA_STAGE, 0, 0, ZoneKind.STAGE),
        zone(NEXT_STAGE, 0, 1800, ZoneKind.STAGE),
        zone(FAR_STAGE, 0, -4000, ZoneKind.STAGE),
        zone(TOWN, 0, 10000, ZoneKind.TERMINUS),
        zone(NEAR_TOWN, 2000, 0, ZoneKind.TERMINUS),
    ),
)


def replay(track: Track, **changed: float) -> Outcome:
    return through(v3(**(PROPOSAL_3 | changed)), track.positions, ZONES)


def legs(outcome: Outcome) -> list[tuple[str | None, str | None, str]]:
    return [(t["start_zone"], t["end_zone"], t["reason"]) for t in outcome.trips]


def from_alpha() -> Track:
    return Track(here=ALPHA).dwell(60)


def test_a_four_minute_drop_in_town_arrives_on_the_terminus_stay():
    outcome = replay(from_alpha().drive(north_m=10000).dwell(240).drive(north_m=2000))
    assert legs(outcome)[0] == (ALPHA_STAGE, TOWN, CloseReason.ARRIVED.value)


def test_the_same_drop_at_a_stage_passes_and_the_trip_goes_on():
    outcome = replay(from_alpha().drive(north_m=-4000).dwell(240).drive(north_m=-2000))
    assert legs(outcome) == [(ALPHA_STAGE, None, CloseReason.GAP.value)]
    assert FAR_STAGE in outcome.trips[0]["via"]


def test_a_wait_of_the_stage_stay_at_a_stage_beyond_the_hop_arrives():
    outcome = replay(from_alpha().drive(north_m=-4000).dwell(360))
    assert legs(outcome) == [(ALPHA_STAGE, FAR_STAGE, CloseReason.ARRIVED.value)]


def test_a_hop_to_the_next_stage_is_positioning_and_the_trip_starts_where_it_loaded():
    outcome = replay(from_alpha().drive(north_m=1800).dwell(600).drive(north_m=8200).dwell(400))
    assert legs(outcome) == [(NEXT_STAGE, TOWN, CloseReason.ARRIVED.value)]
    assert [(n["zone"], n["kind"]) for n in outcome.noise] == [(ALPHA_STAGE, NoiseKind.POSITIONING.value)]


def test_with_the_hop_off_the_same_run_is_a_trip():
    outcome = replay(from_alpha().drive(north_m=1800).dwell(600), stage_hop_m=0)
    assert legs(outcome) == [(ALPHA_STAGE, NEXT_STAGE, CloseReason.ARRIVED.value)]


def test_a_run_that_went_far_and_came_back_to_the_next_stage_is_a_trip():
    outcome = replay(from_alpha().drive(east_m=-4000).drive(east_m=4000, north_m=1800).dwell(600))
    assert legs(outcome) == [(ALPHA_STAGE, NEXT_STAGE, CloseReason.ARRIVED.value)]
    assert outcome.noise == []


def test_a_short_run_from_a_stage_to_a_terminus_is_still_a_trip():
    outcome = replay(from_alpha().drive(east_m=2000).dwell(400))
    assert legs(outcome) == [(ALPHA_STAGE, NEAR_TOWN, CloseReason.ARRIVED.value)]


def test_with_no_stage_stay_a_stage_asks_the_same_stay_as_a_terminus():
    stage, terminus = ZONES.zones[0], ZONES.zones[3]
    assert [MachineConfig(arrive_min_stay_s=60).stay_at(z) for z in (stage, terminus)] == [60, 60]
    assert [MachineConfig(arrive_min_stay_s=60, stage_min_stay_s=300).stay_at(z) for z in (stage, terminus)] == [
        300,
        60,
    ]
