"""The CBD the user described: a sacco stage whose designated area fills up, a roundabout a kilometre away a matatu
runs to and back when there is no spot, the service places it visits in a day, and the real route out of town.

Every scenario is synthetic, built from `tests.trips.tracks`, and is run through both engines over the same positions:
version 2 for what Rada does today, version 3 for the bar. The version 3 imports are made inside the helpers, so the
version 2 baseline is measurable before version 3 lands and the version 3 assertions fail until it does."""

from dataclasses import dataclass
from typing import Any

from rada.trips.engines import V2, TripEngine
from rada.trips.machine import MachineConfig
from rada.trips.positions import Position
from rada.trips.routes import Checkpoint, Route
from rada.trips.zones import Zone, ZoneSet
from tests.trips.tracks import BASE, Track, offset

STAGE = BASE
ROUNDABOUT = offset(BASE, east_m=1000)
"""The turn point of a holding loop: a kilometre out, so a loop is 2 km and inside `loop_max_m`."""
NGARA = offset(BASE, east_m=5000)
FAR = offset(BASE, east_m=10000)
GARAGE = offset(BASE, north_m=2500)
CAR_WASH = offset(BASE, north_m=-2600)
FUEL = offset(BASE, east_m=-2700)
"""The service places sit beyond `loop_max_m`, so only their kind can make a visit to one a noise run: under version 2
each is a trip back to its origin, which is the baseline this sprint set out to fix."""

LOOP_MAX_M = 1500
LOOP_MERGE_S = 900


def stage_zones(routes: tuple[Route, ...] = ()) -> ZoneSet:
    return ZoneSet(
        7,
        (
            Zone("CBD Stage", STAGE[0], STAGE[1], 120, True),
            Zone("Ngara Stage", NGARA[0], NGARA[1], 100, False),
            Zone("Dagoretti Terminus", FAR[0], FAR[1], 120, True),
        ),
        routes,
    )


def service_zones() -> ZoneSet:
    """The stage set plus the three service places, each with the kind autozones publishes for it."""
    from rada.trips.zones import ZoneKind

    base = stage_zones()
    return ZoneSet(
        base.version,
        (
            *base.zones,
            Zone("Kariobangi Garage", GARAGE[0], GARAGE[1], 150, False, ZoneKind.GARAGE),
            Zone("Shine Car Wash", CAR_WASH[0], CAR_WASH[1], 120, False, ZoneKind.CAR_WASH),
            Zone("Shell Haile Selassie", FUEL[0], FUEL[1], 120, False, ZoneKind.FUEL),
        ),
    )


def route_over_the_loop() -> Route:
    """A route out of the CBD whose first checkpoint sits on the holding loop, which is what makes version 2 call a
    loop a confirmed trip. Route learning under version 3 never places one this near an origin."""
    return Route(
        "r-cbd-dagoretti",
        "CBD Stage",
        "Dagoretti Terminus",
        (Checkpoint(*ROUNDABOUT), Checkpoint(*NGARA)),
        0.9,
    )


def loops(times: int, pause_s: int = 300) -> Track:
    """`times` holding loops from the stage to the roundabout and back, each pause short enough to merge, then
    parked."""
    track = Track().dwell(300)
    for _ in range(times):
        track.drive(east_m=1000).drive(east_m=-1000).dwell(pause_s)
    return track.dwell(600)


GARAGE_AT = (0.0, 2500.0)
CAR_WASH_AT = (0.0, -2600.0)
FUEL_AT = (-2700.0, 0.0)
"""Each service place as the (east, north) metres a track drives to reach it from the stage."""


def service_visit(place: tuple[float, float], stay_s: int, ignition: bool = True) -> Track:
    east_m, north_m = place
    return (
        Track()
        .dwell(300)
        .drive(east_m=east_m, north_m=north_m)
        .dwell(stay_s, ignition=ignition)
        .drive(east_m=-east_m, north_m=-north_m)
        .dwell(600)
    )


def real_run() -> Track:
    return Track().dwell(300).drive(east_m=10000, kmh=50).dwell(600)


def turn_back(out_m: int = 4000) -> Track:
    """A real run that turns back well beyond `loop_max_m`: a return trip, not a loop."""
    return Track().dwell(300).drive(east_m=out_m, kmh=50).drive(east_m=-out_m, kmh=50).dwell(600)


@dataclass(frozen=True, slots=True)
class Outcome:
    """What one engine made of one track: the trips it closed and every noise run it recorded, the one still open at
    the last position included, since merged loops stay open until no further loop can join them."""

    trips: list[dict[str, Any]]
    noise: list[dict[str, Any]]

    @property
    def runs(self) -> list[tuple[str, int]]:
        return [(str(n.get("kind", "loop")), int(n.get("loops", 1))) for n in self.noise]

    @property
    def reasons(self) -> list[str]:
        return [t["reason"] for t in self.trips]


def through(engine: TripEngine, positions: list[Position], zones: ZoneSet) -> Outcome:
    batch = engine.run(None, positions, zones)
    closed, still_out = engine.cut(batch.state)
    trips = [t for t in batch.trips if t["status"] != "live"] + closed
    return Outcome(sorted(trips, key=lambda t: t["started_at"]), batch.excursions + still_out)


def v2(**thresholds: float) -> TripEngine:
    return V2(MachineConfig(**thresholds))


def v3(**thresholds: float) -> TripEngine:
    from rada.trips.engines import V3
    from rada.trips.outings import NoiseConfig

    return V3(NoiseConfig(loop_max_m=LOOP_MAX_M, loop_merge_s=LOOP_MERGE_S, **thresholds))
