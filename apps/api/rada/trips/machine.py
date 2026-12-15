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
vehicle standing still never leaves its terminus, so GPS noise round a parked bus is not an excursion.

Entering a terminus is not yet arriving when `arrive_min_stay_s` is set: a matatu crawling through a jam spot that
nightly learning took for a terminus enters it as surely as one pulling in. The arrival waits for a stay - the fixes
in the zone staying within `arrive_stay_m` of the latest for `arrive_min_stay_s` - and the vehicle that leaves without
one passed through, so the zone joins the trip's `via` and the trip goes on. A vehicle that turns for home in the
terminus arrived there all the same: the farthest its run got from the origin was inside the terminus, at least
`arrive_stay_m` farther than where it entered, and when it leaves it is at least `arrive_stay_m` nearer the origin
than that. A matatu that drops its passengers, rounds the roundabout and heads back to town never stands for the
stay, yet that is where its run ended; a crawl through a jam keeps getting farther from the origin, so it still passes
through. Only positions and times decide: one fast GPS speed would cancel a real arrival, and the ignition reads on
nearly always. What the arrival makes of the trip is worked out at the entry, so a confirmed arrival closes at the
entry time with the figures the trip had then; only knowing it comes later. A tracker that falls silent in the zone
for longer than `max_gap_s` arrived, as `trips.job_close_stale_trips` takes it when it never reports again.
`arrive_min_stay_s` 0 arrives on entry. A zone of kind stage may ask its own stay, `stage_min_stay_s`: a stage on a
through road is where a matatu drops off for a few minutes and carries on, while a town terminus is where its run
ends, so a stay long enough to tell the two apart at a stage would cut a real arrival short in town."""

import itertools
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar

from rada.core.geo import distance_m
from rada.trips.engine import Batch
from rada.trips.events import CloseReason, NoiseKind, StateReset
from rada.trips.positions import Position
from rada.trips.renames import renamed
from rada.trips.routes import Line, Progress, Route
from rada.trips.trip import Closed, OpenTrip, iso, parse_time
from rada.trips.zones import Zone, ZoneKind, ZoneSet

MACHINE_VERSION = 2
STATE_SCHEMA = 4
"""A state holding an arrival that waits on its stay (`pending`). A state holding none is written as
`STATE_SCHEMA_BEFORE_STAY`, the shape before the stay existed, so with the stay switched off nothing stored changes
and a build from before it still reads every state; one that does hold a pending arrival is refused by such a build
rather than misread. Both are read."""
STATE_SCHEMA_BEFORE_STAY = 2
JUMP_STREAK_RESET = 3
MAX_CLOSES = 100
"""The most closes and excursions one batch holds: `trips.engine_apply` takes at most 100 of each."""
LOOP_MAX_M = 1500.0
"""The seed loop radius: a run back to its origin that never went farther than this from it is a holding loop."""
LOOP_MERGE_S = 900.0
"""The seed merge window: the next loop from the same zone within this of the return is the same holding loop."""
MAX_STAY_FIXES = 400
"""The most fixes a pending arrival keeps. A stay is at most 300 s (`trips.engine_thresholds`, and the stage stay a
rules proposal tries), so a tracker reporting every second needs fewer; the bound keeps the state small whatever a
tracker sends, and dropping the oldest can only make a stay harder to show, never easier."""
PARK_STAY_M = 100.0
"""How far the fixes of a parked vehicle may wander from where it stopped: a yard's GPS noise, not a move."""
PARK_MIN_S = 600.0
"""How long the fixes must have stood still for a run that times out to have parked rather than still be moving."""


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
    arrive_min_stay_s: float = 0
    """How long a vehicle must stay in a terminus before entering it is an arrival; 0 arrives on entry."""
    arrive_stay_m: float = 50
    """How far the fixes of a stay may lie from the latest, for queue creep and GPS jitter."""
    version: int | None = None
    """The `trips.engine_thresholds` version these settings were read from, which every trip closed under them
    records, so trips made before and after a change can be told apart. None when they were not read from the table."""
    stage_min_stay_s: float | None = None
    """The stay at a zone of kind stage; None asks the same stay as anywhere else."""
    stage_queue_ratio: float = 0.0
    """At a stage, a vehicle that has been inside it for the stage's stay and drove at least this many times the
    straight line between the two ends of that time queued there, which is a stay; 0 counts only standing still."""
    stage_turn_m: float = 0.0
    """At a stage the vehicle stood in for `arrive_min_stay_s`, how far from it a trip may still turn for home after
    leaving, its farthest point within this of the stage; 0 counts only a turn made inside it."""
    checkpoint_line_s: float = 0.0
    """The longest gap between two fixes whose straight run passes a checkpoint, when it comes within the radius of
    it; 0 counts only the fixes."""
    last_checkpoint_on_arrival: bool = False
    """An arrival at the end of a route passes its last checkpoint when nothing else did."""
    return_complete_m: float = 0.0
    """A trip back at its origin is a whole run once it has travelled this far, and is done; 0 keeps every return
    short."""
    detour_ratio: float = 0.0
    """An arrival that falls short of its route's checkpoints is done when it travelled at least the route's span and
    at most this many times it, a run by another road; 0 keeps it short."""
    turn_reach_m: float = 0.0
    """A trip that turns for home by `stage_turn_m` with its farthest point outside a terminus other than its origin but
    within this of its centre arrived there when it got farthest, and the vehicle departs from there; 0 leaves the run
    whole."""
    late_arrival_m: float = 0.0
    """A departure whose first checkpoint window ran out is still a trip when, without a gap in its fixes and within
    `timeout_fallback_s` of leaving, it enters a terminus other than its origin having travelled at least this far; 0
    drops it as noise when the window runs out."""
    overnight_park_s: float = 0.0
    """How long the fixes must stand within `PARK_STAY_M` of one place, inside a zone that is not a terminus, for the
    vehicle to have parked there overnight; 0 never takes a place for an overnight park."""
    overnight_start_m: float = 0.0
    """A run out of an overnight park that enters a terminus having travelled at least this far, without a gap in its
    fixes and within `timeout_fallback_s`, is a trip from the park; 0 starts trips at termini only."""
    night_arrival: bool = False
    """A trip that ends parked inside the zone of the vehicle's last overnight park arrived there when it parked, not
    timed out or lost: parked is fixes within `PARK_STAY_M` of one place for `PARK_MIN_S`, or a tracker gone silent
    there. Off leaves such a trip to the fallback."""
    route_span_ratio: float = 0.0
    """A route whose span is more than this many times the straight line between the centres of its ends was learned
    from a run the long way round and does not judge an arrival; 0 lets every route judge."""

    loop_max_m: ClassVar[float] = 0.0
    """The loop radius every reader can count on, so route learning can read it off any config. Version 2 decides
    nothing by it and keeps it at zero: a version 2 tenant's checkpoints are the same after this release as before it.
    Version 3 makes it a setting of its own (`outings.NoiseConfig`, seeded `LOOP_MAX_M`), which shadows this zero, so
    the clearance applies to a tenant only once that tenant is on version 3."""

    seeded: ClassVar[frozenset[str]] = frozenset(
        {
            "stage_min_stay_s",
            "stage_queue_ratio",
            "stage_turn_m",
            "checkpoint_line_s",
            "last_checkpoint_on_arrival",
            "return_complete_m",
            "late_arrival_m",
            "overnight_park_s",
            "overnight_start_m",
            "night_arrival",
            "detour_ratio",
            "turn_reach_m",
            "route_span_ratio",
        }
    )
    """Settings the thresholds row has no column for, which keep the seed they are declared with."""

    def stay_at(self, zone: Zone) -> float:
        """How long a vehicle must stay in `zone` before entering it is an arrival; 0 arrives on entry."""
        if zone.kind == ZoneKind.STAGE and self.stage_min_stay_s is not None:
            return self.stage_min_stay_s
        return self.arrive_min_stay_s

    def queue_ratio_at(self, zone: Zone) -> float:
        return self.stage_queue_ratio if zone.kind == ZoneKind.STAGE else 0.0

    def turn_at(self, zone: Zone) -> float:
        return self.stage_turn_m if zone.kind == ZoneKind.STAGE else 0.0

    @classmethod
    def from_thresholds(cls, row: Mapping[str, Any]) -> "MachineConfig":
        """The active `trips.engine_thresholds` row. Every setting must be in it, so a renamed column fails loudly
        instead of running on a default; columns for later stages are ignored."""
        values: dict[str, Any] = {}
        for f in fields(cls):
            if f.name in cls.seeded:
                continue
            v = row[f.name]
            values[f.name] = None if v is None else (int if f.type in (int, int | None) else float)(v)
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


