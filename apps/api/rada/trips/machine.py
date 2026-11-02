"""Engine version 2: a vehicle moves between four states, and only a terminus zone changes them.

UNKNOWN: outside every terminus with no trip. AT_TERMINUS(Z): inside terminus Z. CANDIDATE(Z): left Z, not yet shown
to be on a run. EN_ROUTE: on a confirmed trip. A candidate becomes a trip once it has travelled `confirm_travel_m`
within `first_checkpoint_window_s` of leaving; otherwise it is an excursion (a fuel run, a loop round the block). An
open trip ends on entering a terminus: arrived at any other terminus, returned to its origin, or, with no terminus,
on a timeout or a gap in the data.

A zone change counts once `zone_debounce_pings` consecutive pings agree, so one stray point is ignored. Its time is
the midpoint between the last ping before the change and the first after it, and its odometer is the first one's. A
vehicle standing still never leaves its terminus, so GPS noise round a parked bus is not an excursion."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields
from datetime import datetime
from enum import StrEnum
from typing import Any

from rada.core.geo import distance_m
from rada.trips.engine import Batch
from rada.trips.events import CloseReason, StateReset
from rada.trips.positions import Position
from rada.trips.trip import Closed, OpenTrip, iso, parse_time
from rada.trips.zones import Zone, ZoneSet

MACHINE_VERSION = 2
STATE_SCHEMA = 2
JUMP_STREAK_RESET = 3
MAX_CLOSES = 100
"""The most closes and excursions one batch holds: `trips.engine_apply` takes at most 100 of each."""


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

    @classmethod
    def from_thresholds(cls, row: Mapping[str, Any]) -> "MachineConfig":
        """The active `trips.engine_thresholds` row. Every setting must be in it, so a renamed column fails loudly
        instead of running on a default; columns for later stages are ignored."""
        values: dict[str, Any] = {}
        for f in fields(cls):
            v = row[f.name]
            values[f.name] = None if v is None else (int if f.type is int else float)(v)
        return cls(**values)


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
    def __init__(self, config: MachineConfig, cursor: tuple[datetime, int] | None = None) -> None:
        self.config = config
        self.cursor = cursor if cursor and cursor[0] is not None else None
        self.reset: StateReset | None = None
        self.state = State.UNKNOWN
        self.zone: Zone | None = None
        self.trip: OpenTrip | None = None
        self.exit: Change | None = None
        self.tracker = ZoneTracker(config.zone_debounce_pings)
        self.last: Position | None = None
        self.jumps = 0
        self.still_since: datetime | None = None
        self.closed: list[Closed] = []
        self.excursions: list[dict[str, Any]] = []

    def observe(self, p: Position, zones: ZoneSet) -> None:
        if self.cursor is None or (p.time, p.seq) > self.cursor:
            self.cursor = (p.time, p.seq)
        if not self._accept(p):
            return
        last = self.last
        if last and (p.time - last.time).total_seconds() > self.config.max_gap_s:
            self._lose_track(last)
        moving = self._moving(p)
        self._track_stop(p, moving)
        if self.trip:
            moved = last is not None and (moving or self._moving(last))
            segment = distance_m(last.lat, last.lon, p.lat, p.lon) if moved and last else 0.0
            self.trip.advance(p.time, p.lat, p.lon, p.speed, segment)
        here = zones.locate(p.lat, p.lon)
        terminus = here if here and zones.is_terminus(here.name) else None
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
            self._candidate(p, change)
        elif change and change.zone:
            back = change.zone.name == self._trip.start_zone
            reason = CloseReason.RETURNED_TO_ORIGIN if back else CloseReason.ARRIVED
            self._close(reason, change.time, change.zone, change.odometer_m)
            self._arrive_at(change.zone)
        elif (p.time - self._trip.started_at).total_seconds() > self.config.timeout_fallback_s:
            self._close(CloseReason.TIMEOUT, p.time, None, p.can_odometer_m, (p.lat, p.lon))
            self.state = State.UNKNOWN
        elif here and terminus is None:
            self._trip.pass_zone(here.name)
        self.last = p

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
        if self.last is not None:
            self._lose_track(self.last)

    def to_state(self) -> dict[str, Any]:
        return {
            "schema": STATE_SCHEMA,
            "state": self.state.value,
            "zone": _zone_state(self.zone),
            "trip": None if self.trip is None else self.trip.to_state(),
            "exit": None if self.exit is None else _change_state(self.exit),
            "tracker": self.tracker.to_state(),
            "last": _position_state(self.last),
            "jumps": self.jumps,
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
        if state.get("schema") != STATE_SCHEMA:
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
        self.tracker.restore(s["tracker"])
        self.last = _position(s["last"])
        self.jumps = int(s["jumps"])
        self.still_since = None if s["still_since"] is None else parse_time(s["still_since"])
        travelling = self.state in (State.CANDIDATE, State.EN_ROUTE)
        if travelling != (self.trip is not None and self.exit is not None):
            raise ValueError("trip_invalid")
        if self.state is State.AT_TERMINUS and self.zone is None:
            raise ValueError("zone_invalid")

    @property
    def _trip(self) -> OpenTrip:
        assert self.trip is not None
        return self.trip

    def _accept(self, p: Position) -> bool:
        c = self.config
        if p.quarantined or not p.has_fix or p.sats < c.min_sats:
            return False
        if c.max_hdop is not None and p.hdop is not None and p.hdop > c.max_hdop:
            return False
        last = self.last
        if last is None:
            return True
        dt = (p.time - last.time).total_seconds()
        if dt <= 0:
            return False
        d = distance_m(last.lat, last.lon, p.lat, p.lon)
        if d > c.jump_min_m and d / dt * 3.6 > c.jump_kmh:
            self.jumps += 1
            if self.jumps < JUMP_STREAK_RESET:
                return False
            self.last = None
        self.jumps = 0
        return True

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
        self.exit, self.state = change, State.CANDIDATE

    def _candidate(self, p: Position, change: Change | None) -> None:
        exit_, c = self.exit, self.config
        assert exit_ is not None
        if change and change.zone:
            self._excursion(change.time)
            self._arrive_at(change.zone)
            return
        within = (p.time - exit_.time).total_seconds() <= c.first_checkpoint_window_s
        if within:
            self._trip.confirm_if_travelled(c.confirm_travel_m)
            if self._trip.confirmed:
                self.state = State.EN_ROUTE
        else:
            self._excursion(None)
            self.state = State.UNKNOWN

    def _excursion(self, returned_at: datetime | None) -> None:
        exit_, t = self.exit, self._trip
        assert exit_ is not None
        self.excursions.append(
            {
                "zone": t.start_zone,
                "exited_at": iso(exit_.time),
                "returned_at": None if returned_at is None else iso(returned_at),
                "distance_m": round(t.distance_m),
            }
        )
        self.trip = self.exit = None

    def _close(
        self,
        reason: CloseReason,
        at: datetime,
        zone: Zone | None,
        odometer_m: int | None,
        end: tuple[float, float] | None = None,
    ) -> None:
        t, departure = self._trip, self._departure()
        self.trip = self.exit = None
        if at <= t.started_at:
            at = t.last_time
        if at <= t.started_at:
            return
        arrived = reason is CloseReason.ARRIVED
        name = zone.name if zone else None
        here = end or ((zone.lat, zone.lon) if zone else (t.far.lat, t.far.lon))
        closed = t.close(reason, at, name, here, arrived)
        events = [
            {"type": "departed", "at": closed.trip["started_at"], "zone": t.start_zone},
            {"type": "arrived" if arrived else "closed", "at": iso(at), "zone": name},
        ]
        extra = {"reasons": [] if arrived else [reason.value], "arrival_odometer_m": odometer_m, "events": events}
        self.closed.append(Closed(closed.trip | departure | extra, closed.event))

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
    return None if z is None else {"name": z.name, "lat": z.lat, "lon": z.lon, "radius_m": z.radius_m, "main": z.main}


def _zone(s: dict[str, Any] | None) -> Zone | None:
    return None if s is None else Zone(s["name"], s["lat"], s["lon"], s["radius_m"], s["main"])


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
