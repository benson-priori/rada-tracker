"""Which catalogue route variants a vehicle's stage order follows, ported from the old dashboard's route_match. A fit
is resemblance, not an assignment: the feed is historical and unverified, so it only tells a route's ends from the
stages along it."""

import bisect
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from rada.core.opday import NAIROBI
from rada.trips.positions import Position
from rada.trips.stages import Catalogue, Route

MIN_IN_ORDER = 4
MIN_DISTINCT = 4
MAX_ROUTES = 400


@dataclass(frozen=True, slots=True)
class Fit:
    route: Route
    in_order: int
    distinct: int


class Passages:
    """The stages a vehicle passes through, in order, each step the set of stages whose radius holds the fix; a fix
    inside the same set as the step before is the same passage. Fed page by page; each Nairobi day is its own run."""

    def __init__(self, catalogue: Catalogue, radius_cap_m: float = 150):
        self.catalogue, self.cap = catalogue, radius_cap_m
        self.days: list[list[frozenset[str]]] = []
        self._last: frozenset[str] = frozenset()
        self._day: date | None = None

    @property
    def steps(self) -> list[frozenset[str]]:
        return [step for day in self.days for step in day]

    def cut(self) -> None:
        self._last = frozenset()

    def feed(self, ps: Iterable[Position]) -> None:
        for p in ps:
            if not p.has_fix or p.quarantined:
                continue
            here = frozenset(s.id for d, s in self.catalogue.near(p.lat, p.lon, self.cap) if d <= s.radius_m)
            day = p.time.astimezone(NAIROBI).date()
            if day != self._day:
                self._day, self._last = day, frozenset()
                self.days.append([])
            if here and here != self._last:
                self.days[-1].append(here)
            self._last = here or self._last


def in_order(steps: Sequence[frozenset[str]], route: Route) -> int:
    """The longest run of steps whose positions rise along the route. A stage counts only its first passage, so a
    loop variant listing a terminus twice cannot lengthen the chain by passing it twice."""
    positions: dict[str, list[int]] = {}
    for i, sid in enumerate(route.stages):
        positions.setdefault(sid, []).append(i)
    seen: set[str] = set()
    tails: list[int] = []
    for ids in steps:
        fresh = [sid for sid in ids if sid in positions and sid not in seen]
        seen.update(fresh)
        for value in sorted({p for sid in fresh for p in positions[sid]}, reverse=True):
            at = bisect.bisect_right(tails, value)
            if at == len(tails):
                tails.append(value)
            else:
                tails[at] = value
    return len(tails)


def fits(days: Sequence[Sequence[frozenset[str]]], catalogue: Catalogue) -> list[Fit]:
    """Route variants with at least four stages passed in their order on one day, best first. A route is scored by its
    best day: over a whole history every order is passed somewhere, and the first passage alone is one trip."""
    observed = {sid for steps in days for ids in steps for sid in ids}
    scored = []
    for route in catalogue.routes_through(observed)[:MAX_ROUTES]:
        distinct = len(observed & set(route.stages))
        if distinct < MIN_DISTINCT:
            continue
        n = max(in_order(steps, route) for steps in days)
        if n >= MIN_IN_ORDER:
            scored.append(Fit(route, n, distinct))
    return sorted(scored, key=lambda f: (-f.in_order, -f.distinct, f.route.id))


def leading(found: Sequence[Fit]) -> list[Fit]:
    """The best fit and every fit within one stage of it, since in town many variants share the same streets."""
    return [f for f in found if f.in_order >= found[0].in_order - 1] if found else []
