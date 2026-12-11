"""Learned routes: the runs a tenant's vehicles make between two termini, each with checkpoints in driving order. They
are children of a published zone set, so its version covers them. A trip keeps every route from its origin as a
candidate and records the checkpoints it passes; the terminus it enters settles which route it ran, and the
checkpoints passed in that route's order judge it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from typing import Any

from rada.core.geo import Disc, distance_m, nearest_on_line, on_earth
from rada.trips.trip import iso, parse_time

LOW_CHECKPOINTS = "low_checkpoints"
MISSING_LAST_CHECKPOINT = "missing_last_checkpoint"
CHECKPOINTS = (2, 8)
"""The fewest and most checkpoints a route has, as `fleet.zone_route_checkpoints` and its publish bound them."""


@dataclass(frozen=True, slots=True)
class Checkpoint:
    lat: float
    lon: float

    def __post_init__(self) -> None:
        if not on_earth(self.lat, self.lon):
            raise ValueError("route_invalid")


@dataclass(frozen=True, slots=True)
class Line:
    """The straight run between two fixes read one after the other, which a vehicle is taken to have driven."""

    from_lat: float
    from_lon: float
    since: datetime
    lat: float
    lon: float
    at: datetime


@dataclass(frozen=True, slots=True)
class Route:
    id: str
    origin: str
    destination: str
    checkpoints: tuple[Checkpoint, ...]
    confidence: float

    def __post_init__(self) -> None:
        if not self.id or not self.origin or not self.destination or self.origin == self.destination:
            raise ValueError("route_invalid")
        if not CHECKPOINTS[0] <= len(self.checkpoints) <= CHECKPOINTS[1] or not 0 <= self.confidence <= 1:
            raise ValueError("route_invalid")

    @classmethod
    def from_engine(cls, r: Mapping[str, Any], names: Mapping[str, str]) -> "Route":
        """The row names both ends by zone id; `names` maps each id of the same set to the zone name trips record."""
        return cls(
            str(r["id"]),
            names[str(r["origin"])],
            names[str(r["destination"])],
            tuple(Checkpoint(float(c["lat"]), float(c["lon"])) for c in r["checkpoints"]),
            float(r["confidence"]),
        )

    @property
    def span_m(self) -> float:
        """The length of the route from its first checkpoint to its last, checkpoint to checkpoint."""
        c = self.checkpoints
        return sum(distance_m(a.lat, a.lon, b.lat, b.lon) for a, b in pairwise(c))

    def by_another_road(self, travelled_m: float, detour_ratio: float) -> bool:
        """A run between this route's ends of `travelled_m` is the same trip on another road when it is at least the
        route's span and at most `detour_ratio` times it; 0 takes no other road."""
        return detour_ratio > 0 and self.span_m <= travelled_m <= detour_ratio * self.span_m

    def winds(self, ends_m: float, span_ratio: float) -> bool:
        """This route runs more than `span_ratio` times `ends_m`, the straight line between its ends: it was learned
        from a run that went the long way round, so it cannot judge a run straight between them; 0 lets it judge."""
        return span_ratio > 0 and self.span_m > span_ratio * ends_m

    def near(self, lat: float, lon: float, radius_m: float) -> list[int]:
        """The checkpoints within `radius_m`, in route order."""
        disc = Disc.around(lat, lon, radius_m)
        return [i for i, c in enumerate(self.checkpoints) if disc.holds(c.lat, c.lon)]

    def crossed(self, line: Line, radius_m: float) -> list[tuple[int, datetime]]:
        """The checkpoints `line` passes within `radius_m`, in route order, each with the time it came nearest."""
        got = []
        for i, c in enumerate(self.checkpoints):
            share, m = nearest_on_line(c.lat, c.lon, line.from_lat, line.from_lon, line.lat, line.lon)
            if m <= radius_m:
                got.append((i, line.since + (line.at - line.since) * share))
        return got


def in_order(indices: Sequence[int]) -> tuple[int, ...]:
    """The longest run of checkpoint indices that rises in passing order, so a missed or out-of-order point counts
    against the trip. Of runs equally long, the one passed first is taken: [0, 2, 1, 3] gives (0, 2, 3), so the 1
    passed after the 2 is the one out of order."""
    longest_from = [0] * len(indices)
    for j in reversed(range(len(indices))):
        later = (longest_from[k] for k in range(j + 1, len(indices)) if indices[k] > indices[j])
        longest_from[j] = 1 + max(later, default=0)
    run: list[int] = []
    need = max(longest_from, default=0)
    for j, i in enumerate(indices):
        if need and longest_from[j] == need:
            run.append(i)
            need -= 1
    return tuple(run)