@dataclass(slots=True)
class Stay:
    """The fixes read in a terminus since the open trip entered it, oldest first, back to the oldest one a stay could
    still be measured from."""

    fixes: list[tuple[datetime, float, float]] = field(default_factory=list)

    def shown(self, p: Position, within_m: float, for_s: float, queue_ratio: float = 0.0) -> bool:
        """Takes in `p`. True once `p` and the fixes just before it, each within `within_m` of `p`, span at least
        `for_s`: one fix farther away than that starts the stay again after it. A fix after a silence counts the
        silence, so a tracker that wakes where it fell quiet has stayed there all along. With a `queue_ratio`, also
        true once the fixes held span `for_s` and the way along them is that many times the straight line between
        their ends: a vehicle that crept up a queue a few metres at a time stayed, one that crawled through did not."""
        fixes = self.fixes
        fixes.append((p.time, p.lat, p.lon))
        if self.still_for(within_m) >= for_s or self._queued(for_s, queue_ratio):
            return True
        oldest_needed = max((i for i, f in enumerate(fixes) if (p.time - f[0]).total_seconds() >= for_s), default=0)
        del fixes[: max(oldest_needed, len(fixes) - MAX_STAY_FIXES)]
        return False

    def still_for(self, within_m: float) -> float:
        """How long the newest fix and the fixes just before it, each within `within_m` of it, span."""
        fixes = self.fixes
        _, lat, lon = fixes[-1]
        first = len(fixes) - 1
        while first > 0 and distance_m(fixes[first - 1][1], fixes[first - 1][2], lat, lon) <= within_m:
            first -= 1
        return (fixes[-1][0] - fixes[first][0]).total_seconds()

    def _queued(self, for_s: float, ratio: float) -> bool:
        fixes = self.fixes
        (start, lat0, lon0), (end, lat1, lon1) = fixes[0], fixes[-1]
        if ratio <= 0 or (end - start).total_seconds() < for_s:
            return False
        way = sum(distance_m(a[1], a[2], b[1], b[2]) for a, b in itertools.pairwise(fixes))
        return way > 0 and way >= ratio * distance_m(lat0, lon0, lat1, lon1)

    def to_state(self) -> list[list[Any]]:
        return [[iso(t), lat, lon] for t, lat, lon in self.fixes]

    @classmethod
    def from_state(cls, s: list[list[Any]]) -> "Stay":
        if not isinstance(s, list) or len(s) > MAX_STAY_FIXES:
            raise ValueError("stay_invalid")
        return cls([(parse_time(t), float(lat), float(lon)) for t, lat, lon in s])


