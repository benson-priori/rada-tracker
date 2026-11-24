"""Route learning: the runs a tenant's vehicles repeat between two termini, learned from its arrived version 2 trips
over a rolling window, and the checkpoints the engine judges each run by. Each direction is its own route, and a pair
run on fewer than three operating days is not one yet. The path is the most common driven track: of the newest trips'
tracks, the one with the most others close to it along their whole length. The checkpoints are fixes of that path, or
stage zones beside it, clear of every terminus, farther from the origin terminus than a holding loop ever goes, and in
driving order: the first stop after the origin, the last before the destination, and three to six spread between. That
loop clearance is why a run out of a terminus and back to it can never pass a first checkpoint and be taken for a real
run, however many loops it makes. The worker publishes the plan through
`fleet.zone_routes_auto_publish`, which re-runs the tenant's last 28 days whenever the routes change. So a route already
published keeps its checkpoints while the new path still passes them all in order and most runs still pass each one,
though fewer than a new checkpoint needs, and with them the confidence it was learned with: a week that drove the same
roads sends the routes the database has, and nothing is published."""

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any, NamedTuple, Protocol
from uuid import UUID

from rada.core.geo import EARTH_RADIUS_M, distance_m, on_earth
from rada.core.opday import operating_day
from rada.trips.machine import FixFilter, MachineConfig
from rada.trips.models import LearningTrip
from rada.trips.positions import Position
from rada.trips.routes import CHECKPOINTS

WINDOW = timedelta(days=28)
MIN_DAYS = 3
FULL_DAYS = 7
SAMPLE = 100
POINTS = 50
SAME_PATH_M = 150
CLEAR_M = 100
NEAR_PATH_M = 50
END_REACH_M = 800
SPACING_M = 1500
MIDDLE = (3, 6)
MIN_GAP_M = 200
KEEP_M = 50
SHARED = 0.8
KEEP_SHARED = 0.7
SHARED_M = 100
SHARED_STEP_M = 25
MAX_ROUTES = 100
TRIPS_PAGE = 500
POSITIONS_PAGE = 5000
METRES_PER_DEGREE = math.radians(1) * EARTH_RADIUS_M

type Fix = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Area:
    id: str
    name: str
    lat: float
    lon: float
    radius_m: float
    main: bool


@dataclass(frozen=True, slots=True)
class Published:
    """A route the layout's version already has, between the ids of two of its termini."""

    origin: str
    destination: str
    confidence: float
    checkpoints: tuple[Fix, ...]


class Layout:
    """A published version as the learning reads it: the termini a trip's end names stand for, the stage zones a
    checkpoint may sit on, the ground a checkpoint must stay off, and the routes learned before."""

    __slots__ = ("_by_id", "_published", "_termini", "areas", "version")

    def __init__(self, version: int, areas: Sequence[Area], published: Iterable[Published] = ()):
        self.version = version
        self.areas = tuple(areas)
        self._by_id = {a.id: a for a in self.areas}
        named: dict[str, list[Area]] = {}
        for a in self.areas:
            named.setdefault(_key(a.name), []).append(a)
        self._termini = {k: same[0].id for k, same in named.items() if len(same) == 1 and same[0].main}
        self._published: dict[tuple[str, str], list[Published]] = {}
        for r in published:
            self._published.setdefault((r.origin, r.destination), []).append(r)

    @classmethod
    def from_engine(
        cls, version: int, zones: Sequence[Mapping[str, Any]], routes: Sequence[Mapping[str, Any]]
    ) -> "Layout":
        """The `zones` and `routes` of one `fleet.zone_set_for_engine` row, the zones each with its id."""
        areas = [
            Area(str(z["id"]), str(z["name"]), float(z["lat"]), float(z["lon"]), float(z["radius_m"]), bool(z["main"]))
            for z in zones
        ]
        published = [
            Published(
                str(r["origin"]),
                str(r["destination"]),
                float(r["confidence"]),
                tuple((float(c["lat"]), float(c["lon"])) for c in r["checkpoints"]),
            )
            for r in routes
        ]
        return cls(version, areas, published)

    def published(self, origin: str, destination: str) -> tuple[Published, ...]:
        return tuple(self._published.get((origin, destination), ()))

    def ends(self, origin: str | None, destination: str | None) -> tuple[str, str] | None:
        """The ids of the two termini a trip ran between, when each name is that of exactly one zone of the layout, of
        any kind, and that zone is a terminus, and the two differ. Names compare trimmed of spaces and in lower case,
        as `fleet.zone_route_end` compares them."""
        o = self._termini.get(_key(origin)) if origin else None
        d = self._termini.get(_key(destination)) if destination else None
        return (o, d) if o and d and o != d else None

    def area(self, id: str) -> Area:
        return self._by_id[id]

    @property
    def stops(self) -> tuple[Area, ...]:
        return tuple(a for a in self.areas if not a.main)

    def clear(self, lat: float, lon: float, margin_m: float) -> bool:
        """More than `margin_m` beyond the edge of every terminus."""
        return all(distance_m(a.lat, a.lon, lat, lon) > a.radius_m + margin_m for a in self.areas if a.main)