@dataclass(frozen=True, slots=True)
class Verdict:
    route: Route
    reasons: tuple[str, ...]
    events: tuple[dict[str, Any], ...]
    checkpoints: tuple[dict[str, Any], ...]
    """One per checkpoint of the route, in route order, as the trip records it: `lat`, `lon`, `passed_at` (its first
    passage up to the arrival, or None) and `counted` (that passage is in the run that judged the trip)."""

    @property
    def passed(self) -> int:
        return sum(c["counted"] for c in self.checkpoints)

    @property
    def total(self) -> int:
        return len(self.checkpoints)


@dataclass(slots=True)
class Progress:
    """The first passage of each checkpoint of the candidate routes, keyed by its position. A publish gives every route
    a new id but carries its checkpoints unchanged, so a trip open across one keeps what it passed; a route relearned
    at new positions starts with none of the moved ones passed."""

    passed: dict[Checkpoint, datetime] = field(default_factory=dict)

    def see(
        self, routes: Sequence[Route], lat: float, lon: float, at: datetime, radius_m: float, line: Line | None = None
    ) -> None:
        """A checkpoint within `radius_m` of the fix is passed at its time. With `line`, the run from the fix before,
        one the run passes within `radius_m` is passed too, when the run came nearest it, so fixes that fall either
        side of a checkpoint still pass it."""
        for r in routes:
            for i in r.near(lat, lon, radius_m):
                self.passed.setdefault(r.checkpoints[i], at)
            for i, t in r.crossed(line, radius_m) if line else ():
                self.passed.setdefault(r.checkpoints[i], t)

    @property
    def empty(self) -> bool:
        return not self.passed

    def reached_first(self, routes: Sequence[Route]) -> bool:
        return any(r.checkpoints[0] in self.passed for r in routes)

    def judge(
        self, routes: Sequence[Route], until: datetime, ratio_completed: float, last_on_arrival: bool = False
    ) -> Verdict:
        """The route among `routes` (one destination's) with the most checkpoints passed in order, then the more
        confident, then the lower id; only passages up to `until`, the arrival, count, and only of checkpoints the
        route has, so the count passed never exceeds its total. Each checkpoint of the route is marked passed or not
        and counted or not, so a map of the marks always agrees with the count. With `last_on_arrival`, `until` is an
        arrival at the routes' end, which passes a last checkpoint nothing else did, so a trip that came in to the stage
        by another road than the route's is judged on the rest of its run."""

        def passages(r: Route) -> list[tuple[int, datetime]]:
            """In passing order: the fixes read have strictly rising times, so a tie is one fix, in route order."""
            got = [(i, t) for i, c in enumerate(r.checkpoints) if (t := self.passed.get(c)) is not None and t <= until]
            last = len(r.checkpoints) - 1
            if last_on_arrival and all(i != last for i, _ in got):
                got.append((last, until))
            return sorted(got, key=lambda p: (p[1], p[0]))

        def run(r: Route) -> tuple[int, ...]:
            return in_order([i for i, _ in passages(r)])

        route = min(routes, key=lambda r: (-len(run(r)), -r.confidence, r.id))
        got, counted = passages(route), set(run(route))

        def mark(i: int, c: Checkpoint) -> dict[str, Any]:
            passed_at = next((iso(t) for j, t in got if j == i), None)
            return {"lat": c.lat, "lon": c.lon, "passed_at": passed_at, "counted": i in counted}

        reasons = []
        if len(counted) < ratio_completed * len(route.checkpoints):
            reasons.append(LOW_CHECKPOINTS)
        if all(i != len(route.checkpoints) - 1 for i, _ in got):
            reasons.append(MISSING_LAST_CHECKPOINT)
        events = tuple({"type": "checkpoint", "at": iso(t), "zone": None} for _, t in got)
        checkpoints = tuple(mark(i, c) for i, c in enumerate(route.checkpoints))
        return Verdict(route, tuple(reasons), events, checkpoints)

    def to_state(self) -> list[list[Any]]:
        return [[c.lat, c.lon, iso(t)] for c, t in self.passed.items()]

    @classmethod
    def from_state(cls, s: Sequence[Sequence[Any]] | None) -> "Progress":
        """None is a state saved before routes were judged: nothing passed yet. Each entry is a checkpoint's
        position and its first passage, and no position is saved twice."""
        if s is None:
            return cls()
        if not isinstance(s, list):
            raise ValueError("progress_invalid")
        passed: dict[Checkpoint, datetime] = {}
        for e in s:
            if not isinstance(e, list) or len(e) != 3:
                raise ValueError("progress_invalid")
            try:
                c = Checkpoint(float(e[0]), float(e[1]))
            except (TypeError, ValueError):
                raise ValueError("progress_invalid") from None
            if c in passed:
                raise ValueError("progress_invalid")
            passed[c] = parse_time(e[2])
        return cls(passed)