@dataclass(frozen=True, slots=True)
class Arrival:
    """What entering terminus `zone` makes of the open trip: the trip it closes, or under version 3 the noise run it
    ends, and neither when the trip had not yet lasted a moment."""

    zone: Zone
    closed: Closed | None = None
    excursion: dict[str, Any] | None = None

    def to_state(self) -> dict[str, Any]:
        closed = self.closed
        return {
            "zone": _zone_state(self.zone),
            "closed": None if closed is None else {"trip": closed.trip, "event": closed.event},
            "excursion": self.excursion,
        }

    @classmethod
    def from_state(cls, s: dict[str, Any]) -> "Arrival":
        zone, closed, excursion = _zone(s["zone"]), s["closed"], s["excursion"]
        if zone is None or (closed is not None and excursion is not None):
            raise ValueError("pending_invalid")
        return cls(
            zone,
            None if closed is None else Closed(dict(closed["trip"]), dict(closed["event"])),
            None if excursion is None else dict(excursion),
        )


@dataclass(slots=True)
class PendingArrival:
    """An entry into a terminus that becomes an arrival once the vehicle stays there. The arrival was worked out at the
    entry, so confirming it closes the trip at the entry with the trip's figures then. `closed` is in
    `trips.engine_apply`'s shapes, which is how `trips.job_close_stale_trips` closes it when the tracker never reports
    again. `entry` is how the trip entered, None in a state saved before a turn for home counted, which then passes
    through as it did. `stopped` is whether the vehicle stood in a stage that lets a trip turn for home near it, and
    `left` where it then left, while the trip is watched for that turn."""

    arrival: Arrival
    stay: Stay = field(default_factory=Stay)
    entry: Change | None = None
    stopped: bool = False
    left: Change | None = None

    def stayed(self, p: Position, config: MachineConfig) -> bool:
        """Takes in `p` while the vehicle is in the terminus: True once it has stayed there."""
        zone = self.arrival.zone
        if self.stay.shown(p, config.arrive_stay_m, config.stay_at(zone), config.queue_ratio_at(zone)):
            return True
        if config.turn_at(zone) > 0 and self.stay.still_for(config.arrive_stay_m) >= config.arrive_min_stay_s:
            self.stopped = True
        return False

    def watch(self, left: Change, config: MachineConfig) -> bool:
        """The vehicle left onto the road at `left` without staying or turning for home. True when it stood in a stage
        that lets it turn for home near it, which the trip is then watched for."""
        if not self.stopped or left.zone is not None or config.turn_at(self.arrival.zone) <= 0:
            return False
        self.left = left
        return True

    def turned_near(self, trip: OpenTrip, here: Position, config: MachineConfig) -> bool | None:
        """While watched: True when the trip turned for home, `here` at least `arrive_stay_m` nearer its origin than
        its farthest point and that point within the stage's turn distance of it; None once the vehicle is farther
        than that from the stage, when it drove on; else False."""
        zone, far = self.arrival.zone, trip.far
        within_m = config.turn_at(zone)
        if distance_m(far.lat, far.lon, zone.lat, zone.lon) <= within_m and trip.turned_back(
            here.lat, here.lon, config.arrive_stay_m
        ):
            return True
        return None if distance_m(here.lat, here.lon, zone.lat, zone.lon) > within_m else False

    def turned_for_home(self, trip: OpenTrip, left: Change, here: Position, margin_m: float) -> bool:
        """The vehicle left at `left` and is now at `here`. Its run turned for home in the terminus when the farthest
        `trip` got from its origin was reached inside it, between the entry and `left`, at least `margin_m` farther
        than where it entered, and `here` is at least `margin_m` nearer the origin than that. Both margins are the
        stay's allowance for GPS jitter, so a vehicle that runs along the edge of the circle and steps out of it on
        the home side has not turned there."""
        entry, far = self.entry, trip.far
        if entry is None or not entry.time <= far.time <= left.time:
            return False
        went_in = far.m - trip.from_origin(entry.lat, entry.lon) >= margin_m
        return went_in and trip.turned_back(here.lat, here.lon, margin_m)

    def to_state(self) -> dict[str, Any]:
        state = self.arrival.to_state() | {
            "stay": self.stay.to_state(),
            "entry": None if self.entry is None else _change_state(self.entry),
        }
        if self.stopped:
            state["stopped"] = True
        if self.left is not None:
            state["left"] = _change_state(self.left)
        return state

    @classmethod
    def from_state(cls, s: dict[str, Any]) -> "PendingArrival":
        entry, left = s.get("entry"), s.get("left")
        return cls(
            Arrival.from_state(s),
            Stay.from_state(s["stay"]),
            None if entry is None else _change(entry),
            bool(s.get("stopped", False)),
            None if left is None else _change(left),
        )