def _key(name: str) -> str:
    return name.strip(" ").lower()


def _beyond_loops(origin: Area, lat: float, lon: float, loop_max_m: float) -> bool:
    """Farther from the origin terminus than a holding loop ever goes. A loop is a run back to its origin that never
    went farther than `loop_max_m` from it, so no loop, however many times it is driven, reaches such a point. A
    radius of zero is an engine that records no loops, version 2's seed: it refuses nothing, so such a tenant learns
    the checkpoints it learns today and no published route of its moves."""
    return loop_max_m <= 0 or distance_m(origin.lat, origin.lon, lat, lon) > loop_max_m


@dataclass(frozen=True, slots=True)
class Run:
    """The trips from one terminus to another, newest first."""

    origin: str
    destination: str
    trips: tuple[LearningTrip, ...]

    @property
    def days(self) -> int:
        return len({operating_day(t.started_at) for t in self.trips})

    @property
    def vehicles(self) -> int:
        return len({t.vehicle_id for t in self.trips})

    @property
    def sample(self) -> tuple[LearningTrip, ...]:
        """The trips whose tracks are read; the counts are over them all."""
        return self.trips[:SAMPLE]


def runs(layout: Layout, trips: Iterable[LearningTrip]) -> list[Run]:
    """The runs on at least `MIN_DAYS` operating days, by ends. A trip whose ends are not two termini of the layout is
    left out."""
    by_ends: dict[tuple[str, str], list[LearningTrip]] = {}
    for t in trips:
        ends = layout.ends(t.start_zone, t.end_zone)
        if ends is not None:
            by_ends.setdefault(ends, []).append(t)
    found = (
        Run(o, d, tuple(sorted(ts, key=lambda t: (t.started_at, str(t.id)), reverse=True)))
        for (o, d), ts in sorted(by_ends.items())
    )
    return [r for r in found if r.days >= MIN_DAYS]


def fixes(positions: Iterable[Position], config: MachineConfig) -> tuple[Fix, ...]:
    """The fixes of a trip's positions the engine reads, in time order, by the engine's own `FixFilter`."""
    read = FixFilter(config)
    return tuple((p.lat, p.lon) for p in sorted(positions, key=lambda p: (p.time, p.seq)) if read.accept(p))


class _Path:
    """A track on a plane in metres around a reference point, with the distance driven to each fix."""

    __slots__ = ("_across", "_ref", "fixes", "s", "xy")

    def __init__(self, fixes: Sequence[Fix], ref: Fix):
        self._ref = ref
        self._across = METRES_PER_DEGREE * math.cos(math.radians(ref[0]))
        self.fixes = fixes
        self.xy = [self.point(f) for f in fixes]
        self.s = [0.0]
        for (x0, y0), (x1, y1) in pairwise(self.xy):
            self.s.append(self.s[-1] + math.hypot(x1 - x0, y1 - y0))

    def point(self, at: Fix) -> tuple[float, float]:
        return (at[1] - self._ref[1]) * self._across, (at[0] - self._ref[0]) * METRES_PER_DEGREE

    @property
    def length(self) -> float:
        return self.s[-1]

    def first_within(self, at: Fix, radius_m: float) -> float | None:
        """The distance driven to the point nearest `at` on the first stretch of the path within `radius_m` of it;
        None when the path never comes that close."""
        x, y = self.point(at)
        for j, ((x0, y0), (x1, y1)) in enumerate(pairwise(self.xy)):
            dx, dy = x1 - x0, y1 - y0
            seg = math.hypot(dx, dy)
            f = min(1.0, max(0.0, ((x - x0) * dx + (y - y0) * dy) / seg**2)) if seg else 0.0
            if math.hypot(x - x0 - f * dx, y - y0 - f * dy) <= radius_m:
                return self.s[j] + f * seg
        return None

    def resampled(self, n: int) -> list[tuple[float, float]]:
        """`n` points at even fractions of the distance driven, both ends included."""
        out, j = [], 0
        for i in range(n):
            target = self.length * i / (n - 1)
            while j < len(self.s) - 2 and self.s[j + 1] < target:
                j += 1
            seg = self.s[j + 1] - self.s[j]
            f = min(1.0, max(0.0, (target - self.s[j]) / seg)) if seg else 0.0
            (x0, y0), (x1, y1) = self.xy[j], self.xy[j + 1]
            out.append((x0 + f * (x1 - x0), y0 + f * (y1 - y0)))
        return out


