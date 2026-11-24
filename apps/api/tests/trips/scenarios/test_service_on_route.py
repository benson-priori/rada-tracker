"""The guards on learn-outings' service-zone rule, asked for by learn-lead on 2026-11-04: a service place must not be
able to swallow a real trip. Fuelling on the way to the far terminus, or before setting off, is part of the day's work;
only a run whose whole point was the service place is noise.

Every route here has its first checkpoint beyond `loop_max_m`, so nothing in this file turns on the loop rule."""

from rada.trips.routes import Checkpoint, Route
from rada.trips.zones import ZoneSet
from tests.trips.scenarios.cbd import (
    FAR,
    FUEL_AT,
    GARAGE_AT,
    LOOP_MAX_M,
    NGARA,
    STAGE,
    Track,
    offset,
    service_zones,
    through,
    v2,
    v3,
)

FIRST = offset(FAR, east_m=-7000)
"""The route's first checkpoint, 3 km out: past `loop_max_m`, so a loop can never reach it."""
MID_FUEL_AT = (3000.0, 0.0)
"""A fuel place on the way out, past the first checkpoint, where a matatu tops up mid-route."""


def out_route() -> Route:
    return Route("r-out", "CBD Stage", "Dagoretti Terminus", (Checkpoint(*FIRST), Checkpoint(*NGARA)), 0.9)


def zones_with_fuel_on_the_route() -> ZoneSet:
    """The service set plus a fuel place sitting on the road out, 3 km from the stage."""
    from rada.trips.zones import Zone, ZoneKind

    base = service_zones()
    here = offset(STAGE, MID_FUEL_AT[0], MID_FUEL_AT[1])
    return ZoneSet(
        base.version,
        (*base.zones, Zone("Total Westlands", here[0], here[1], 120, False, ZoneKind.FUEL)),
        (out_route(),),
    )


def test_fuelling_mid_route_on_the_way_to_the_far_terminus_is_still_one_trip_under_both_engines():
    """(a) A real trip that passes its first checkpoint, stops 5 minutes for fuel, and carries on."""
    track = Track().dwell(300).drive(east_m=3000, kmh=50).dwell(300).drive(east_m=7000, kmh=50).dwell(600)
    zones = zones_with_fuel_on_the_route()

    for engine in (v2(), v3()):
        out = through(engine, track.positions, zones)
        [trip] = out.trips
        assert (trip["start_zone"], trip["end_zone"]) == ("CBD Stage", "Dagoretti Terminus")
        assert trip["reason"] == "arrived"
        assert out.runs == []


def test_crawling_past_a_fuel_place_without_stopping_is_one_trip_and_no_noise():
    """(b) Traffic at walking pace through the fuel place's disc is not a visit."""
    track = Track().dwell(300).drive(east_m=2900, kmh=50)
    for _ in range(12):
        track.drive(east_m=20, kmh=5)
    track.drive(east_m=6900, kmh=50).dwell(600)

    out = through(v3(), track.positions, zones_with_fuel_on_the_route())

    [trip] = out.trips
    assert (trip["start_zone"], trip["end_zone"]) == ("CBD Stage", "Dagoretti Terminus")
    assert out.runs == []


def test_fuelling_before_setting_off_and_then_running_the_route_is_one_trip_not_a_noise_run():
    """(c) The fuel place is 800 m out, inside `loop_max_m`, and the vehicle goes on to the far terminus afterwards."""
    from rada.trips.zones import Zone, ZoneKind

    base = service_zones()
    near = offset(STAGE, 800, 0)
    zones = ZoneSet(
        base.version,
        (*base.zones, Zone("Kenol Kobil Ngara", near[0], near[1], 110, False, ZoneKind.FUEL)),
        (out_route(),),
    )
    track = Track().dwell(300).drive(east_m=800, kmh=40).dwell(360).drive(east_m=9200, kmh=50).dwell(600)

    out = through(v3(), track.positions, zones)

    assert [t["end_zone"] for t in out.trips] == ["Dagoretti Terminus"]
    assert out.runs == []


def test_a_garage_visit_and_a_fuel_stop_on_the_way_in_are_noise_runs_and_no_trip():
    """(d) Two service runs that never reach a terminus: both noise, neither a trip."""
    garage = (
        Track()
        .dwell(300)
        .drive(east_m=GARAGE_AT[0], north_m=GARAGE_AT[1], kmh=40)
        .dwell(2 * 3600, ignition=False)
        .drive(east_m=-GARAGE_AT[0], north_m=-GARAGE_AT[1], kmh=40)
        .dwell(600)
    )
    fuel = (
        Track()
        .dwell(300)
        .drive(east_m=FUEL_AT[0], north_m=FUEL_AT[1], kmh=40)
        .dwell(300)
        .drive(east_m=-FUEL_AT[0], north_m=-FUEL_AT[1], kmh=40)
        .dwell(600)
    )

    for track, kind in ((garage, "garage"), (fuel, "fuel")):
        out = through(v3(), track.positions, service_zones())
        assert out.trips == [], f"a {kind} run is never a trip"
        assert out.runs == [(kind, 1)]


def test_the_routes_first_checkpoint_sits_beyond_the_loop_limit_so_no_guard_here_rests_on_a_loop():
    from rada.core.geo import Disc

    assert Disc.around(*STAGE, LOOP_MAX_M).reach(*FIRST) is None