@dataclass(slots=True)
class NightRun:
    """A run out of `zone`, where the vehicle parked overnight, which is no trip until it enters a terminus: `trip` as
    it would be from there, and `exit`, where and when it moved off the park."""

    zone: Zone
    exit: Change
    trip: OpenTrip

    @classmethod
    def leave(cls, zone: Zone, last: Position, here: Position, max_gap_s: float, zone_set_version: int) -> "NightRun":
        """The vehicle stood at `last` and is now at `here`. It moved off halfway between the two, or, when the
        tracker was silent in between, at `here`, as the time it was last parked is not when it left."""
        gap = here.time - last.time
        at = last.time + gap / 2 if gap.total_seconds() <= max_gap_s else here.time
        exit_ = Change(None, at, last.can_odometer_m, last.lat, last.lon)
        trip = OpenTrip.depart(at, zone.name, (zone.lat, zone.lon), (last.lat, last.lon), zone_set_version)
        trip.advance(here.time, here.lat, here.lon, here.speed, distance_m(last.lat, last.lon, here.lat, here.lon))
        return cls(zone, exit_, trip)

    def to_state(self) -> dict[str, Any]:
        return {"zone": _zone_state(self.zone), "exit": _change_state(self.exit), "trip": self.trip.to_state()}

    @classmethod
    def from_state(cls, s: dict[str, Any]) -> "NightRun":
        zone = _zone(s["zone"])
        if zone is None:
            raise ValueError("night_invalid")
        return cls(zone, _change(s["exit"]), OpenTrip.from_state(s["trip"]))


