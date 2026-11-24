from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from rada.core.geo import distance_m
from rada.trips.positions import Position


@dataclass(frozen=True, slots=True)
class TrackRules:
    min_sats: int = 4
    max_speed_kmh: float = 150.0
    reanchor_after: int = 3
    tolerance_m: float = 10.0
    max_points: int = 500


@dataclass(frozen=True, slots=True)
class TrackLine:
    points: tuple[Position, ...]
    fixes_read: int
    fixes_dropped: int

    @property
    def start(self) -> Position | None:
        return self.points[0] if self.points else None

    @property
    def end(self) -> Position | None:
        return self.points[-1] if self.points else None


DEFAULT_RULES = TrackRules()


def draw(fixes: Sequence[Position], rules: TrackRules = DEFAULT_RULES) -> TrackLine:
    kept = clean(fixes, rules)
    return TrackLine(simplify(kept, rules.tolerance_m, rules.max_points), len(fixes), len(fixes) - len(kept))


def clean(fixes: Sequence[Position], rules: TrackRules) -> list[Position]:
    kept: list[Position] = []
    refused = 0
    for p in fixes:
        if p.quarantined or not p.has_fix or p.sats < rules.min_sats:
            continue
        if kept:
            last = kept[-1]
            dt = (p.time - last.time).total_seconds()
            if dt <= 0:
                continue
            if distance_m(last.lat, last.lon, p.lat, p.lon) / dt * 3.6 > rules.max_speed_kmh:
                refused += 1
                if refused <= rules.reanchor_after:
                    continue
        refused = 0
        kept.append(p)
    return kept


def simplify(points: Sequence[Position], tolerance_m: float, max_points: int) -> tuple[Position, ...]:
    tolerance = tolerance_m
    line = _douglas_peucker(points, tolerance)
    while len(line) > max_points and tolerance < 100_000:
        tolerance *= 2
        line = _douglas_peucker(points, tolerance)
    return line if len(line) <= max_points else _thin(line, max_points)


def _douglas_peucker(points: Sequence[Position], tolerance_m: float) -> tuple[Position, ...]:
    if len(points) <= 2:
        return tuple(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    spans = [(0, len(points) - 1)]
    while spans:
        first, last = spans.pop()
        far, worst = first, 0.0
        for i in range(first + 1, last):
            d = _offset_m(points[i], points[first], points[last])
            if d > worst:
                far, worst = i, d
        if worst > tolerance_m:
            keep[far] = True
            spans.extend(((first, far), (far, last)))
    return tuple(p for p, k in zip(points, keep, strict=True) if k)


def _offset_m(p: Position, a: Position, b: Position) -> float:
    scale = 111_320.0
    cos_lat = math.cos(math.radians(a.lat))
    bx, by = (b.lon - a.lon) * cos_lat * scale, (b.lat - a.lat) * scale
    px, py = (p.lon - a.lon) * cos_lat * scale, (p.lat - a.lat) * scale
    span = bx * bx + by * by
    if span == 0:
        return math.hypot(px, py)
    t = max(0.0, min(1.0, (px * bx + py * by) / span))
    return math.hypot(px - t * bx, py - t * by)


def _thin(points: Sequence[Position], max_points: int) -> tuple[Position, ...]:
    if max_points < 2:
        return tuple(points[:max_points])
    step = (len(points) - 1) / (max_points - 1)
    return tuple(points[round(i * step)] for i in range(max_points))
