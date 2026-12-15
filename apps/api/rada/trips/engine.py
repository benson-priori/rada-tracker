from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from rada.core.geo import distance_m
from rada.trips.events import CloseReason, StateReset
from rada.trips.positions import Position
from rada.trips.renames import renamed
from rada.trips.trip import Closed, OpenTrip, iso, parse_time
from rada.trips.zones import ZoneSet

ENGINE_VERSION = 1
STATE_SCHEMA = 1
JUMP_STREAK_RESET = 3
MAX_CLOSES = 100
"""The most trips one batch closes: `trips.engine_apply` takes at most 100 events, and each close is one."""


@dataclass(frozen=True, slots=True)
class EngineConfig:
    dwell_s: float = 120
    moving_kmh: int = 5
    min_trip_m: float = 1000
    turn_back_m: float | None = 2000
    min_sats: int = 4
    jump_kmh: float = 180
    jump_min_m: float = 200
    stop_min_s: float = 20
    long_stop_s: float = 2700
    ignition_off_s: float = 600
    max_gap_s: float = 1800


@dataclass(slots=True)
class Fix:
    time: datetime
    lat: float
    lon: float
    speed: int


@dataclass(slots=True)
class Visit:
    zone: str
    entered_at: datetime
    lat: float
    lon: float
    stationary_s: float = 0.0
    established: bool = False


@dataclass(slots=True)
class Stop:
    since: datetime
    until: datetime
    lat: float
    lon: float


@dataclass(frozen=True, slots=True)
class Batch:
    state: dict[str, Any]
    cursor_time: datetime | None
    cursor_seq: int | None
    trips: list[dict[str, Any]]
    events: list[dict[str, Any]]
    engine_version: int
    reset: StateReset | None = None
    excursions: list[dict[str, Any]] = field(default_factory=list)