class TripMachine:
    schema: ClassVar[int] = STATE_SCHEMA_BEFORE_STAY
    """The state shape this machine writes and reads. A version that holds more than version 2 gives itself its own
    number, so switching a tenant's engine starts the machine fresh instead of reading a state it misreads."""
    stay_schema: ClassVar[int] = STATE_SCHEMA
    """The same shape with an arrival waiting on its stay, numbered apart from every other version's shapes."""
    waits_in: ClassVar[frozenset[State]] = frozenset({State.EN_ROUTE})
    """The states an arrival may wait on its stay in."""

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
        self.pending: PendingArrival | None = None
        self.park: tuple[datetime, float, float] | None = None
        """Since when, and where, the fixes have stayed within `PARK_STAY_M`, kept only while a rule reads it
        (`_keeps_park`). Positions decide it, never speed, so one fix with a speed blip does not move when the vehicle
        parked, and a silence between two fixes at the same place is time parked there."""
        self.night: NightRun | None = None
        self.night_park: Zone | None = None
        """The zone of the vehicle's last overnight park, kept only while `night_arrival` is on."""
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
        moved = last is not None and (moving or self._moving(last))
        segment = distance_m(last.lat, last.lon, p.lat, p.lon) if moved and last else 0.0
        if self.trip:
            self.trip.advance(p.time, p.lat, p.lon, p.speed, segment)
            self._pass_checkpoints(p, zones)
        elif self.night is not None:
            self.night.trip.advance(p.time, p.lat, p.lon, p.speed, segment)
        self._stand(p, zones)
        here = zones.locate(p.lat, p.lon)
        terminus = self._settled(here, zones)
        if self.state is State.AT_TERMINUS and not moving:
            terminus = self.zone
        change = self.tracker.see(p, terminus)
        if self.state is State.UNKNOWN:
            self._unknown(p, change, zones)
        elif self.state is State.AT_TERMINUS:
            if change:
                self._move_on(p, change, zones)
        elif self.state is State.CANDIDATE:
            self._candidate(p, change, zones)
        else:
            self._en_route(p, here, terminus, change, zones)

    def _unknown(self, p: Position, change: Change | None, zones: ZoneSet) -> None:
        """Outside every terminus with no trip, the vehicle is at the terminus it enters. A run out of an overnight park
        that enters one having gone `overnight_start_m`, within the fallback of moving off, was a trip from the park."""
        night, c = self.night, self.config
        if night is not None and (p.time - night.exit.time).total_seconds() > c.timeout_fallback_s:
            self.night = night = None
        if not (change and change.zone):
            return
        self.night = None
        if night is None or night.trip.distance_m < c.overnight_start_m:
            self._arrive_at(change.zone)
            return
        self.trip, self.exit, self.zone, self.progress = night.trip, night.exit, night.zone, Progress()
        self._trip.confirmed = True
        self.state = State.EN_ROUTE
        self._reach(p, change, change.zone, zones)

    def _move_on(self, p: Position, change: Change, zones: ZoneSet) -> None:
        """The vehicle at its terminus changes zone at `change`: onto the road it departs, into another terminus it is
        there."""
        self._leave(change, p, zones) if change.zone is None else self._arrive_at(change.zone)

    def _en_route(
        self, p: Position, here: Zone | None, terminus: Zone | None, change: Change | None, zones: ZoneSet
    ) -> None:
        """While an arrival waits on its stay, the stay alone is judged until the vehicle leaves, and then whether it
        turned for home, there or, after standing in a stage, near it: the trip times out only once the vehicle has
        passed through."""
        c = self.config
        if self.pending is not None:
            if self.pending.left is not None:
                if self._watched(p, change, zones):
                    return
            elif change is None:
                if self.pending.stayed(p, c):
                    self._confirm()
                return
            elif self.pending.turned_for_home(self._trip, change, p, c.arrive_stay_m):
                self._confirm()
                self._move_on(p, change, zones)
                return
            elif self.pending.watch(change, c):
                return
            else:
                self._pass(change)
        if change and change.zone:
            self._reach(p, change, change.zone, zones)
        elif self._outlived(p):
            self._time_out(p)
        elif self._turned_near_terminus(p, zones):
            return
        elif here and terminus is None:
            self._trip.pass_zone(here.name)

    def _time_out(self, p: Position) -> None:
        """A trip that outlives the fallback ends where the fix that showed it was, or at the overnight park it stands
        parked in."""
        home = self._home_closing(p, asleep=False)
        if home is None:
            self._close(CloseReason.TIMEOUT, p.time, None, p.can_odometer_m, (p.lat, p.lon))
        else:
            self._record_close(home)
        self.state = State.UNKNOWN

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
        pending = {} if self.pending is None else {"pending": self.pending.to_state()}
        return (
            pending
            | {
                "schema": self.schema if self.pending is None else self.stay_schema,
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
            | self._park_state()
        )

    def _park_state(self) -> dict[str, Any]:
        """Each part written only while it is kept, so a state with the overnight rules off is the one written before
        they existed."""
        state: dict[str, Any] = {}
        if self._keeps_park():
            state["park"] = None if self.park is None else [iso(self.park[0]), self.park[1], self.park[2]]
        if self.night is not None:
            state["night"] = self.night.to_state()
        if self.night_park is not None:
            state["night_park"] = _zone_state(self.night_park)
        return state

    @classmethod
    def from_state(
        cls, state: dict[str, Any] | None, config: MachineConfig, cursor: tuple[datetime, int] | None = None
    ) -> "TripMachine":
        """A state this machine cannot read starts it fresh, with `reset` naming why. It never raises, because a
        state that fails once fails every batch; `trips.engine_apply` closes the abandoned live trip as stale."""
        machine = cls(config, cursor)
        if not state:
            return machine
        if state.get("schema") not in (cls.schema, cls.stay_schema):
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
        park, night = s.get("park"), s.get("night")
        self.park = None if park is None else (parse_time(park[0]), float(park[1]), float(park[2]))
        self.night = None if night is None else NightRun.from_state(night)
        self.night_park = _zone(s.get("night_park"))
        if self.night is not None and self.state is not State.UNKNOWN:
            raise ValueError("night_invalid")
        if s["schema"] == self.stay_schema:
            self.pending = PendingArrival.from_state(s["pending"])
            if self.state not in self.waits_in:
                raise ValueError("pending_invalid")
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
        t = self.trip or (self.night.trip if self.night else None)
        if since and t and since >= t.started_at and (p.time - since).total_seconds() >= self.config.stop_min_s:
            t.count_stop()

    def _keeps_park(self) -> bool:
        """Whether a rule reads `park`, so it is kept."""
        return self.config.overnight_park_s > 0

    def _stand(self, p: Position, zones: ZoneSet) -> None:
        """`p` farther than `PARK_STAY_M` from where the fixes have stood starts a new stand there, and ends the one
        before."""
        park, last = self.park, self.fixes.previous
        if not self._keeps_park() or (park and distance_m(park[1], park[2], p.lat, p.lon) <= PARK_STAY_M):
            return
        self.park = (p.time, p.lat, p.lon)
        if park is not None and last is not None:
            self._stood(park, last, p, zones)

    def _stood(self, park: tuple[datetime, float, float], last: Position, p: Position, zones: ZoneSet) -> None:
        """The vehicle stood at `park` up to `last` and has moved off to `p`. A stand of `overnight_park_s` inside a
        zone that is not a terminus was an overnight park there, and with no trip open the run off it is watched for
        reaching a terminus."""
        c, since = self.config, park[0]
        if c.overnight_park_s <= 0 or (last.time - since).total_seconds() < c.overnight_park_s:
            return
        zone = zones.locate(park[1], park[2])
        if zone is None or zone.service or zones.is_terminus(zone.name):
            return
        if c.night_arrival:
            self.night_park = zone
        if c.overnight_start_m > 0 and self.state is State.UNKNOWN:
            self.night = NightRun.leave(zone, last, p, c.max_gap_s, zones.version)

    def _home_closing(self, p: Position, asleep: bool) -> Closed | None:
        """The open trip closed as arrived at the zone of the last overnight park when it parked there after it
        started: parked once the fixes have stood within `PARK_STAY_M` for `PARK_MIN_S` up to `p`, or at all when the
        tracker fell silent after `p`. None when `night_arrival` is off or the trip did not end so."""
        home, park, trip = self.night_park, self.park, self.trip
        if not self.config.night_arrival or home is None or park is None or trip is None:
            return None
        since, lat, lon = park
        if since <= trip.started_at or distance_m(home.lat, home.lon, lat, lon) > home.radius_m:
            return None
        if not asleep and (p.time - since).total_seconds() < PARK_MIN_S:
            return None
        return self._closing(CloseReason.ARRIVED, since, home, p.can_odometer_m, (lat, lon))

    def _lose_track(self, last: Position) -> None:
        """A tracker that fell silent while its arrival waited on a stay was still in the terminus as far as the zone
        debounce knows, one fix outside being a stray until another agrees, so it stayed there: that is how a tracker
        that sleeps on parking behaves, and `trips.job_close_stale_trips` takes the same view when it never reports
        again, so the two never disagree about a trip."""
        if self.pending is not None:
            self._confirm()
        if self.state is State.EN_ROUTE:
            home = self._home_closing(last, asleep=True)
            if home is None:
                self._close(CloseReason.GAP, last.time, None, last.can_odometer_m, (last.lat, last.lon))
            else:
                self._record_close(home)
            self.state = State.UNKNOWN
        elif self.state is State.CANDIDATE:
            self._excursion(None)
            self.state = State.UNKNOWN
        self.night = None
        self.still_since = None
        self.tracker.forget_last()

    def _arrive_at(self, zone: Zone) -> None:
        self.state, self.zone = State.AT_TERMINUS, zone

    def _leave(self, change: Change, p: Position, zones: ZoneSet, covered_m: float | None = None) -> None:
        """The candidate starts at the change, so the way from its first ping to this one counts: `covered_m` when
        the road driven is known, else the straight line."""
        z = self.zone
        assert z is not None
        way = distance_m(change.lat, change.lon, p.lat, p.lon) if covered_m is None else covered_m
        self.trip = OpenTrip.depart(change.time, z.name, (z.lat, z.lon), (change.lat, change.lon), zones.version)
        self.trip.advance(p.time, p.lat, p.lon, p.speed, way)
        self.exit, self.state, self.progress = change, State.CANDIDATE, Progress()
        self._pass_checkpoints(p, zones)

    def _pass_checkpoints(self, p: Position, zones: ZoneSet) -> None:
        routes = zones.routes_from(self._trip.start_zone)
        self.progress.see(routes, p.lat, p.lon, p.time, self.config.checkpoint_radius_m, self._line_to(p))

    def _line_to(self, p: Position) -> Line | None:
        """The run to `p` from the fix read before it, when the open trip drove it and the two are close enough in
        time for the straight line between them to stand for the road."""
        before, within_s = self.fixes.previous, self.config.checkpoint_line_s
        if before is None or within_s <= 0 or before.time < self._trip.started_at:
            return None
        if (p.time - before.time).total_seconds() > within_s:
            return None
        return Line(before.lat, before.lon, before.time, p.lat, p.lon, p.time)

    def _candidate(self, p: Position, change: Change | None, zones: ZoneSet) -> None:
        """Only a route's first checkpoint confirms: a vehicle that passes it is on a run its origin is known for. With
        `late_arrival_m` on, one whose window ran out goes on as late: entering another terminus far enough from its
        origin makes it a trip there, and anything else it does ends it as the noise it was when the window ran out."""
        late = self._late(p.time)
        if change and change.zone:
            if late and self._arrives_late(change.zone):
                self._trip.confirmed = True
                self.state = State.EN_ROUTE
                self._reach(p, change, change.zone, zones)
                return
            if late:
                self._excursion(None)
            else:
                self._excursion(change.time, self._excursion_kind(change.zone))
            self._arrive_at(change.zone)
            return
        if late:
            if (p.time - self._window_opened()).total_seconds() > self.config.timeout_fallback_s:
                self._excursion(None)
                self.state = State.UNKNOWN
            return
        if self._window_over(p.time):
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

    def _window_opened(self) -> datetime:
        """When the candidate's first checkpoint window began: as it left its terminus."""
        assert self.exit is not None
        return self.exit.time

    def _window_over(self, at: datetime) -> bool:
        """The candidate's first checkpoint window has run out by `at`."""
        return (at - self._window_opened()).total_seconds() > self.config.first_checkpoint_window_s

    def _late(self, at: datetime) -> bool:
        """The candidate's window has run out by `at` and `late_arrival_m` keeps it going."""
        return self.config.late_arrival_m > 0 and self._window_over(at)

    def _arrives_late(self, zone: Zone) -> bool:
        """A late candidate entering `zone` arrived there: a terminus other than its origin, far enough along."""
        trip = self._trip
        return zone.name != trip.start_zone and not zone.service and trip.distance_m >= self.config.late_arrival_m

    def _reach(self, p: Position, change: Change, zone: Zone, zones: ZoneSet) -> None:
        """The open trip enters terminus `zone` at `p`, the fix that settled the entry. It arrives at once, or, when a
        stay is asked for, waits for one, measured from `p`."""
        arrival = self._arrival(change, zone, zones)
        if self.config.stay_at(zone) > 0:
            self.pending = PendingArrival(arrival, Stay([(p.time, p.lat, p.lon)]), change)
        else:
            self._settle(arrival)

    def _arrival(self, change: Change, zone: Zone, zones: ZoneSet) -> Arrival:
        """What entering terminus `zone` makes of the open trip, worked out without changing it. The routes from its
        origin that end there judge an arrival; with none learned from its origin, or at a terminus the routes cannot
        judge, any other terminus is an arrival, as before routes were learned. A route that winds beyond
        `route_span_ratio` still names where it ends but does not judge."""
        origin = self._trip.start_zone
        routes = zones.routes_from(origin)
        ending = tuple(r for r in routes if r.destination == zone.name)
        if zone.name == origin:
            reason = CloseReason.RETURNED_TO_ORIGIN
        elif routes and not ending and zones.routes_judge(zone.name):
            reason = CloseReason.OFF_ROUTE_END
        else:
            reason = CloseReason.ARRIVED
        judged_by = zones.straight(ending, self.config.route_span_ratio)
        return Arrival(zone, closed=self._closing(reason, change.time, zone, change.odometer_m, judged_by=judged_by))

    def _settle(self, arrival: Arrival) -> None:
        if arrival.excursion is not None:
            self._record_excursion(arrival.excursion)
            self._drop_trip()
        else:
            self._record_close(arrival.closed)
        self._arrive_at(arrival.zone)

    def _watched(self, p: Position, change: Change | None, zones: ZoneSet) -> bool:
        """The vehicle left a stage it stood in and the trip is watched for a turn for home near it: one ends the trip
        there and the vehicle departs from where it left. Driving on past the turn distance, or into another zone, or
        outliving the fallback, passes the stage, and `p` is then taken as any other, which this returns False for."""
        pending = self.pending
        assert pending is not None and pending.left is not None
        left = pending.left
        turned = None if change is not None or self._outlived(p) else self._turn_seen(pending, p, zones)
        if turned:
            self._confirm(self._turned_at(pending))
            self._move_on(p, left, zones)
            return True
        if turned is False:
            return True
        self._pass(left)
        return False

    def _turn_seen(self, pending: PendingArrival, p: Position, zones: ZoneSet) -> bool | None:
        """Whether the watched trip turned for home at `p`: True, False while it still may, None once it drove on past
        the turn distance."""
        return pending.turned_near(self._trip, p, self.config)

    def _turned_near_terminus(self, p: Position, zones: ZoneSet) -> bool:
        """With `turn_reach_m` set, a trip that turned for home by `stage_turn_m` at `p`, its farthest point outside any
        terminus but within `turn_reach_m` of one other than its origin, arrived there when it got farthest: the run up
        to then ends as an arrival, and the vehicle departs from there with the way it has come back since."""
        c, trip = self.config, self._trip
        if c.turn_reach_m <= 0 or c.stage_turn_m <= 0 or not trip.turned_back(p.lat, p.lon, c.stage_turn_m):
            return False
        far = trip.far
        zone = zones.terminus_near(far.lat, far.lon, c.turn_reach_m, besides=trip.start_zone)
        if zone is None:
            return False
        back_m = trip.distance_m - far.distance_m
        self.trip = trip.at_far()
        self._settle(self._arrival(Change(zone, far.time, None, far.lat, far.lon), zone, zones))
        self._leave(Change(None, far.time, None, far.lat, far.lon), p, zones, back_m)
        self._trip.confirmed = True
        self.state = State.EN_ROUTE
        return True

    def _outlived(self, p: Position) -> bool:
        """The open trip has run past the fallback by `p`."""
        return (p.time - self._trip.started_at).total_seconds() > self.config.timeout_fallback_s

    def _turned_at(self, pending: PendingArrival) -> Arrival:
        """The arrival a turn for home near a stage the vehicle stood in ends the trip with: the one its entry made."""
        return pending.arrival

    def _confirm(self, arrival: Arrival | None = None) -> None:
        pending, self.pending = self.pending, None
        assert pending is not None
        self._settle(pending.arrival if arrival is None else arrival)

    def _pass(self, change: Change) -> None:
        """The vehicle left the terminus at `change` without staying or turning for home: it passed through, and the
        trip goes on as it is now."""
        pending, self.pending = self.pending, None
        assert pending is not None
        self._trip.pass_zone(pending.arrival.zone.name)

    def _excursion(self, returned_at: datetime | None, kind: str | None = None) -> None:
        self._record_excursion(self._excursion_record(returned_at, kind))
        self._drop_trip()

    def _excursion_record(self, returned_at: datetime | None, kind: str | None = None) -> dict[str, Any]:
        exit_, t = self.exit, self._trip
        assert exit_ is not None
        return {
            "zone": t.start_zone,
            "exited_at": iso(exit_.time),
            "returned_at": None if returned_at is None else iso(returned_at),
            "distance_m": round(t.distance_m),
            "kind": kind or self._excursion_kind(None),
            "loops": 1,
        }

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
    ) -> None:
        self._record_close(self._closing(reason, at, zone, odometer_m, end))

    def _record_close(self, closed: Closed | None) -> None:
        self._drop_trip()
        if closed is not None:
            self.closed.append(closed)

    def _closing(
        self,
        reason: CloseReason,
        at: datetime,
        zone: Zone | None,
        odometer_m: int | None,
        end: tuple[float, float] | None = None,
        judged_by: Sequence[Route] = (),
    ) -> Closed | None:
        """The open trip closed now, worked out without changing it; None when it had not yet lasted a moment. An
        arrival with `judged_by`, the routes ending where it arrived, is Partial when its checkpoints fall short, and
        records how many it passed, each checkpoint of the route as judged, and the passages as checkpoint events."""
        t, departure, progress = replace(self._trip, via=list(self._trip.via)), self._departure(), self.progress
        if at <= t.started_at:
            at = t.last_time
        if at <= t.started_at:
            return None
        arrived = reason is CloseReason.ARRIVED
        verdict = (
            progress.judge(
                judged_by,
                at,
                self.config.checkpoint_ratio_completed,
                arrived and self.config.last_checkpoint_on_arrival,
            )
            if judged_by
            else None
        )
        name = zone.name if zone else None
        here = end or ((zone.lat, zone.lon) if zone else (t.far.lat, t.far.lon))
        whole = reason is CloseReason.RETURNED_TO_ORIGIN and 0 < self.config.return_complete_m <= t.distance_m
        detour = bool(verdict and arrived and verdict.route.by_another_road(t.distance_m, self.config.detour_ratio))
        partial = bool(verdict and verdict.reasons) and not detour
        closed = t.close(reason, at, name, here, arrived, partial=partial, whole=whole)
        events = [
            {"type": "departed", "at": closed.trip["started_at"], "zone": t.start_zone},
            *(verdict.events if verdict else ()),
            {"type": "arrived" if arrived else "closed", "at": iso(at), "zone": name},
        ]
        reasons = list(verdict.reasons) if verdict and partial else ([] if arrived or whole else [reason.value])
        extra: dict[str, Any] = {"reasons": reasons, "arrival_odometer_m": odometer_m, "events": events}
        if verdict:
            extra |= {
                "checkpoints_passed": verdict.passed,
                "checkpoints_total": verdict.total,
                "checkpoints": list(verdict.checkpoints),
            }
        return Closed(closed.trip | departure | extra, closed.event)

    def _drop_trip(self) -> None:
        """A pending arrival belongs to the open trip, so it goes with it."""
        self.trip = self.exit = None
        self.progress = Progress()
        self.pending = None

    def _departure(self) -> dict[str, Any]:
        """What a trip sent open or closed carries from its start, and the thresholds version it is made under."""
        return {
            "departure_odometer_m": self.exit.odometer_m if self.exit else None,
            "threshold_version": self.config.version,
        }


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
    machine = TripMachine.from_state(renamed(state, zones), config or MachineConfig(), cursor)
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
