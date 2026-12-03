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

from rada.core.geo import distance_m
from rada.trips.engine import Batch
from rada.trips.events import CloseReason, NoiseKind
from rada.trips.machine import (
    LOOP_MAX_M,
    LOOP_MERGE_S,
    MAX_CLOSES,
    Arrival,
    Change,
    MachineConfig,
    State,
    TripMachine,
    _change,
    _change_state,
    _zone,
    _zone_state,
)
from rada.trips.positions import Position
from rada.trips.trip import Closed, iso, parse_time
from rada.trips.zones import Zone, ZoneSet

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


@dataclass(frozen=True, slots=True)
class NoiseConfig(MachineConfig):
    """Version 2's thresholds and the four of its own. `loop_max_m` shadows the zero every `MachineConfig` carries,
    so the staff panel can tune the loop radius for a tenant on version 3."""

    seeded: ClassVar[frozenset[str]] = frozenset({"service_dwell_s"})

    loop_max_m: float = LOOP_MAX_M
    loop_merge_s: float = LOOP_MERGE_S
    service_dwell_s: float = SERVICE_DWELL_S
    park_radius_m: float = 0.0
    """How far from its terminus a run may have gone and still be a yard move when it times out parked; 0 is off."""


class OutingMachine(TripMachine):
    """Version 2's machine, deciding noise where version 2 decided a trip. Everything it does not override - the fix
    filter, the debounce, the checkpoints, the arrival verdict - is version 2's, unchanged."""

    schema = STATE_SCHEMA_BEFORE_STAY
    stay_schema = STATE_SCHEMA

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

    def observe(self, p: Position, zones: ZoneSet) -> None:
        before = self.fixes.last
        super().observe(p, zones)
        if self.fixes.last is not before:
            self._watch_service(p, zones)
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
            | self._park_state()
        )

    def _park_state(self) -> dict[str, Any]:
        """Written only while yard moves are on, so a state with them off is the one written before they existed."""
        if self.noise.park_radius_m <= 0:
            return {}
        return {"park": None if self.park is None else [iso(self.park[0]), self.park[1], self.park[2]]}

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

    def _leave(self, change: Change, p: Position, zones: ZoneSet) -> None:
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
        super()._leave(change, p, zones)

    def _candidate(self, p: Position, change: Change | None, zones: ZoneSet) -> None:
        super()._candidate(p, change, zones)
        if self.state is State.EN_ROUTE and self.service_out:
            self._take_back_visit()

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
        whatever checkpoint it passed. Anything else is version 2's close."""
        trip = self._trip
        if zone.name == trip.start_zone and trip.far.m <= self.noise.loop_max_m:
            return Arrival(zone, excursion=self._excursion_record(change.time, NoiseKind.LOOP.value))
        return super()._arrival(change, zone, zones)

    def _time_out(self, p: Position) -> None:
        """A run that outlives the fallback while the vehicle stands parked ended when it stopped, not when the
        fallback noticed: parked is fixes within `PARK_STAY_M` of one place for `PARK_MIN_S` or more. One that never
        went beyond `park_radius_m` from its terminus was a yard move, noise; a longer one is a trip that ended at the
        park. A vehicle still moving times out as on version 2."""
        trip = self._trip
        since = None if self.park is None else self.park[0]
        if (
            self.noise.park_radius_m <= 0
            or since is None
            or since <= trip.started_at
            or (p.time - since).total_seconds() < PARK_MIN_S
        ):
            super()._time_out(p)
            return
        if trip.start_zone and trip.far.m <= self.noise.park_radius_m:
            self._excursion(since, NoiseKind.POSITIONING.value)
        else:
            self._close(CloseReason.TIMEOUT, since, None, p.can_odometer_m, (p.lat, p.lon))
        self.state = State.UNKNOWN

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
        self.service_out, self.from_zone, self.left = None, None, None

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