class VehicleEngine:
    def __init__(self, config: EngineConfig, cursor: tuple[datetime, int] | None = None) -> None:
        self.config = config
        self.cursor = cursor if cursor and cursor[0] is not None else None
        self.last: Fix | None = None
        self.visit: Visit | None = None
        self.trip: OpenTrip | None = None
        self.stop: Stop | None = None
        self.ignition_off_since: datetime | None = None
        self.jumps = 0
        self.reset: StateReset | None = None
        self._closed: list[Closed] = []

    def observe(self, p: Position, zones: ZoneSet) -> None:
        if self.cursor is None or (p.time, p.seq) > self.cursor:
            self.cursor = (p.time, p.seq)
        if not self._accept(p):
            return
        c = self.config
        last = self.last
        if last and (p.time - last.time).total_seconds() > c.max_gap_s:
            self._interrupt(CloseReason.GAP, last.time, (last.lat, last.lon))
            self.stop = None
            self.ignition_off_since = None
        moving = p.speed >= c.moving_kmh
        dt = (p.time - last.time).total_seconds() if last else 0.0
        segment = 0.0
        if last and self.trip and (moving or last.speed >= c.moving_kmh):
            segment = distance_m(last.lat, last.lon, p.lat, p.lon)
        self._track_stop(p, moving)
        self.ignition_off_since = (self.ignition_off_since or p.time) if p.ignition is False else None
        if self.trip:
            self.trip.advance(p.time, p.lat, p.lon, p.speed, segment)
            self.trip.confirm_if_travelled(c.min_trip_m)
        self._track_zone(p, zones, dt, moving)
        if self.trip and self.visit is None:
            self._check_turn_back(p)
            self._check_long_stop(p)
        self.last = Fix(p.time, p.lat, p.lon, p.speed)

    @property
    def closes(self) -> int:
        return len(self._closed)

    def cut(self) -> None:
        """Closes the open trip at the last fix, as a gap does: the positions end there."""
        if self.last is not None:
            self._interrupt(CloseReason.GAP, self.last.time, (self.last.lat, self.last.lon))

    def take(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        trips = [c.trip for c in self._closed]
        events = [c.event for c in self._closed]
        if self.trip and self.trip.confirmed:
            trips.append(self.trip.live())
        self._closed = []
        return sorted(trips, key=lambda t: t["started_at"]), events

    def _accept(self, p: Position) -> bool:
        c = self.config
        if p.quarantined or not p.has_fix or p.sats < c.min_sats:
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

    def _track_stop(self, p: Position, moving: bool) -> None:
        s = self.stop
        if moving:
            t = self.trip
            if s and t and s.since >= t.started_at and (s.until - s.since).total_seconds() >= self.config.stop_min_s:
                t.count_stop()
            self.stop = None
        elif s is None:
            self.stop = Stop(p.time, p.time, p.lat, p.lon)
        else:
            s.until = p.time

    def _track_zone(self, p: Position, zones: ZoneSet, dt: float, moving: bool) -> None:
        zone = zones.locate(p.lat, p.lon)
        v = self.visit
        if v and (zone is None or zone.name != v.zone):
            self._leave(v, p, zones)
            v = self.visit = None
        if zone and v is None:
            self.visit = Visit(zone.name, p.time, zone.lat, zone.lon)
            return
        if v and not moving and dt > 0:
            v.stationary_s += dt
            if not v.established and v.stationary_s >= self.config.dwell_s:
                self._establish(v, zones)

    def _leave(self, v: Visit, p: Position, zones: ZoneSet) -> None:
        t = self.trip
        if t is None:
            if v.established:
                self.trip = OpenTrip.depart(p.time, v.zone, (v.lat, v.lon), (p.lat, p.lon), zones.version)
            return
        if v.zone == t.start_zone and not t.confirmed:
            return
        t.pass_zone(v.zone)

    def _establish(self, v: Visit, zones: ZoneSet) -> None:
        v.established = True
        t = self.trip
        self.trip = None
        if t is None or not t.confirmed:
            return
        self._closed.append(
            t.close(CloseReason.ARRIVED, v.entered_at, v.zone, (v.lat, v.lon), zones.is_terminus(v.zone))
        )

    def _check_turn_back(self, p: Position) -> None:
        t = self.trip
        limit = self.config.turn_back_m
        if t and limit and t.confirmed and t.far.time > t.started_at and t.turned_back(p.lat, p.lon, limit):
            closed, self.trip = t.split_at_far((p.lat, p.lon), p.time)
            self._closed.append(closed)

    def _check_long_stop(self, p: Position) -> None:
        s, t, c = self.stop, self.trip, self.config
        if s is None or t is None:
            return
        still = (p.time - s.since).total_seconds()
        off = self.ignition_off_since
        parked = off is not None and (p.time - max(off, s.since)).total_seconds() >= c.ignition_off_s
        if still >= c.long_stop_s or parked:
            self._interrupt(CloseReason.LONG_STOP, s.since, (s.lat, s.lon))

    def _interrupt(self, reason: CloseReason, ended_at: datetime, end: tuple[float, float]) -> None:
        t = self.trip
        self.trip = None
        if t is None or not t.confirmed:
            return
        if ended_at <= t.started_at:
            ended_at = t.last_time
        if ended_at > t.started_at:
            self._closed.append(t.close(reason, ended_at, None, end, False))

    def to_state(self) -> dict[str, Any]:
        return {
            "schema": STATE_SCHEMA,
            "last": None if self.last is None else _fix_state(self.last),
            "visit": None if self.visit is None else _visit_state(self.visit),
            "trip": None if self.trip is None else self.trip.to_state(),
            "stop": None if self.stop is None else _stop_state(self.stop),
            "ignition_off_since": None if self.ignition_off_since is None else iso(self.ignition_off_since),
            "jumps": self.jumps,
        }

    @classmethod
    def from_state(
        cls, state: dict[str, Any] | None, config: EngineConfig, cursor: tuple[datetime, int] | None = None
    ) -> "VehicleEngine":
        """A state this engine cannot read starts it fresh, with `reset` naming why. It never raises, because a
        state that fails once fails every batch; `trips.engine_apply` closes the abandoned live trip as stale."""
        engine = cls(config, cursor)
        if not state:
            return engine
        if state.get("schema") != STATE_SCHEMA:
            engine.reset = StateReset.UNKNOWN_SCHEMA
            return engine
        try:
            engine._restore(state)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            engine = cls(config, cursor)
            engine.reset = StateReset.STATE_INVALID
        return engine

    def _restore(self, state: dict[str, Any]) -> None:
        engine = self
        if s := state.get("last"):
            engine.last = Fix(parse_time(s["time"]), s["lat"], s["lon"], s["speed"])
        if s := state.get("visit"):
            engine.visit = Visit(
                s["zone"], parse_time(s["entered_at"]), s["lat"], s["lon"], s["stationary_s"], s["established"]
            )
        if s := state.get("trip"):
            engine.trip = OpenTrip.from_state(s)
        if s := state.get("stop"):
            engine.stop = Stop(parse_time(s["since"]), parse_time(s["until"]), s["lat"], s["lon"])
        if s := state.get("ignition_off_since"):
            engine.ignition_off_since = parse_time(s)
        engine.jumps = int(state.get("jumps", 0))


def run(
    state: dict[str, Any] | None,
    positions: Iterable[Position],
    zones: ZoneSet,
    config: EngineConfig | None = None,
    cursor: tuple[datetime, int] | None = None,
) -> Batch:
    """One batch over `positions`, oldest first. It ends early once it has closed `MAX_CLOSES` trips, at the end of
    that position's time group and never inside one: the next read starts after the cursor's time, so the rest of a
    split group would be lost. The positions it did not reach are read again for the next batch."""
    engine = VehicleEngine.from_state(renamed(state, zones), config or EngineConfig(), cursor)
    full_at: datetime | None = None
    for p in positions:
        if full_at is not None and p.time > full_at:
            break
        engine.observe(p, zones)
        if full_at is None and engine.closes >= MAX_CLOSES:
            full_at = p.time
    trips, events = engine.take()
    cursor_time, cursor_seq = engine.cursor if engine.cursor else (None, None)
    return Batch(engine.to_state(), cursor_time, cursor_seq, trips, events, ENGINE_VERSION, engine.reset)


def cut(state: dict[str, Any] | None, config: EngineConfig | None = None) -> list[dict[str, Any]]:
    """The trip still open in `state`, closed at its last fix with reason `gap`; none when no trip is confirmed. A span
    that ends, such as a replayed history, leaves no trip open."""
    engine = VehicleEngine.from_state(state, config or EngineConfig())
    engine.cut()
    return [t for t in engine.take()[0] if t["status"] != "live"]


def _fix_state(f: Fix) -> dict[str, Any]:
    return {"time": iso(f.time), "lat": f.lat, "lon": f.lon, "speed": f.speed}


def _visit_state(v: Visit) -> dict[str, Any]:
    return {
        "zone": v.zone,
        "entered_at": iso(v.entered_at),
        "lat": v.lat,
        "lon": v.lon,
        "stationary_s": v.stationary_s,
        "established": v.established,
    }


def _stop_state(s: Stop) -> dict[str, Any]:
    return {"since": iso(s.since), "until": iso(s.until), "lat": s.lat, "lon": s.lon}
