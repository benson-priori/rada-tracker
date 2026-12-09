"""Engine version 3: version 2, plus the movements that are not trips.

A matatu that leaves its stage because there is no room, drives to a roundabout and comes back has not run a route.
It may do it four times before a space opens. Version 2 counts each of those as a trip, because 2 km is farther than
`confirm_travel_m` and the roundabout can even sit on a learned route's first checkpoint. Version 3 reads the
departure by where it went, not how far: a run that comes back to the zone it left without ever going farther than
`loop_max_m` from it is a holding loop, a noise run, and the next loop from that zone within `loop_merge_s` of the
return is the same holding loop over again, counted in `loops`.

Service places are the other noise, read narrowly so that a run a learned route vouches for is never lost. A departure
becomes a service visit once it has stood still inside a garage, car wash or fuel zone for `service_dwell_s`: driving
past a pump, or crawling past one in a jam, is nothing. A trip that passed a route's checkpoint has shown it is on a
run, so a stop at a pump is a stop inside it, exactly as version 2 takes it. A trip only distance confirmed has shown
nothing of the kind: from a stage with no learned route, a garage 2 km away and a run to the next town look the same
until the vehicle stands in the garage, so there the place decides.

The run out of a service place is judged as a run from the terminus the vehicle left, because loading at a stage,
fuelling 800 m out and driving on is one trip. It confirms only on the first checkpoint of a route learned from that
terminus - there is no distance fallback out of a service place - and then the visit is taken back into the trip, which
starts where the vehicle left the terminus, so the same minutes are never both a trip and noise. When it does not
confirm, it joins the visit it came from instead of being a second run: one visit, one noise run.

A noise run is never a trip: it is not paid, not judged against a route and never learned from. It is recorded with
its kind, its zone, its times, its distance and its loop count, so the owner's day can show it when the admin or the
owner says so.

Version 2 is untouched and a tenant chooses between them (`engines.V3`), so a tenant can be moved back."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import inf
from typing import Any, ClassVar

from rada.core.geo import Disc, distance_m
from rada.trips.engine import Batch
from rada.trips.events import CloseReason, NoiseKind
from rada.trips.machine import (
    LOOP_MAX_M,
    LOOP_MERGE_S,
    MAX_CLOSES,
    Arrival,
    Change,
    MachineConfig,
    PendingArrival,
    State,
    Stay,
    TripMachine,
    _change,
    _change_state,
    _position,
    _position_state,
    _zone,
    _zone_state,
)
from rada.trips.positions import Position
from rada.trips.routes import Route
from rada.trips.trip import Closed, iso, parse_time
from rada.trips.zones import Zone, ZoneGroup, ZoneKind, ZoneSet

OUTING_VERSION = 3
STATE_SCHEMA = 5
"""Version 3 holds a noise run open across batches, so its state is its own: a tenant switched between engines starts
fresh rather than reading a state the other version writes. 5 is that state holding an arrival that waits on its stay;
one holding none is written as `STATE_SCHEMA_BEFORE_STAY`, as version 2 does with its own."""
STATE_SCHEMA_BEFORE_STAY = 3
SERVICE_DWELL_S = 120.0
"""The seed stay that tells a service visit from passing a service place."""
PARK_STAY_M = 100.0
"""How far the fixes of a parked vehicle may wander from where it stopped: a yard's GPS noise, not a move."""
PARK_MIN_S = 600.0
"""How long the fixes must have stood still for a run that times out to have parked rather than still be moving."""
GROUP_GAP_M = 200.0
"""The seed link between termini a vehicle drives round as one place: Nairobi's Ronald Ngala, Kencom and Odeon circles
lie 104 to 139 m apart edge to edge."""


@dataclass(frozen=True, slots=True)
class NoiseConfig(MachineConfig):
    """Version 2's thresholds and those of its own. `loop_max_m` shadows the zero every `MachineConfig` carries,
    so the staff panel can tune the loop radius for a tenant on version 3."""

    seeded: ClassVar[frozenset[str]] = MachineConfig.seeded | {"service_dwell_s", "stage_hop_m", "group_gap_m"}

    loop_max_m: float = LOOP_MAX_M
    loop_merge_s: float = LOOP_MERGE_S
    service_dwell_s: float = SERVICE_DWELL_S
    park_radius_m: float = 0.0
    """How far from its terminus a run may have gone and still be a yard move when it times out parked; 0 is off."""
    edge_m: float = 0.0
    """How far outside a terminus's circle a vehicle may stand for the stay and turn back and still have arrived there;
    0 is off. It asks a stand-still, so it acts only while `arrive_min_stay_s` is set."""
    stage_hop_m: float = 0.0
    """How far from the stage it left a run may have gone and still be a hop to the next stage, not a trip, when it
    arrives at another stage; 0 is off."""
    group_gap_m: float = GROUP_GAP_M
    """How close termini's circles must lie, edge to edge, for a run that drives round them without standing to have
    turned for home in them as one place (`ZoneSet.groups`); 0 is off. It acts on a terminus passed short of its stay,
    so only while a stay is asked."""


