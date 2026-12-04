"""Rules proposal 2: a terminus on a through road counts as an arrival only when the vehicle turns back there or
waits five minutes. A matatu that drops passengers at Mirema in a minute or four and carries on up Kamiti Road
passes; one that stands for its next load, or turns for home, arrives. Every track here is synthetic."""

from rada.trips.events import CloseReason
from rada.trips.machine import MachineConfig, run
from tests.trips.tracks import ALPHA, Track, zones

ALPHA_STAGE, BRAVO = "Alpha Stage", "Bravo Terminus"
TURN_OR_WAIT = MachineConfig(arrive_min_stay_s=300, arrive_stay_m=50)


def closed(trips: list[dict]) -> list[dict]:
    return [t for t in trips if t["status"] != "live"]


def legs(trips: list[dict]) -> list[tuple[str | None, str | None, str]]:
    return [(t["start_zone"], t["end_zone"], t["reason"]) for t in trips]


def to_bravo_and_stand(stand_s: int) -> Track:
    return Track(here=ALPHA).dwell(60).drive(east_m=10000).dwell(stand_s)


def replay(track: Track) -> list[dict]:
    return run(None, track.positions, zones(radius_m=150), TURN_OR_WAIT).trips


def test_a_four_minute_drop_that_carries_on_up_the_road_passes():
    trips = replay(to_bravo_and_stand(240).drive(east_m=2000))
    assert closed(trips) == []
    [live] = trips
    assert (live["start_zone"], live["via"][-1]) == (ALPHA_STAGE, BRAVO)


def test_a_six_minute_wait_arrives_and_the_drive_on_departs_from_there():
    trips = replay(to_bravo_and_stand(360).drive(east_m=2000))
    assert legs(closed(trips)) == [(ALPHA_STAGE, BRAVO, CloseReason.ARRIVED.value)]
    assert [t["start_zone"] for t in trips if t["status"] == "live"] == [BRAVO]


def test_a_four_minute_drop_that_turns_for_home_arrives_by_the_turn():
    track = to_bravo_and_stand(240).drive(east_m=-10000).dwell(400)
    assert legs(closed(replay(track))) == [
        (ALPHA_STAGE, BRAVO, CloseReason.ARRIVED.value),
        (BRAVO, ALPHA_STAGE, CloseReason.ARRIVED.value),
    ]


def test_a_u_turn_with_no_stop_arrives_by_the_turn():
    track = Track(here=ALPHA).dwell(60).drive(east_m=10000).drive(north_m=-15, kmh=10)
    track.drive(east_m=-10000).dwell(400)
    assert legs(closed(replay(track))) == [
        (ALPHA_STAGE, BRAVO, CloseReason.ARRIVED.value),
        (BRAVO, ALPHA_STAGE, CloseReason.ARRIVED.value),
    ]
