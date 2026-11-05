"""Engine version 2: a vehicle moves between four states, and only a terminus zone changes them.

UNKNOWN: outside every terminus with no trip. AT_TERMINUS(Z): inside terminus Z. CANDIDATE(Z): left Z, not yet shown
to be on a run. EN_ROUTE: on a confirmed trip. A candidate becomes a trip once, within `first_checkpoint_window_s` of
leaving, it passes the first checkpoint of a route learned from Z or, when none is learned yet, has travelled
`confirm_travel_m`; otherwise it is an excursion (a fuel run, a loop round the block). An open trip ends on entering a
terminus, or, with no terminus, on a timeout or a gap in the data. Back at its origin it returned there. At another
terminus it arrived, judged by the checkpoints it passed of the routes from its origin that end there (Partial when
they fall short); when routes are learned from its origin but none ends there, it ended off its routes.

A zone change counts once `zone_debounce_pings` consecutive pings agree, so one stray point is ignored. Its time is
the midpoint between the last ping before the change and the first after it, and its odometer is the first one's. A
vehicle standing still never leaves its terminus, so GPS noise round a parked bus is not an excursion."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar

from rada.core.geo import distance_m
from rada.trips.engine import Batch
from rada.trips.events import CloseReason, NoiseKind, StateReset
from rada.trips.positions import Position
from rada.trips.routes import Progress, Route
from rada.trips.trip import Closed, OpenTrip, iso, parse_time
from rada.trips.zones import Zone, ZoneSet

MACHINE_VERSION = 2
STATE_SCHEMA = 2
JUMP_STREAK_RESET = 3
MAX_CLOSES = 100
"""The most closes and excursions one batch holds: `trips.engine_apply` takes at most 100 of each."""
LOOP_MAX_M = 1500.0
"""The seed loop radius: a run back to its origin that never went farther than this from it is a holding loop."""
LOOP_MERGE_S = 900.0
"""The seed merge window: the next loop from the same zone within this of the return is the same holding loop."""


@dataclass(frozen=True, slots=True)
class MachineConfig:
    zone_debounce_pings: int = 2
    stopped_below_kmh: int = 5
    first_checkpoint_window_s: float = 600
    confirm_travel_m: float = 1000
    timeout_fallback_s: float = 10800
    min_sats: int = 4
    max_hdop: float | None = None
    jump_kmh: float = 180
    jump_min_m: float = 200
    max_gap_s: float = 1800
    stop_min_s: float = 20
    checkpoint_radius_m: float = 100
    checkpoint_ratio_completed: float = 0.8

    loop_max_m: ClassVar[float] = 0.0
    """The loop radius every reader can count on, so route learning can read it off any config. Version 2 decides
    nothing by it and keeps it at zero: a version 2 tenant's checkpoints are the same after this release as before it.
    Version 3 makes it a setting of its own (`outings.NoiseConfig`, seeded `LOOP_MAX_M`), which shadows this zero, so
    the clearance applies to a tenant only once that tenant is on version 3."""

    @classmethod
    def from_thresholds(cls, row: Mapping[str, Any]) -> "MachineConfig":
        """The active `trips.engine_thresholds` row. Every setting must be in it, so a renamed column fails loudly
        instead of running on a default; columns for later stages are ignored."""
        values: dict[str, Any] = {}
        for f in fields(cls):
            v = row[f.name]
            values[f.name] = None if v is None else (int if f.type is int else float)(v)
        return cls(**values)


@dataclass(slots=True)
class FixFilter:
    """The fixes version 2 reads, in time order: none quarantined, missing, short of satellites or too uncertain, none
    at or before the time of the last one read, and none further from it than a vehicle drives, unless such jumps go on,
    when the last one was the wrong fix. Each fix read becomes `last`, and `previous` is the one it follows: None for
    the first, and after a run of jumps."""

    config: MachineConfig
    last: Position | None = None
    jumps: int = 0
    previous: Position | None = field(default=None, init=False)

    def accept(self, p: Position) -> bool:
        c = self.config
        if p.quarantined or not p.has_fix or p.sats < c.min_sats:
            return False
        if c.max_hdop is not None and p.hdop is not None and p.hdop > c.max_hdop:
            return False
        previous = self.last
        if previous is not None:
            dt = (p.time - previous.time).total_seconds()
            if dt <= 0:
                return False
            d = distance_m(previous.lat, previous.lon, p.lat, p.lon)
            if d > c.jump_min_m and d / dt * 3.6 > c.jump_kmh:
                self.jumps += 1
                if self.jumps < JUMP_STREAK_RESET:
                    return False
                previous = None
        self.last, self.previous, self.jumps = p, previous, 0
        return True


class State(StrEnum):
    UNKNOWN = "unknown"
    AT_TERMINUS = "at_terminus"
    CANDIDATE = "candidate"
    EN_ROUTE = "en_route"


@dataclass(frozen=True, slots=True)
class Change:
    zone: Zone | None
    time: datetime
    odometer_m: int | None
    lat: float
    lon: float


class ZoneTracker:
    """The settled terminus, which changes only when enough consecutive pings agree on another."""

    def __init__(self, pings: int) -> None:
        self.pings = pings
        self.zone: Zone | None = None
        self.prev: Position | None = None
        self.pending: tuple[Zone | None, Position, Position | None, int] | None = None

    def see(self, p: Position, zone: Zone | None) -> Change | None:
        prev, self.prev = self.prev, p
        if zone == self.zone:
            self.pending = None
            return None
        if self.pending is None or self.pending[0] != zone:
            self.pending = (zone, p, prev, 1)
        else:
            self.pending = (*self.pending[:3], self.pending[3] + 1)
        _, first, before, agreeing = self.pending
        if agreeing < self.pings:
            return None
        self.zone, self.pending = zone, None
        at = first.time if before is None else before.time + (first.time - before.time) / 2
        return Change(zone, at, first.can_odometer_m, first.lat, first.lon)

    def settle(self, zone: Zone) -> None:
        """Takes `zone` as settled without waiting for agreeing pings: a caller that has decided the vehicle is
        there by another measure than the discs, such as how long it has stood still."""
        self.zone, self.pending = zone, None

    def forget_last(self) -> None:
        """After a gap the last ping is too old to time a change by."""
        self.prev = None

    def to_state(self) -> dict[str, Any]:
        pending = self.pending
        return {
            "zone": _zone_state(self.zone),
            "prev": _position_state(self.prev),
            "pending": None
            if pending is None
            else [_zone_state(pending[0]), _position_state(pending[1]), _position_state(pending[2]), pending[3]],
        }

    def restore(self, s: dict[str, Any]) -> None:
        self.zone, self.prev = _zone(s["zone"]), _position(s["prev"])
        if p := s["pending"]:
            first = _position(p[1])
            if first is None or int(p[3]) < 1:
                raise ValueError("pending_invalid")
            self.pending = (_zone(p[0]), first, _position(p[2]), int(p[3]))


class TripMachine:
    schema: ClassVar[int] = STATE_SCHEMA
    """The state shape this machine writes and reads. A version that holds more than version 2 gives itself its own
    number, so switching a tenant's engine starts the machine fresh instead of reading a state it misreads."""

    def __init__(self, config: MachineConfig, cursor: tuple[datetime, int] | None = None) -> None:
        self.config = config
        self.cursor = cursor if cursor and cursor[0] is not None else None
        self.reset: StateReset | None = None
        self.state = State.UNKNOWN
        self.zone: Zone | None = None
        self.trip: OpenTrip | None = None
        self.exit: Change | None = None
        self.progress = Progress()
        self.tracker = ZoneTracker(config.zone_debounce_pings)
        self.fixes = FixFilter(config)
        self.still_since: datetime | None = None
        self.closed: list[Closed] = []
        self.excursions: list[dict[str, Any]] = []

    def observe(self, p: Position, zones: ZoneSet) -> None:
        if self.cursor is None or (p.time, p.seq) > self.cursor:
            self.cursor = (p.time, p.seq)
        if not self.fixes.accept(p):
            return
        last = self.fixes.previous
        if last and (p.time - last.time).total_seconds() > self.config.max_gap_s:
            self._lose_track(last)
        moving = self._moving(p)
        self._track_stop(p, moving)
        if self.trip:
            moved = last is not None and (moving or self._moving(last))
            segment = distance_m(last.lat, last.lon, p.lat, p.lon) if moved and last else 0.0
            self.trip.advance(p.time, p.lat, p.lon, p.speed, segment)
            self._pass_checkpoints(p, zones)
        here = zones.locate(p.lat, p.lon)
        terminus = self._settled(here, zones)
        if self.state is State.AT_TERMINUS and not moving:
            terminus = self.zone
        change = self.tracker.see(p, terminus)
        if self.state is State.UNKNOWN:
            if change and change.zone:
                self._arrive_at(change.zone)
        elif self.state is State.AT_TERMINUS:
            if change:
                self._leave(change, p, zones) if change.zone is None else self._arrive_at(change.zone)
        elif self.state is State.CANDIDATE:
            self._candidate(p, change, zones)
        elif change and change.zone:
            self._enter(change, change.zone, zones)
            self._arrive_at(change.zone)
        elif (p.time - self._trip.started_at).total_seconds() > self.config.timeout_fallback_s:
            self._close(CloseReason.TIMEOUT, p.time, None, p.can_odometer_m, (p.lat, p.lon))
            self.state = State.UNKNOWN
        elif here and terminus is None:
            self._trip.pass_zone(here.name)

    def take(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """The closed trips and the open one, the trip_closed events, and the excursions, all since the last take."""
        trips = [c.trip for c in self.closed]
        events = [c.event for c in self.closed]
        if self.state is State.EN_ROUTE:
            trips.append(self._trip.live() | self._departure())
        excursions, self.closed, self.excursions = self.excursions, [], []
        return sorted(trips, key=lambda t: t["started_at"]), events, excursions

    @property
    def closes(self) -> int:
        return len(self.closed) + len(self.excursions)

    def cut(self) -> None:
        """Ends what is open at the last ping, as a gap does: the positions end there."""
        if self.fixes.last is not None:
            self._lose_track(self.fixes.last)

    def to_state(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "state": self.state.value,
            "zone": _zone_state(self.zone),
            "trip": None if self.trip is None else self.trip.to_state(),
            "exit": None if self.exit is None else _change_state(self.exit),
            "progress": self.progress.to_state(),
            "tracker": self.tracker.to_state(),
            "last": _position_state(self.fixes.last),
            "jumps": self.fixes.jumps,
            "still_since": None if self.still_since is None else iso(self.still_since),
        }

    @classmethod
    def from_state(
        cls, state: dict[str, Any] | None, config: MachineConfig, cursor: tuple[datetime, int] | None = None
    ) -> "TripMachine":
        """A state this machine cannot read starts it fresh, with `reset` naming why. It never raises, because a
        state that fails once fails every batch; `trips.engine_apply` closes the abandoned live trip as stale."""
        machine = cls(config, cursor)
        if not state:
            return machine
        if state.get("schema") != cls.schema:
            machine.reset = StateReset.UNKNOWN_SCHEMA
            return machine
        try:
            machine._restore(state)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            machine = cls(config, cursor)
            machine.reset = StateReset.STATE_INVALID
        return machine

    def _restore(self, s: dict[str, Any]) -> None:
        self.state = State(s["state"])
        self.zone = _zone(s["zone"])
        self.trip = None if s["trip"] is None else OpenTrip.from_state(s["trip"])
        self.exit = None if s["exit"] is None else _change(s["exit"])
        self.progress = Progress.from_state(s.get("progress"))
        self.tracker.restore(s["tracker"])
        self.fixes = FixFilter(self.config, _position(s["last"]), int(s["jumps"]))
        self.still_since = None if s["still_since"] is None else parse_time(s["still_since"])
        travelling = self.state in (State.CANDIDATE, State.EN_ROUTE)
        if travelling != (self.trip is not None and self.exit is not None):
            raise ValueError("trip_invalid")
        if not travelling and not self.progress.empty:
            raise ValueError("progress_invalid")
        if self.state is State.AT_TERMINUS and self.zone is None:
            raise ValueError("zone_invalid")

    @property
    def _trip(self) -> OpenTrip:
        assert self.trip is not None
        return self.trip

    def _settled(self, here: Zone | None, zones: ZoneSet) -> Zone | None:
        """The zone the tracker follows. Version 2 follows termini alone, so a zone of another kind is open road to
        it; a version that acts on service places follows those too."""
        return here if here and zones.is_terminus(here.name) else None

    def _excursion_kind(self, zone: Zone | None) -> str:
        """What a run that ended at `zone` was. Version 2 knows one kind of noise."""
        return NoiseKind.LOOP.value

    def _confirm_travel_m(self) -> float:
        """How far a departure must travel to be a trip where no route is learned from its origin."""
        return self.config.confirm_travel_m

    def _moving(self, p: Position) -> bool:
        """CAN speed first, then the tracker's movement input, then GPS speed."""
        if p.can_speed is not None:
            return p.can_speed >= self.config.stopped_below_kmh
        if p.moving is not None:
            return p.moving
        return p.speed >= self.config.stopped_below_kmh

    def _track_stop(self, p: Position, moving: bool) -> None:
        if not moving:
            self.still_since = self.still_since or p.time
            return
        since, self.still_since = self.still_since, None
        t = self.trip
        if since and t and since >= t.started_at and (p.time - since).total_seconds() >= self.config.stop_min_s:
            t.count_stop()

    def _lose_track(self, last: Position) -> None:
        if self.state is State.EN_ROUTE:
            self._close(CloseReason.GAP, last.time, None, last.can_odometer_m, (last.lat, last.lon))
            self.state = State.UNKNOWN
        elif self.state is State.CANDIDATE:
            self._excursion(None)
            self.state = State.UNKNOWN
        self.still_since = None
        self.tracker.forget_last()

    def _arrive_at(self, zone: Zone) -> None:
        self.state, self.zone = State.AT_TERMINUS, zone

    def _leave(self, change: Change, p: Position, zones: ZoneSet) -> None:
        """The candidate starts at the change, so the way from its first ping to this one counts."""
        z = self.zone
        assert z is not None
        self.trip = OpenTrip.depart(change.time, z.name, (z.lat, z.lon), (change.lat, change.lon), zones.version)
        self.trip.advance(p.time, p.lat, p.lon, p.speed, distance_m(change.lat, change.lon, p.lat, p.lon))
        self.exit, self.state, self.progress = change, State.CANDIDATE, Progress()
        self._pass_checkpoints(p, zones)

    def _pass_checkpoints(self, p: Position, zones: ZoneSet) -> None:
        routes = zones.routes_from(self._trip.start_zone)
        self.progress.see(routes, p.lat, p.lon, p.time, self.config.checkpoint_radius_m)

    def _candidate(self, p: Position, change: Change | None, zones: ZoneSet) -> None:
        """Only a route's first checkpoint confirms: a vehicle that passes it is on a run its origin is known for."""
        exit_, c = self.exit, self.config
        assert exit_ is not None
        if change and change.zone:
            self._excursion(change.time, self._excursion_kind(change.zone))
            self._arrive_at(change.zone)
            return
        if (p.time - exit_.time).total_seconds() > c.first_checkpoint_window_s:
            self._excursion(None)
            self.state = State.UNKNOWN
            return
        if routes := zones.routes_from(self._trip.start_zone):
            confirmed = self.progress.reached_first(routes)
        else:
            self._trip.confirm_if_travelled(self._confirm_travel_m())
            confirmed = self._trip.confirmed
        if confirmed:
            self.state = State.EN_ROUTE

    def _enter(self, change: Change, zone: Zone, zones: ZoneSet) -> None:
        """The open trip enters terminus `zone`. The routes from its origin that end there judge an arrival; with none
        learned from its origin, any other terminus is an arrival, as before routes were learned."""
        origin = self._trip.start_zone
        routes = zones.routes_from(origin)
        ending = tuple(r for r in routes if r.destination == zone.name)
        if zone.name == origin:
            reason = CloseReason.RETURNED_TO_ORIGIN
        elif routes and not ending:
            reason = CloseReason.OFF_ROUTE_END
        else:
            reason = CloseReason.ARRIVED
        self._close(reason, change.time, zone, change.odometer_m, judged_by=ending)

    def _excursion(self, returned_at: datetime | None, kind: str | None = None) -> None:
        exit_, t = self.exit, self._trip
        assert exit_ is not None
        kind = kind or self._excursion_kind(None)
        self._record_excursion(
            {
                "zone": t.start_zone,
                "exited_at": iso(exit_.time),
                "returned_at": None if returned_at is None else iso(returned_at),
                "distance_m": round(t.distance_m),
                "kind": kind,
                "loops": 1,
            }
        )
        self._drop_trip()

    def _record_excursion(self, record: dict[str, Any]) -> None:
        """The noise run this batch reports. A version that merges repeated loops holds one back instead."""
        self.excursions.append(record)

    def _close(
        self,
        reason: CloseReason,
        at: datetime,
        zone: Zone | None,
        odometer_m: int | None,
        end: tuple[float, float] | None = None,
        judged_by: Sequence[Route] = (),
    ) -> None:
        """An arrival with `judged_by`, the routes ending where it arrived, is Partial when its checkpoints fall short,
        and records how many it passed, each checkpoint of the route as judged, and the passages as checkpoint
        events."""
        t, departure, progress = self._trip, self._departure(), self.progress
        self._drop_trip()
        if at <= t.started_at:
            at = t.last_time
        if at <= t.started_at:
            return
        arrived = reason is CloseReason.ARRIVED
        verdict = progress.judge(judged_by, at, self.config.checkpoint_ratio_completed) if judged_by else None
        name = zone.name if zone else None
        here = end or ((zone.lat, zone.lon) if zone else (t.far.lat, t.far.lon))
        closed = t.close(reason, at, name, here, arrived, partial=bool(verdict and verdict.reasons))
        events = [
            {"type": "departed", "at": closed.trip["started_at"], "zone": t.start_zone},
            *(verdict.events if verdict else ()),
            {"type": "arrived" if arrived else "closed", "at": iso(at), "zone": name},
        ]
        reasons = list(verdict.reasons) if verdict else ([] if arrived else [reason.value])
        extra: dict[str, Any] = {"reasons": reasons, "arrival_odometer_m": odometer_m, "events": events}
        if verdict:
            extra |= {
                "checkpoints_passed": verdict.passed,
                "checkpoints_total": verdict.total,
                "checkpoints": list(verdict.checkpoints),
            }
        self.closed.append(Closed(closed.trip | departure | extra, closed.event))

    def _drop_trip(self) -> None:
        self.trip = self.exit = None
        self.progress = Progress()

    def _departure(self) -> dict[str, Any]:
        return {"departure_odometer_m": self.exit.odometer_m if self.exit else None}


def run(
    state: dict[str, Any] | None,
    positions: Iterable[Position],
    zones: ZoneSet,
    config: MachineConfig | None = None,
    cursor: tuple[datetime, int] | None = None,
) -> Batch:
    """One batch over `positions`, oldest first. It ends early once it holds `MAX_CLOSES` closes and excursions, at
    the end of that position's time group and never inside one: the next read starts after the cursor's time, so the
    rest of a split group would be lost. The positions it did not reach are read again for the next batch."""
    machine = TripMachine.from_state(state, config or MachineConfig(), cursor)
    full_at: datetime | None = None
    for p in positions:
        if full_at is not None and p.time > full_at:
            break
        machine.observe(p, zones)
        if full_at is None and machine.closes >= MAX_CLOSES:
            full_at = p.time
    trips, events, excursions = machine.take()
    cursor_time, cursor_seq = machine.cursor if machine.cursor else (None, None)
    return Batch(machine.to_state(), cursor_time, cursor_seq, trips, events, MACHINE_VERSION, machine.reset, excursions)


def cut(
    state: dict[str, Any] | None, config: MachineConfig | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """What is still open in `state`, ended at its last ping: a trip closed with reason `gap`, a candidate as an
    excursion that never came back. A span that ends, such as a replayed history, leaves nothing open."""
    machine = TripMachine.from_state(state, config or MachineConfig())
    machine.cut()
    trips, _, excursions = machine.take()
    return trips, excursions


def _zone_state(z: Zone | None) -> dict[str, Any] | None:
    if z is None:
        return None
    return {"name": z.name, "lat": z.lat, "lon": z.lon, "radius_m": z.radius_m, "main": z.main, "kind": z.kind}


def _zone(s: dict[str, Any] | None) -> Zone | None:
    if s is None:
        return None
    return Zone(s["name"], s["lat"], s["lon"], s["radius_m"], s["main"], str(s.get("kind") or ""))


def _position_state(p: Position | None) -> dict[str, Any] | None:
    if p is None:
        return None
    return {
        "seq": p.seq,
        "time": iso(p.time),
        "lat": p.lat,
        "lon": p.lon,
        "speed": p.speed,
        "sats": p.sats,
        "moving": p.moving,
        "can_speed": p.can_speed,
        "can_odometer_m": p.can_odometer_m,
    }


def _position(s: dict[str, Any] | None) -> Position | None:
    if s is None:
        return None
    return Position(
        s["seq"],
        parse_time(s["time"]),
        s["lat"],
        s["lon"],
        s["speed"],
        s["sats"],
        moving=s["moving"],
        can_speed=s["can_speed"],
        can_odometer_m=s["can_odometer_m"],
    )


def _change_state(c: Change) -> dict[str, Any]:
    return {"zone": _zone_state(c.zone), "time": iso(c.time), "odometer_m": c.odometer_m, "lat": c.lat, "lon": c.lon}


def _change(s: dict[str, Any]) -> Change:
    return Change(_zone(s["zone"]), parse_time(s["time"]), s["odometer_m"], s["lat"], s["lon"])