@dataclass(slots=True)
class GroupPass:
    """The zone group the open trip drove into without standing anywhere in it: the arrival it would have made at the
    first member it entered, the last member it left, how it left, and how far the trip had gone by then."""

    members: frozenset[str]
    arrival: Arrival
    last: Zone
    left: Change
    left_m: float

    @classmethod
    def first(cls, group: ZoneGroup, arrival: Arrival, change: Change, here: Position, trip_m: float) -> "GroupPass":
        return cls(group.names, arrival, arrival.zone, change, _trip_m_at(change, here, trip_m))

    def left_member(self, zone: Zone, change: Change, here: Position, trip_m: float) -> None:
        """Left member `zone` at `change`, seen at `here` with the trip then `trip_m` long."""
        self.last, self.left, self.left_m = zone, change, _trip_m_at(change, here, trip_m)

    def to_state(self) -> dict[str, Any]:
        return {
            "members": sorted(self.members),
            "arrival": self.arrival.to_state(),
            "last": _zone_state(self.last),
            "left": _change_state(self.left),
            "left_m": self.left_m,
        }

    @classmethod
    def from_state(cls, s: dict[str, Any]) -> "GroupPass":
        last, members = _zone(s["last"]), frozenset(str(n) for n in s["members"])
        if last is None or len(members) < 2:
            raise ValueError("group_invalid")
        return cls(members, Arrival.from_state(s["arrival"]), last, _change(s["left"]), float(s["left_m"]))


def _trip_m_at(change: Change, here: Position, trip_m: float) -> float:
    """How long the trip was at `change`, seen at `here` with it `trip_m` long: the way from the change to `here` is
    the run's, as a departure counts it from its change."""
    return trip_m - distance_m(change.lat, change.lon, here.lat, here.lon)


@dataclass(slots=True)
class PassedTerminus:
    """The last terminus the open trip drove through without staying: the trip as it would have closed on entering it,
    when the vehicle left it, how far the trip had gone by then, and the farthest the vehicle has been from it since."""

    zone: Zone
    closed: Closed
    left_at: datetime
    trip_m: float
    far_m: float

    @classmethod
    def left(cls, zone: Zone, closed: Closed, change: Change, here: Position, trip_m: float) -> "PassedTerminus":
        """Left at `change`, seen at `here` with the trip then `trip_m` long."""
        at_m = _trip_m_at(change, here, trip_m)
        return cls(zone, closed, change.time, at_m, distance_m(zone.lat, zone.lon, change.lat, change.lon))

    def see(self, p: Position) -> None:
        self.far_m = max(self.far_m, distance_m(self.zone.lat, self.zone.lon, p.lat, p.lon))

    def yard_move(self, parked_at: datetime, trip_m: float, radius_m: float) -> dict[str, Any] | None:
        """The run from here to where the vehicle parked at `parked_at`, the trip then `trip_m` long, as a positioning
        noise run: when it never went beyond `radius_m` from here and parked after leaving. None otherwise."""
        if self.far_m > radius_m or parked_at <= self.left_at:
            return None
        return {
            "zone": self.zone.name,
            "exited_at": iso(self.left_at),
            "returned_at": iso(parked_at),
            "distance_m": round(trip_m - self.trip_m),
            "kind": NoiseKind.POSITIONING.value,
            "loops": 1,
        }

    def to_state(self) -> dict[str, Any]:
        return {
            "zone": _zone_state(self.zone),
            "closed": {"trip": self.closed.trip, "event": self.closed.event},
            "left_at": iso(self.left_at),
            "trip_m": self.trip_m,
            "far_m": self.far_m,
        }

    @classmethod
    def from_state(cls, s: dict[str, Any]) -> "PassedTerminus":
        zone, closed = _zone(s["zone"]), s["closed"]
        if zone is None:
            raise ValueError("passed_invalid")
        return cls(
            zone,
            Closed(dict(closed["trip"]), dict(closed["event"])),
            parse_time(s["left_at"]),
            float(s["trip_m"]),
            float(s["far_m"]),
        )


@dataclass(slots=True)
class EdgeStand:
    """The open trip just outside terminus `zone`'s circle, within `edge_m` of it, since `since`: its fixes there in
    `stay`, the latest `last`. Once it has stood there for the stay, `closed` is the trip as it would close arriving at
    `since`, and `at` is where it stood."""

    zone: Zone
    since: datetime
    stay: Stay
    last: Position
    closed: Closed | None = None
    at: tuple[float, float] | None = None

    def turned_back(self, origin: tuple[float, float], p: Position) -> bool:
        """Out of the band at `p`, nearer the trip's origin than where it stood: back the way it came."""
        assert self.at is not None
        return distance_m(*origin, p.lat, p.lon) < distance_m(*origin, *self.at)

    def to_state(self) -> dict[str, Any]:
        closed = self.closed
        return {
            "zone": _zone_state(self.zone),
            "since": iso(self.since),
            "stay": self.stay.to_state(),
            "last": _position_state(self.last),
            "closed": None if closed is None else {"trip": closed.trip, "event": closed.event},
            "at": None if self.at is None else list(self.at),
        }

    @classmethod
    def from_state(cls, s: dict[str, Any]) -> "EdgeStand":
        zone, last, closed, at = _zone(s["zone"]), _position(s["last"]), s["closed"], s["at"]
        if zone is None or last is None or (closed is None) != (at is None):
            raise ValueError("edge_invalid")
        return cls(
            zone,
            parse_time(s["since"]),
            Stay.from_state(s["stay"]),
            last,
            None if closed is None else Closed(dict(closed["trip"]), dict(closed["event"])),
            None if at is None else (float(at[0]), float(at[1])),
        )