def _apart(a: Sequence[tuple[float, float]], b: Sequence[tuple[float, float]]) -> float:
    return sum(math.hypot(ax - bx, ay - by) for (ax, ay), (bx, by) in zip(a, b, strict=True)) / len(a)


def _most_common(paths: Sequence[tuple[str, _Path]]) -> tuple[int, int]:
    """The path with the most others within `SAME_PATH_M` of it on average along their length, then the one nearest
    all the others, then the lower trip id; and how many paths run its way, itself included."""
    points = [p.resampled(POINTS) for _, p in paths]
    n = len(points)
    apart = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            apart[i][j] = apart[j][i] = _apart(points[i], points[j])
    support = [sum(1 for d in row if d <= SAME_PATH_M) for row in apart]
    best = min(range(n), key=lambda i: (-support[i], sum(apart[i]), paths[i][0]))
    return best, support[best]


class _Shared:
    """Where nearly all of a run's sampled paths run together: a point holds a new checkpoint when at least `SHARED`
    of them pass within `SHARED_M` of it, and keeps a published one while at least `KEEP_SHARED` still do. With one
    bar, a checkpoint at the edge moved every night that one run more or fewer took its road, and each move re-ran a
    month of trips; a road that four in ten runs leave, as an evening way into town did, still loses its checkpoint.
    Each path is walked every `SHARED_STEP_M` into a grid of `SHARED_M` cells, so a check reads nine cells per path
    instead of every segment. All paths share the origin's plane."""

    __slots__ = ("_grids", "_keep", "_need")

    def __init__(self, paths: Sequence[_Path]):
        self._need = math.ceil(SHARED * len(paths))
        self._keep = math.ceil(KEEP_SHARED * len(paths))
        self._grids = [self._grid(p) for p in paths]

    @staticmethod
    def _grid(path: _Path) -> dict[tuple[int, int], list[tuple[float, float]]]:
        grid: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
        for x, y in path.resampled(max(2, math.ceil(path.length / SHARED_STEP_M) + 1)):
            grid[math.floor(x / SHARED_M), math.floor(y / SHARED_M)].append((x, y))
        return grid

    def holds(self, path: _Path, at: Fix) -> bool:
        return self._near(path, at) >= self._need

    def keeps(self, path: _Path, at: Fix) -> bool:
        return self._near(path, at) >= self._keep

    def _near(self, path: _Path, at: Fix) -> int:
        x, y = path.point(at)
        cx, cy = math.floor(x / SHARED_M), math.floor(y / SHARED_M)
        return sum(
            1
            for grid in self._grids
            if any(
                math.hypot(px - x, py - y) <= SHARED_M
                for dx in (-1, 0, 1)
                for dy in (-1, 0, 1)
                for px, py in grid.get((cx + dx, cy + dy), ())
            )
        )


class _Mark(NamedTuple):
    s: float
    at: Fix


def _checkpoints(
    layout: Layout, path: _Path, origin: Area, loop_max_m: float, shared: _Shared
) -> tuple[Fix, ...] | None:
    """Two to eight points of `path` in driving order, at least `MIN_GAP_M` apart along it where it is long enough, so
    one fix never passes two. Every one is clear of the termini and beyond the origin's loops; the terminus margin
    relaxes where the path keeps too few fixes, the loop clearance never does, since a checkpoint inside it would let a
    holding loop confirm a run. Every one is also where nearly all the run's sampled paths pass, so a road only some
    runs take (an evening way into town) never carries one. A path that leaves fewer than `CHECKPOINTS[0]` such points
    has none, and its run is left unlearned rather than published with a checkpoint a loop could pass."""
    beyond = [
        i
        for i, (lat, lon) in enumerate(path.fixes)
        if _beyond_loops(origin, lat, lon, loop_max_m) and shared.holds(path, (lat, lon))
    ]
    for margin in (CLEAR_M, 0):
        clear = [i for i in beyond if layout.clear(*path.fixes[i], margin)]
        if len(clear) >= CHECKPOINTS[0]:
            break
    else:
        return None
    lo, hi = _Mark(path.s[clear[0]], path.fixes[clear[0]]), _Mark(path.s[clear[-1]], path.fixes[clear[-1]])
    if lo.at == hi.at:
        return None
    stops = []
    for a in layout.stops:
        i = min(clear, key=lambda i: distance_m(a.lat, a.lon, *path.fixes[i]))
        if (
            distance_m(a.lat, a.lon, *path.fixes[i]) <= NEAR_PATH_M
            and layout.clear(a.lat, a.lon, margin)
            and _beyond_loops(origin, a.lat, a.lon, loop_max_m)
        ):
            stops.append(_Mark(path.s[i], (a.lat, a.lon)))
    first = min((m for m in stops if m.s <= lo.s + END_REACH_M), default=lo)
    last = max((m for m in stops if m.s >= hi.s - END_REACH_M and m.s - first.s >= MIN_GAP_M), default=hi)
    if last.s - first.s < MIN_GAP_M:
        first, last = lo, hi
    span = last.s - first.s
    middle_n = min(max(round(span / SPACING_M) - 1, MIDDLE[0]), MIDDLE[1])
    while middle_n and span / (middle_n + 1) < MIN_GAP_M:
        middle_n -= 1
    between = [i for i in clear if first.s < path.s[i] < last.s]
    marks, prev = [first], first.s
    for k in range(1, middle_n + 1):
        target = first.s + span * k / (middle_n + 1)
        i = min(between, key=lambda i: (abs(path.s[i] - target), i), default=None)
        if i is None or path.s[i] - prev < MIN_GAP_M or last.s - path.s[i] < MIN_GAP_M:
            continue
        marks.append(_Mark(path.s[i], path.fixes[i]))
        prev = path.s[i]
    marks.append(last)
    return tuple((round(m.at[0], 6), round(m.at[1], 6)) for m in marks)


def _passes(
    layout: Layout, path: _Path, checkpoints: Sequence[Fix], origin: Area, loop_max_m: float, shared: _Shared
) -> bool:
    """Whether a vehicle on `path` passes each of `checkpoints` within `KEEP_M`, in order, and none lies on a
    terminus or inside the origin's loops or where fewer than `KEEP_SHARED` of the runs pass, so a route published
    before still fits the runs as driven now. A route learned under an older rule, with a checkpoint a loop could pass,
    fails here and is relearned rather than kept."""
    prev = -1.0
    for c in checkpoints:
        keep = layout.clear(*c, 0) and _beyond_loops(origin, *c, loop_max_m) and shared.keeps(path, c)
        s = path.first_within(c, KEEP_M) if keep else None
        if s is None or s <= prev:
            return False
        prev = s
    return True


@dataclass(frozen=True, slots=True)
class LearnedRoute:
    origin: str
    destination: str
    confidence: float
    trips_seen: int
    days_seen: int
    vehicles_seen: int
    checkpoints: tuple[Fix, ...]

    def __post_init__(self) -> None:
        if self.origin == self.destination or not 0 <= self.confidence <= 1:
            raise ValueError("route_invalid")
        if not CHECKPOINTS[0] <= len(self.checkpoints) <= CHECKPOINTS[1]:
            raise ValueError("route_invalid")
        if not all(on_earth(lat, lon) for lat, lon in self.checkpoints):
            raise ValueError("route_invalid")

    def payload(self) -> dict[str, Any]:
        """One route of `p_routes` for `fleet.zone_routes_auto_publish`."""
        return {
            "origin": self.origin,
            "destination": self.destination,
            "confidence": self.confidence,
            "trips_seen": self.trips_seen,
            "days_seen": self.days_seen,
            "vehicles_seen": self.vehicles_seen,
            "checkpoints": [{"lat": lat, "lon": lon} for lat, lon in self.checkpoints],
        }