class OutingMachine(TripMachine):
    """Version 2's machine, deciding noise where version 2 decided a trip. Everything it does not override - the fix
    filter, the debounce, the checkpoints, the arrival verdict - is version 2's, unchanged."""

    schema = STATE_SCHEMA_BEFORE_STAY
    stay_schema = STATE_SCHEMA
    waits_in = frozenset({State.EN_ROUTE, State.CANDIDATE})

    def __init__(self, config: NoiseConfig, cursor: tuple[datetime, int] | None = None) -> None:
        super().__init__(config, cursor)
        self.noise = config
        self.held: dict[str, Any] | None = None
        """The noise run still open. A holding loop is held because another loop may join it; a service visit is held
        because the run out of the service place may belong to it. It is reported once neither can happen, so a
        vehicle that loops three times and parks reports one run with `loops` 3, and a car wash reports one run."""
        self.held_until: datetime | None = None
        """When a held holding loop can no longer be merged. A held service visit has no deadline: the run out of the
        place settles it."""
        self.merging = False
        self.service_out: str | None = None
        """The kind of service place the open departure left, when it left one."""
        self.from_zone: Zone | None = None
        """The terminus the vehicle left before its service visit, which the run out of the place is judged from."""
        self.left: Change | None = None
        """How it left that terminus, which the trip starts from if the run out of the place confirms."""
        self.waiting: tuple[str, datetime] | None = None
        """The service zone the candidate has been standing in, and since when."""
        self.park: tuple[datetime, float, float] | None = None
        """Since when, and where, the fixes have stayed within `PARK_STAY_M`, kept only while `park_radius_m` is on.
        Positions decide it, never speed, so one fix with a speed blip does not move when the vehicle parked."""
        self.passed: PassedTerminus | None = None
        """The terminus the open trip last drove through without staying, kept only while `park_radius_m` is on: a run
        that parks near it ends the trip there, and the drive on to the park is a yard move."""
        self.edge: EdgeStand | None = None
        """The open trip standing just outside a terminus's circle, kept only while `edge_m` is on."""
        self.skirted: PassedTerminus | None = None
        """The terminus whose edge band the open trip last drove out of without arriving, kept only while
        `park_radius_m` and `edge_m` are on: the time-out reads it as it reads `passed`, so a run that turned short of
        the circle and parked near it ends the trip at the edge. Nothing else reads it."""
        self.through_at: datetime | None = None
        """When the candidate's first checkpoint window last started again: as it left a terminus it drove through, or
        when it last crawled on from its origin (`_crawl_on`). Its window runs from there: time spent loading in a
        stage on the way, or touting out of the one it left, is not time on the road."""
        self.crawl: tuple[datetime, float] | None = None
        """The last time the candidate, still within `loop_max_m` of its origin, got `arrive_stay_m` farther from it
        than the time before, and how far from it it was then; kept only while a stay is asked."""
        self.bands: tuple[ZoneSet, list[tuple[Zone, Disc]]] | None = None
        """Each terminus of the zone set last seen with the band `edge_m` round its circle."""
        self.group: GroupPass | None = None
        """The zone group the open trip is driving round without standing, while `group_gap_m` is on."""
        self.groups: tuple[ZoneSet, dict[str, ZoneGroup]] | None = None
        """The group of each grouped terminus of the zone set last seen."""

    def observe(self, p: Position, zones: ZoneSet) -> None:
        before = self.fixes.last
        super().observe(p, zones)
        if self.fixes.last is not before:
            self._watch_service(p, zones)
            for passed in (self.passed, self.skirted):
                if passed is not None:
                    passed.see(p)
            self._watch_edge(p, zones)
        if self.held_until is not None and p.time > self.held_until and not self.merging:
            self._flush()

    def cut(self) -> None:
        super().cut()
        self._flush()

    def to_state(self) -> dict[str, Any]:
        return (
            super().to_state()
            | {
                "held": None if self.held is None else dict(self.held),
                "held_until": None if self.held_until is None else iso(self.held_until),
                "merging": self.merging,
                "service_out": self.service_out,
                "from_zone": _zone_state(self.from_zone),
                "left": None if self.left is None else _change_state(self.left),
                "waiting": None if self.waiting is None else [self.waiting[0], iso(self.waiting[1])],
            }
            | self._optional_state()
        )

    def _optional_state(self) -> dict[str, Any]:
        """Each part written only while its rule is on, so a state with them off is the one written before they
        existed."""
        state: dict[str, Any] = {}
        if self.noise.park_radius_m > 0:
            state["park"] = None if self.park is None else [iso(self.park[0]), self.park[1], self.park[2]]
            state["passed"] = None if self.passed is None else self.passed.to_state()
        if self.noise.edge_m > 0:
            state["edge"] = None if self.edge is None else self.edge.to_state()
        if self.skirted is not None:
            state["skirted"] = self.skirted.to_state()
        if self.through_at is not None and self.state is State.CANDIDATE:
            state["through_at"] = iso(self.through_at)
        if self.crawl is not None and self.state is State.CANDIDATE:
            state["crawl"] = [iso(self.crawl[0]), self.crawl[1]]
        if self.group is not None:
            state["group"] = self.group.to_state()
        return state

    def _restore(self, s: dict[str, Any]) -> None:
        super()._restore(s)
        held, until = s["held"], s["held_until"]
        if held is None and until is not None:
            raise ValueError("held_invalid")
        self.held = None if held is None else dict(held)
        self.held_until = None if until is None else parse_time(until)
        self.merging = bool(s["merging"])
        self.service_out = s["service_out"]
        self.from_zone = _zone(s["from_zone"])
        self.left = None if s["left"] is None else _change(s["left"])
        waiting = s["waiting"]
        self.waiting = None if waiting is None else (str(waiting[0]), parse_time(waiting[1]))
        if (self.from_zone is None) != (self.left is None) or (self.service_out and self.from_zone is None):
            raise ValueError("service_invalid")
        park = s.get("park")
        self.park = None if park is None else (parse_time(park[0]), float(park[1]), float(park[2]))
        passed = s.get("passed")
        self.passed = None if passed is None else PassedTerminus.from_state(passed)
        if self.passed is not None and self.state is not State.EN_ROUTE:
            raise ValueError("passed_invalid")
        skirted = s.get("skirted")
        self.skirted = None if skirted is None else PassedTerminus.from_state(skirted)
        if self.skirted is not None and self.state is not State.EN_ROUTE:
            raise ValueError("skirted_invalid")
        edge = s.get("edge")
        self.edge = None if edge is None else EdgeStand.from_state(edge)
        if self.edge is not None and self.state is not State.EN_ROUTE:
            raise ValueError("edge_invalid")
        through = s.get("through_at")
        self.through_at = None if through is None else parse_time(through)
        if self.through_at is not None and self.state is not State.CANDIDATE:
            raise ValueError("through_invalid")
        crawl = s.get("crawl")
        self.crawl = None if crawl is None else (parse_time(crawl[0]), float(crawl[1]))
        if self.crawl is not None and self.state is not State.CANDIDATE:
            raise ValueError("crawl_invalid")
        group = s.get("group")
        self.group = None if group is None else GroupPass.from_state(group)
        if self.group is not None and self.state is not State.EN_ROUTE:
            raise ValueError("group_invalid")

    def _track_stop(self, p: Position, moving: bool) -> None:
        super()._track_stop(p, moving)
        if self.noise.park_radius_m <= 0:
            return
        if self.park is None or distance_m(self.park[1], self.park[2], p.lat, p.lon) > PARK_STAY_M:
            self.park = (p.time, p.lat, p.lon)

    def _settled(self, here: Zone | None, zones: ZoneSet) -> Zone | None:
        """A service place is not a zone a trip starts or ends at, so the tracker ignores one until the visit has been
        established - and then follows it, so that driving out of it is a departure like any other."""
        if here is not None and here.service:
            return here if self.state is State.AT_TERMINUS and self.zone == here else None
        return super()._settled(here, zones)

    def _watch_service(self, p: Position, zones: ZoneSet) -> None:
        """A departure standing still inside a service place, for long enough that it is not passing it, is a visit."""
        if not self._unproven(zones):
            self.waiting = None
            return
        here = zones.locate(p.lat, p.lon)
        if here is None or not here.service or self._moving(p):
            self.waiting = None
            return
        if self.waiting is None or self.waiting[0] != here.name:
            self.waiting = (here.name, p.time)
        if (p.time - self.waiting[1]).total_seconds() >= self.noise.service_dwell_s:
            self._visit(here, p.time)

    def _watch_edge(self, p: Position, zones: ZoneSet) -> None:
        """A trip that stands just outside a terminus's circle for the stay, then leaves back the way it came without
        entering, arrived there when it reached the edge: the vehicle used the edge as the terminus. Entering the
        circle after is a queue, and the circle's own arrival takes it; carrying on away is passing traffic. The band of
        the trip's own origin counts once the trip has gone beyond a holding loop: a stand there is a return, and the
        vehicle leaving it any way but into the circle departs again."""
        c = self.config
        if (
            self.noise.edge_m <= 0
            or c.arrive_min_stay_s <= 0
            or self.state is not State.EN_ROUTE
            or self.pending is not None
        ):
            return
        edge, trip = self.edge, self._trip
        if edge is not None and edge.closed is not None:
            if distance_m(edge.zone.lat, edge.zone.lon, p.lat, p.lon) <= edge.zone.radius_m + self.noise.edge_m:
                edge.last = p
            elif edge.zone.name == trip.start_zone or edge.turned_back((trip.origin_lat, trip.origin_lon), p):
                self._arrive_at_edge(edge, p, zones)
            else:
                self._skirt(edge, p, zones)
                self.edge = None
            return
        zone = self._edge_of(p, zones)
        if zone is None or (zone.name == trip.start_zone and not self._gone_out()):
            self._skirt(edge, p, zones)
            self.edge = None
        elif edge is None or edge.zone != zone:
            self._skirt(edge, p, zones)
            self.edge = EdgeStand(zone, p.time, Stay([(p.time, p.lat, p.lon)]), p)
        else:
            edge.last = p
            if edge.stay.shown(p, c.arrive_stay_m, c.stay_at(zone)):
                arrival = self._arrival(Change(zone, edge.since, p.can_odometer_m, p.lat, p.lon), zone, zones)
                if arrival.closed is not None:
                    edge.closed, edge.at = arrival.closed, (p.lat, p.lon)

    def _edge_of(self, p: Position, zones: ZoneSet) -> Zone | None:
        """The terminus whose circle `p` is just outside, within `edge_m` of it; the nearest edge when several."""
        if self.bands is None or self.bands[0] is not zones:
            band = self.noise.edge_m
            termini = (z for z in zones.zones if zones.is_terminus(z.name) and not z.service)
            self.bands = (zones, [(z, Disc.around(z.lat, z.lon, z.radius_m + band)) for z in termini])
        best: tuple[float, Zone] | None = None
        for zone, disc in self.bands[1]:
            d = disc.reach(p.lat, p.lon)
            if d is not None and d > zone.radius_m and (best is None or d - zone.radius_m < best[0]):
                best = (d - zone.radius_m, zone)
        return None if best is None else best[1]

    def _skirt(self, edge: EdgeStand | None, p: Position, zones: ZoneSet) -> None:
        """The open trip drove out of `edge`'s band at `p` without arriving: it passed that terminus at its edge, as
        it would have passed it driving through the circle, so a run that parks near it after ends the trip there. The
        band on the way out of a circle the trip already drove through is that same pass, which keeps its entry."""
        passed = self.passed
        if edge is None or self.noise.park_radius_m <= 0:
            return
        if passed is not None and passed.zone.name == edge.zone.name and edge.since >= passed.left_at:
            return
        last, closed = edge.last, edge.closed
        if closed is None:
            reached = Change(edge.zone, edge.since, last.can_odometer_m, last.lat, last.lon)
            closed = self._arrival(reached, edge.zone, zones).closed
        if closed is not None:
            left = Change(None, last.time, last.can_odometer_m, last.lat, last.lon)
            self.skirted = PassedTerminus.left(edge.zone, closed, left, p, self._trip.distance_m)

    def _arrive_at_edge(self, edge: EdgeStand, p: Position, zones: ZoneSet) -> None:
        """The trip ends arriving at the edge, and the vehicle departs from that terminus where it last stood in the
        band, so the run on from there is judged as any departure is."""
        last = edge.last
        self._record_close(edge.closed)
        self._arrive_at(edge.zone)
        self._leave(Change(None, last.time, last.can_odometer_m, last.lat, last.lon), p, zones)

    def _unproven(self, zones: ZoneSet) -> bool:
        """A departure no learned route vouches for. Where a route is learned from the origin only its checkpoint
        confirms, so a trip on the road from there has passed one; a trip from anywhere else has only gone far."""
        if self.state is State.EN_ROUTE:
            return not zones.routes_from(self._trip.start_zone)
        return self.state is State.CANDIDATE

    def _visit(self, place: Zone, at: datetime) -> None:
        """The departure ends as a noise run of the place's kind, and the vehicle is at the place. The terminus it
        left is kept, because the run out of here is judged from there."""
        origin, left, self.waiting = self.zone, self.exit, None
        self._excursion(at, place.kind)
        self._arrive_at(place)
        self.tracker.settle(place)
        self.from_zone, self.left = origin, left

    def _excursion_kind(self, zone: Zone | None) -> str:
        if zone is not None and zone.service:
            return zone.kind
        return self.service_out or NoiseKind.LOOP.value

    def _confirm_travel_m(self) -> float:
        """Distance alone never confirms a run out of a service place: only a checkpoint of a route from the terminus
        the vehicle left says it is on a run, so a positioning run stays noise however far it goes."""
        return inf if self.service_out else super()._confirm_travel_m()

    def _leave(self, change: Change, p: Position, zones: ZoneSet, covered_m: float | None = None) -> None:
        zone = self.zone
        out_of_service = zone is not None and zone.service
        self.merging = (
            self.held is not None
            and zone is not None
            and not out_of_service
            and self.held["kind"] == NoiseKind.LOOP.value
            and self.held["zone"] == zone.name
            and self.held_until is not None
            and change.time <= self.held_until
        )
        if out_of_service and self.from_zone is not None:
            self.service_out, self.zone = zone.kind if zone else None, self.from_zone
        elif not self.merging:
            self._flush()
        self.through_at, self.crawl = None, None
        super()._leave(change, p, zones, covered_m)

    def _candidate(self, p: Position, change: Change | None, zones: ZoneSet) -> None:
        if self.pending is not None and not self._drove_through(p, change, zones):
            return
        self._crawl_on(p)
        if change is not None and change.zone is not None and self._may_stop_at(change.zone):
            arrival = self._stop_at(change, change.zone, zones)
            self.pending = PendingArrival(arrival, Stay([(p.time, p.lat, p.lon)]), change)
            return
        if not (change and change.zone) and self._past_yard() and self._window_over(p.time):
            self.state = State.EN_ROUTE
            return
        super()._candidate(p, change, zones)
        if self.state is State.EN_ROUTE and self.service_out:
            self._take_back_visit()

    def _window_opened(self) -> datetime:
        return self.through_at or super()._window_opened()

    def _crawl_on(self, p: Position) -> None:
        """A matatu that leaves its stage touting creeps along the road for passengers, often for longer than the
        first checkpoint window, before it drives off: it is loading, not yet on the road. Each time the departure,
        still within `loop_max_m` of its origin, gets `arrive_stay_m` farther from it than the time before, it crawled
        on; a window that runs out after that starts again from the last time it did, so the window counts from where
        the crawl, or the loop radius, ended. A vehicle standing still gets no farther, and GPS jitter round it stays
        within `arrive_stay_m`, so a departure parked by the stage still ends as nothing; beyond the loop radius the
        window runs whatever the pace. Only a window that would end the departure changes, so a stop up the road is
        judged as before. It acts only while a stay is asked, as the stops up the road do."""
        c, trip, exit_ = self.config, self._trip, self.exit
        if c.arrive_min_stay_s <= 0 or exit_ is None:
            return
        if trip.far.m <= self.noise.loop_max_m:
            since_m = trip.from_origin(exit_.lat, exit_.lon) if self.crawl is None else self.crawl[1]
            if trip.far.m - since_m >= c.arrive_stay_m:
                self.crawl = (trip.far.time, trip.far.m)
        if self.crawl is not None and self.crawl[0] > self._window_opened() and self._window_over(p.time):
            self.through_at = self.crawl[0]

    def _may_stop_at(self, zone: Zone) -> bool:
        """A departure not yet a trip that enters another terminus asks that terminus's stay before it is there, as a
        trip does. Stages on a busy road stand a few hundred metres apart, so a matatu that leaves one passes the next
        before it has gone far enough to be a trip; without the stay it would be at each in turn, and its trip would
        start at whichever it last slowed in."""
        return not self.service_out and zone.name != self._trip.start_zone and self.config.stay_at(zone) > 0

    def _stop_at(self, change: Change, zone: Zone, zones: ZoneSet) -> Arrival:
        """What staying in `zone`, another terminus, makes of a departure not yet a trip. One that travelled as far as
        a departure must to be a trip arrived there, and the routes from its origin judge how, as they judge any
        arrival: a learned first checkpoint it missed makes the trip short, never noise, so where a nightly re-learn
        moves that checkpoint the runs past it stay trips. A hop or a loop is still noise (`_arrival`). A shorter run
        was positioning, and the trip starts when the vehicle leaves."""
        if self._trip.distance_m >= self._confirm_travel_m():
            return self._arrival(change, zone, zones)
        return Arrival(zone, excursion=self._excursion_record(change.time, NoiseKind.POSITIONING.value))

    def _past_yard(self) -> bool:
        """The departure has gone farther from its origin than a yard move goes (`park_radius_m`), so it is a run
        whether or not it passed a learned first checkpoint, and a first checkpoint window that runs out does not end
        it: it goes on as a trip, and the routes judge it when it arrives. A run out of a service place still needs a
        checkpoint (`_confirm_travel_m`). It acts only while `park_radius_m` is on."""
        radius = self.noise.park_radius_m
        return radius > 0 and not self.service_out and self._trip.far.m > radius

    def _drove_through(self, p: Position, change: Change | None, zones: ZoneSet) -> bool:
        """The departure is in another terminus, waiting on its stay. Staying makes the run there a positioning run
        and the vehicle there. Leaving within the first checkpoint window passes the terminus, and the departure goes
        on from its origin with `change`, which is what this returns True for, and its window starts again there.
        Leaving after the window would end the departure as nothing, so the vehicle is taken to have moved there and
        leaves from there instead."""
        pending, c = self.pending, self.config
        assert pending is not None
        if change is None:
            if pending.stayed(p, c):
                self._confirm()
            return False
        if self._window_over(change.time):
            self._confirm()
            self._move_on(p, change, zones)
            return False
        self.pending, self.through_at = None, change.time
        self._trip.note_via(pending.arrival.zone.name)
        return True

    def _take_back_visit(self) -> None:
        """A run out of a service place that passed a checkpoint was the run all along: the stop was part of it, so
        the trip starts where the vehicle left the terminus and the visit is no longer noise."""
        held, left = self.held, self.left
        self.service_out, self.from_zone, self.left = None, None, None
        if held is not None and left is not None:
            self._trip.began_at(left.time, held["distance_m"])
            self.exit, self.held = left, None

    def _arrival(self, change: Change, zone: Zone, zones: ZoneSet) -> Arrival:
        """A return to the origin that never left its loop radius is a holding loop, however far round it drove and
        whatever checkpoint it passed. A hop from one stage up to the next is a positioning run: the vehicle moved to
        load there, and its trip starts when it leaves. A route of the origin's town judges what the origin's own
        routes would call off route. Anything else is version 2's close."""
        trip = self._trip
        if zone.name == trip.start_zone and not self._gone_out():
            return Arrival(zone, excursion=self._excursion_record(change.time, NoiseKind.LOOP.value))
        if self._hop(zone, zones):
            return Arrival(zone, excursion=self._excursion_record(change.time, NoiseKind.POSITIONING.value))
        if ending := self._judged_in_group(zone, zones):
            closed = self._closing(CloseReason.ARRIVED, change.time, zone, change.odometer_m, judged_by=ending)
            return Arrival(zone, closed=closed)
        return super()._arrival(change, zone, zones)

    def _judged_in_group(self, zone: Zone, zones: ZoneSet) -> tuple[Route, ...]:
        """The routes that judge an arrival at `zone` which the origin's own routes would call off route. A vehicle
        that stood short of a stay in one of a town's stages and left from the next, or came into a town at another
        stage than its route ends at, still ran a route learned between the two places: one from a stage of the
        origin's group to a stage of the zone's judges it. Empty when the origin's routes judge it themselves, cannot
        judge it, or the zone is in the origin's own group, so a run back into its own town is never rescued."""
        origin = self._trip.start_zone
        own = zones.routes_from(origin)
        if not own or origin is None or not zones.routes_judge(zone.name):
            return ()
        if any(r.destination == zone.name for r in own) or zone.name in self._names_of(origin, zones):
            return ()
        ends = self._names_of(zone.name, zones)
        return tuple(r for r in self._group_routes(zones) if r.destination in ends)

    def _names_of(self, name: str, zones: ZoneSet) -> frozenset[str]:
        group = self._group_of(name, zones)
        return frozenset((name,)) if group is None else group.names

    def _group_routes(self, zones: ZoneSet) -> tuple[Route, ...]:
        """The routes from the open trip's origin and from every other stage of its group, or none of the group's
        when the origin has none of its own: a trip its own routes cannot judge stays unjudged."""
        origin = self._trip.start_zone
        own = zones.routes_from(origin)
        if origin is None or not own:
            return own
        names = self._names_of(origin, zones)
        return tuple(r for r in zones.routes if r.origin in names)

    def _pass_checkpoints(self, p: Position, zones: ZoneSet) -> None:
        """The checkpoints of every route that may judge the trip; only the origin's own routes confirm a candidate."""
        routes = self._group_routes(zones)
        self.progress.see(routes, p.lat, p.lon, p.time, self.config.checkpoint_radius_m, self._line_to(p))

    def _hop(self, zone: Zone, zones: ZoneSet) -> bool:
        """The open trip, reaching `zone`, went from one stage to another without ever getting `stage_hop_m` from the
        one it left. Its farthest point decides, not how far apart the stages are, so a run that went to town and came
        back to the next stage up the road is still a trip."""
        trip, hop_m = self._trip, self.noise.stage_hop_m
        return (
            hop_m > 0
            and zone.name != trip.start_zone
            and zone.kind == ZoneKind.STAGE
            and zones.kind_of(trip.start_zone) == ZoneKind.STAGE
            and trip.far.m < hop_m
        )

    def _pass(self, change: Change) -> None:
        pending = self.pending
        assert pending is not None
        super()._pass(change)
        here, closed = self.fixes.last, pending.arrival.closed
        if self.noise.park_radius_m > 0 and here is not None:
            zone, trip_m = pending.arrival.zone, self._trip.distance_m
            self.passed = None if closed is None else PassedTerminus.left(zone, closed, change, here, trip_m)

    def _turn_seen(self, pending: PendingArrival, p: Position, zones: ZoneSet) -> bool | None:
        """Among a group's stages the vehicle has not yet turned for home from the one it stood in: it may be on its
        way to the next, and entering one passes this stage for the group pass to judge."""
        group = self._group_of(pending.arrival.zone.name, zones)
        if group is not None and group.holds(p.lat, p.lon):
            return False
        return super()._turn_seen(pending, p, zones)

    def _turned_at(self, pending: PendingArrival) -> Arrival:
        """A vehicle that drove through the stage and came back to stand in it reached it on its first entry: the
        group pass's, when the stage was the first member it entered, or the pass's, when it was the terminus last
        driven through."""
        name, held, passed = pending.arrival.zone.name, self.group, self.passed
        if held is not None and held.arrival.zone.name == name:
            return held.arrival
        if passed is not None and passed.zone.name == name:
            return Arrival(passed.zone, passed.closed)
        return pending.arrival

    def _reach(self, p: Position, change: Change, zone: Zone, zones: ZoneSet) -> None:
        self.edge = None
        super()._reach(p, change, zone, zones)

    def _en_route(
        self, p: Position, here: Zone | None, terminus: Zone | None, change: Change | None, zones: ZoneSet
    ) -> None:
        """A trip that drives round a zone group without standing in any member, and turns for home there, arrived at
        the first member it entered, and the vehicle departs from the last member it left. It turned when it leaves a
        member it turned in after entering another, or when it leaves the group's ground nearer home than its farthest
        point and that point lies inside the ground. A run that leaves on the far side made its farthest point outside
        the ground, so it drove through. A trip never drives through its own origin: back in it from beyond the loop
        radius, it returned there whether or not it stays, as it does where no stay is asked."""
        pending = self.pending
        watched = pending is not None and pending.left is not None
        if pending is not None and not watched and change is not None and self._came_home(pending):
            self._confirm()
            self._move_on(p, change, zones)
            return
        if pending is not None and not watched and change is not None and self._left_member(pending, change, p, zones):
            return
        super()._en_route(p, here, terminus, change, zones)
        if self.group is not None and self.state is State.EN_ROUTE and self.pending is None:
            self._watch_group(p, zones)

    def _came_home(self, pending: PendingArrival) -> bool:
        return pending.arrival.zone.name == self._trip.start_zone and self._gone_out()

    def _gone_out(self) -> bool:
        """The open trip got farther from its origin than a holding loop goes, so coming back there ends it."""
        return self._trip.far.m > self.noise.loop_max_m

    def _left_member(self, pending: PendingArrival, change: Change, p: Position, zones: ZoneSet) -> bool:
        """The trip leaves `pending`'s terminus at `change`. When that terminus is in a group the trip did not start in,
        the group pass notes it; True when the trip turned for home in it after entering another member first, which
        ends the trip at that one. Turning in the first member it entered is that member's own turn."""
        zone, trip = pending.arrival.zone, self._trip
        group = self._group_of(zone.name, zones)
        if group is None or trip.start_zone in group.names:
            return False
        held = self.group
        if held is None or held.members != group.names:
            self.group = GroupPass.first(group, pending.arrival, change, p, trip.distance_m)
            return False
        held.left_member(zone, change, p, trip.distance_m)
        if not pending.turned_for_home(trip, change, p, self.config.arrive_stay_m):
            return False
        self._turn_in_group(held, p, zones)
        return True

    def _watch_group(self, p: Position, zones: ZoneSet) -> None:
        held, trip = self.group, self._trip
        assert held is not None
        group = self._group_of(held.last.name, zones)
        if group is None or group.names != held.members:
            self.group = None
        elif group.holds(p.lat, p.lon):
            return
        elif not group.holds(trip.far.lat, trip.far.lon):
            self.group = None
        elif trip.turned_back(p.lat, p.lon, self.config.arrive_stay_m):
            self._turn_in_group(held, p, zones)

    def _turn_in_group(self, held: GroupPass, p: Position, zones: ZoneSet) -> None:
        """The trip ends as it would have on entering the group's first member, and the vehicle leaves the last member
        it left, with the road it has driven since."""
        covered = self._trip.distance_m - held.left_m
        self._settle(held.arrival)
        self._arrive_at(held.last)
        if held.left.zone is None:
            self._leave(held.left, p, zones, covered)
        else:
            self._arrive_at(held.left.zone)

    def _group_of(self, name: str, zones: ZoneSet) -> ZoneGroup | None:
        if self.groups is None or self.groups[0] is not zones:
            found = zones.groups(self.noise.group_gap_m)
            self.groups = (zones, {z.name: g for g in found for z in g.zones})
        return self.groups[1].get(name)

    def _time_out(self, p: Position) -> None:
        """A run that outlives the fallback while the vehicle stands parked ended when it stopped, not when the
        fallback noticed: parked is fixes within `PARK_STAY_M` of one place for `PARK_MIN_S` or more. One that never
        went beyond `park_radius_m` from its terminus was a yard move, noise. One that drove through a terminus, or
        the band at its edge, without staying and parked within the radius of it was a trip to that terminus and a
        yard move on from it: the trip ends on entering the terminus or its band, as it would have had the vehicle
        stayed. Of the two, the one it left last counts. Any other is a trip that ended at the park. One still standing
        at a terminus's edge arrived there. A vehicle still moving times out as on version 2."""
        trip, edge, radius = self._trip, self.edge, self.noise.park_radius_m
        since = self._parked_since(p.time)
        passes = [x for x in (self.passed, self.skirted) if x is not None]
        passed = max(passes, key=lambda x: x.left_at, default=None)
        move = None if passed is None or since is None else passed.yard_move(since, trip.distance_m, radius)
        if since is not None and self._in_yard():
            self._excursion(since, NoiseKind.POSITIONING.value)
        elif edge is not None and edge.closed is not None:
            self._record_close(edge.closed)
        elif passed is not None and move is not None:
            self._record_close(passed.closed)
            self._record_excursion(move)
        elif since is not None:
            self._close(CloseReason.TIMEOUT, since, None, p.can_odometer_m, (p.lat, p.lon))
        else:
            super()._time_out(p)
            return
        self.state = State.UNKNOWN

    def _lose_track(self, last: Position) -> None:
        """A run the tracker falls silent on, or that a cut ends, while it stands parked on a yard move was noise, as
        `_time_out` judges it at the last fix: the excursion ends when it parked. Any other closes as on version 2."""
        en_route = self.pending is None and self.state is State.EN_ROUTE
        since = self._parked_since(last.time) if en_route else None
        if since is not None and self._in_yard():
            self._excursion(since, NoiseKind.POSITIONING.value)
            self.state = State.UNKNOWN
        super()._lose_track(last)

    def _parked_since(self, at: datetime) -> datetime | None:
        """When the open run's vehicle parked, if it has stood parked since then up to `at`: fixes within
        `PARK_STAY_M` of one place for `PARK_MIN_S` or more. It acts only while `park_radius_m` is on."""
        since = None if self.park is None else self.park[0]
        if self.noise.park_radius_m <= 0 or since is None or since <= self._trip.started_at:
            return None
        return since if (at - since).total_seconds() >= PARK_MIN_S else None

    def _in_yard(self) -> bool:
        """The open run left a terminus and never went beyond `park_radius_m` from it."""
        trip = self._trip
        return bool(trip.start_zone) and trip.far.m <= self.noise.park_radius_m

    def _record_excursion(self, record: dict[str, Any]) -> None:
        held, kind = self.held, record["kind"]
        if self.service_out and held is not None and held["kind"] == self.service_out:
            self._extend(held, record)
            self._flush()
            return
        if self.merging and held is not None and kind == NoiseKind.LOOP.value and held["zone"] == record["zone"]:
            held["loops"] += 1
            self._extend(held, record)
        else:
            self._flush()
            if kind == NoiseKind.POSITIONING.value or (kind == NoiseKind.LOOP.value and record["returned_at"] is None):
                self.excursions.append(record)
                self.merging = False
                return
            self.held = record
        self._hold()

    def _extend(self, held: dict[str, Any], record: dict[str, Any]) -> None:
        """A run that joins the held one carries its distance, and its return when it came back at all."""
        held["distance_m"] += record["distance_m"]
        held["returned_at"] = record["returned_at"] or held["returned_at"]

    def _hold(self) -> None:
        held = self.held
        assert held is not None
        mergeable = held["kind"] == NoiseKind.LOOP.value and held["returned_at"] is not None
        self.held_until = (
            parse_time(held["returned_at"]) + timedelta(seconds=self.noise.loop_merge_s) if mergeable else None
        )
        self.merging = False

    def _record_close(self, closed: Closed | None) -> None:
        """A departure that turned out to be a trip ends the noise run it might have joined."""
        self._flush()
        super()._record_close(closed)

    def _drop_trip(self) -> None:
        super()._drop_trip()
        self.service_out, self.from_zone, self.left, self.passed, self.edge = None, None, None, None, None
        self.skirted = None
        self.group = None

    def _flush(self) -> None:
        held, self.held, self.held_until, self.merging = self.held, None, None, False
        if held is not None:
            self.excursions.append(held)


def run(
    state: dict[str, Any] | None,
    positions: Iterable[Position],
    zones: ZoneSet,
    config: NoiseConfig | None = None,
    cursor: tuple[datetime, int] | None = None,
) -> Batch:
    """One batch over `positions`, oldest first, as version 2's `run` is, ending early on `MAX_CLOSES`."""
    machine = OutingMachine.from_state(state, config or NoiseConfig(), cursor)
    full_at: datetime | None = None
    for p in positions:
        if full_at is not None and p.time > full_at:
            break
        machine.observe(p, zones)
        if full_at is None and machine.closes >= MAX_CLOSES:
            full_at = p.time
    trips, events, excursions = machine.take()
    cursor_time, cursor_seq = machine.cursor if machine.cursor else (None, None)
    return Batch(machine.to_state(), cursor_time, cursor_seq, trips, events, OUTING_VERSION, machine.reset, excursions)


def cut(
    state: dict[str, Any] | None, config: NoiseConfig | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """What is still open in `state`, ended at its last ping: the open trip, the candidate that never came back, and
    the noise run still waiting to see whether anything joins it."""
    machine = OutingMachine.from_state(state, config or NoiseConfig())
    machine.cut()
    trips, _, excursions = machine.take()
    return trips, excursions