def learn(layout: Layout, run: Run, tracks: Mapping[UUID, Sequence[Fix]], loop_max_m: float) -> LearnedRoute | None:
    """The run's route from its sampled trips' fixes, with no checkpoint within `loop_max_m` of the origin terminus.
    Its confidence is the share of tracks that follow the path, scaled down while the run has been seen on fewer than
    `FULL_DAYS` days. The first route the layout already has between the same ends whose checkpoints the path passes
    keeps them and its confidence, which so changes only with the checkpoints. One trip more or fewer moves a run of
    ten by a tenth, and the confidence only breaks a tie between two routes from one origin to the same terminus,
    which a plan never has, so following it re-ran a month of trips for a change no verdict reads. None when no track
    has length, or the path never clears the termini, or it leaves too few points beyond the origin's loops."""
    origin = layout.area(run.origin)
    paths = [
        (str(t.id), _Path(tracks[t.id], (origin.lat, origin.lon))) for t in run.sample if len(tracks.get(t.id, ())) >= 2
    ]
    paths = [(trip, p) for trip, p in paths if p.length > 0]
    if not paths:
        return None
    best, support = _most_common(paths)
    path = paths[best][1]
    shared = _Shared([p for _, p in paths])
    confidence = round(support / len(paths) * min(1.0, run.days / FULL_DAYS), 3)
    before = layout.published(run.origin, run.destination)
    if kept := next((r for r in before if _passes(layout, path, r.checkpoints, origin, loop_max_m, shared)), None):
        checkpoints, confidence = kept.checkpoints, kept.confidence
    elif (fresh := _checkpoints(layout, path, origin, loop_max_m, shared)) is not None:
        checkpoints = fresh
    else:
        return None
    return LearnedRoute(run.origin, run.destination, confidence, len(run.trips), run.days, run.vehicles, checkpoints)


@dataclass(frozen=True, slots=True)
class RoutePlan:
    version: int
    routes: tuple[LearnedRoute, ...]
    skipped: int

    def payload(self) -> list[dict[str, Any]]:
        """`p_routes`; it goes with `version`, the zones it was learned from."""
        return [r.payload() for r in self.routes]


def plan(layout: Layout, found: Sequence[Run], tracks: Mapping[UUID, Sequence[Fix]], loop_max_m: float) -> RoutePlan:
    """Every run's route, at most `MAX_ROUTES` (those seen on the most days, then in the most trips), by ends. A run
    with no route counts as skipped, so a pair whose path leaves no checkpoint beyond the origin's loops publishes
    nothing and keeps whatever the database already has."""
    learned = [r for r in (learn(layout, run, tracks, loop_max_m) for run in found) if r is not None]
    kept = sorted(learned, key=lambda r: (-r.days_seen, -r.trips_seen, r.origin, r.destination))[:MAX_ROUTES]
    return RoutePlan(
        layout.version, tuple(sorted(kept, key=lambda r: (r.origin, r.destination))), len(found) - len(kept)
    )


class LearningSide(Protocol):
    async def trips(
        self,
        tenant: UUID,
        from_: datetime,
        to: datetime,
        after_started: datetime | None,
        after_id: UUID | None,
        limit: int,
    ) -> list[LearningTrip]: ...

    async def positions(self, vehicle: UUID, after: datetime, until: datetime, limit: int) -> list[Position]: ...


async def gather(
    side: LearningSide,
    tenant: UUID,
    layout: Layout,
    now: datetime,
    config: MachineConfig,
    window: timedelta = WINDOW,
) -> tuple[list[Run], dict[UUID, tuple[Fix, ...]]]:
    """The tenant's runs over the window before `now`, and the fixes of each run's sampled trips; every read is paged,
    and only sampled trips' positions are read."""
    trips: list[LearningTrip] = []
    after: tuple[datetime | None, UUID | None] = (None, None)
    while True:
        page = await side.trips(tenant, now - window, now, *after, TRIPS_PAGE)
        trips += page
        if len(page) < TRIPS_PAGE:
            break
        after = (page[-1].started_at, page[-1].id)
    found = runs(layout, trips)
    tracks = {}
    for run in found:
        for t in run.sample:
            tracks[t.id] = fixes(await _positions(side, t), config)
    return found, tracks


async def _positions(side: LearningSide, trip: LearningTrip) -> list[Position]:
    """The trip's positions from its start to its end, both included; a page never splits one time."""
    tick = timedelta(microseconds=1)
    after, until, out = trip.started_at - tick, trip.ended_at + tick, []
    while True:
        page = await side.positions(trip.vehicle_id, after, until, POSITIONS_PAGE)
        out += page
        if len(page) < POSITIONS_PAGE:
            return out
        after = page[-1].time
