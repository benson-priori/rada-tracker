"""Real days, marked by the user: each vehicle-day's runs under both engines as a sheet with an empty `label` column,
and the scorecard that holds each engine's runs against those marks and the bar.

A label says what the vehicle really did over its row's time, so one marked row per real event is enough: the runs of
either engine that overlap it are judged against it, and marked rows that overlap with the same label count once.
Time nobody marked is not judged."""

import csv
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import TextIO
from uuid import UUID

from rada.core.opday import NAIROBI
from rada.trips.engines import TripEngine
from rada.trips.evaluation.compare import CompareSide, Setup, Window
from rada.trips.evaluation.tally import KINDS, LOOP, WORDS, kind_of
from rada.trips.history import Replayed

TRIP = "trip"
PARKED = "parked"
LABELS = (TRIP, *KINDS, PARKED)
SERVICE = ("garage", "car_wash", "fuel")
COLUMNS = ("vehicle", "day", "engine", "run", "started_at", "ended_at", "from", "to", "distance_km", "label")
NEVER_BACK = "never came back"
FORMULA = ("=", "+", "-", "@", "\t", "\r")
"""A cell a spreadsheet would run as a formula; a place name is owner or provider text, so it is written inert."""
BAR = {"precision": 0.98, "recall": 0.97, "service": 0.95, LOOP: 1.0}
"""`sprint-learning.md` section 3."""


class Unreadable(ValueError):
    def __init__(self, code: str, line: int) -> None:
        super().__init__(f"{code} at line {line}")
        self.code, self.line = code, line


def inert(cell: str) -> str:
    return "'" + cell if cell.startswith(FORMULA) else cell


@dataclass(frozen=True, slots=True)
class Row:
    vehicle: str
    engine: int
    run: str
    started: datetime
    ended: datetime
    start_place: str = ""
    end_place: str = ""
    distance_m: int = 0
    label: str = ""

    @property
    def day(self) -> date:
        return self.started.astimezone(NAIROBI).date()

    def overlap_s(self, other: "Row") -> float:
        return (min(self.ended, other.ended) - max(self.started, other.started)).total_seconds()

    def touches(self, other: "Row") -> bool:
        """Overlapping time, or a run with no length (a noise run cut before it came back) inside the other."""
        if self.started == self.ended:
            return other.started <= self.started <= other.ended
        return self.overlap_s(other) > 0

    def cells(self) -> list[str]:
        def at(t: datetime) -> str:
            return t.astimezone(NAIROBI).isoformat(timespec="seconds")

        return [
            inert(self.vehicle),
            self.day.isoformat(),
            str(self.engine),
            self.run,
            at(self.started),
            at(self.ended),
            inert(self.start_place),
            inert(self.end_place),
            f"{self.distance_m / 1000:.1f}",
            self.label,
        ]

    @classmethod
    def read(cls, cells: dict[str, str], line: int) -> "Row":
        label = (cells.get("label") or "").strip().lower().replace(" ", "_")
        if label and label not in LABELS:
            raise Unreadable("label_invalid", line)
        try:
            started = datetime.fromisoformat(cells["started_at"].strip())
            ended = datetime.fromisoformat(cells["ended_at"].strip())
            engine = int(cells["engine"])
        except (KeyError, TypeError, ValueError):
            raise Unreadable("row_invalid", line) from None
        if started.tzinfo is None or ended.tzinfo is None or ended < started:
            raise Unreadable("row_invalid", line)
        return cls(cells.get("vehicle") or "", engine, (cells.get("run") or "").strip(), started, ended, label=label)


def rows_of(plate: str, out: Replayed) -> Iterator[Row]:
    for t in out.trips:
        yield Row(
            plate,
            out.engine_version,
            TRIP,
            datetime.fromisoformat(str(t["started_at"])),
            datetime.fromisoformat(str(t["ended_at"])),
            str(t.get("start_zone") or ""),
            str(t.get("end_zone") or ""),
            int(t.get("distance_m") or 0),
        )
    for n in list(out.excursions) + list(out.still_out):
        left = datetime.fromisoformat(str(n["exited_at"]))
        back = n.get("returned_at")
        zone = str(n.get("zone") or "")
        ended = datetime.fromisoformat(str(back)) if back else left
        yield Row(
            plate,
            out.engine_version,
            kind_of(n),
            left,
            ended,
            zone,
            zone if back else NEVER_BACK,
            int(n.get("distance_m") or 0),
        )


async def label_sheet(
    side: CompareSide,
    tenant: UUID,
    window: Window,
    engines: Sequence[TripEngine],
    progress: Callable[[str], None] = lambda plate: None,
) -> list[Row]:
    """Every vehicle's runs under each engine, a vehicle and then a time at a time, so the two engines' telling of
    the same hour sit together. Replayed in memory through `Setup`, whose side refuses to apply anything."""
    zones = await side.zones(tenant)
    rows: list[Row] = []
    for vehicle, plate, imei in await side.vehicles(tenant):
        progress(plate)
        for engine in engines:
            rows += rows_of(
                plate, await Setup(f"engine {engine.version}", engine, zones).replayed(side, vehicle, imei, window)
            )
    return sorted(rows, key=lambda r: (r.vehicle, r.started, r.engine))


def write_sheet(rows: Iterable[Row], out: TextIO) -> None:
    w = csv.writer(out, lineterminator="\n")
    w.writerow(COLUMNS)
    w.writerows(r.cells() for r in rows)


def read_sheet(text: TextIO) -> list[Row]:
    reader = csv.DictReader(text)
    if not set(COLUMNS) <= set(reader.fieldnames or ()):
        raise Unreadable("labels_unreadable", 1)
    return [Row.read(cells, line) for line, cells in enumerate(reader, start=2)]


def truths(rows: Iterable[Row]) -> list[Row]:
    """The marked rows as real events: rows of one vehicle with the same label whose times overlap are one event."""
    out: list[Row] = []
    for r in sorted((r for r in rows if r.label), key=lambda r: (r.vehicle, r.label, r.started)):
        last = out[-1] if out else None
        if last and (last.vehicle, last.label) == (r.vehicle, r.label) and r.started < last.ended:
            out[-1] = Row(last.vehicle, 0, last.label, last.started, max(last.ended, r.ended), label=last.label)
        else:
            out.append(Row(r.vehicle, 0, r.label, r.started, r.ended, label=r.label))
    return out


def pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "nothing marked"


def against(part: int, whole: int, bar: float) -> str:
    if not whole:
        return "not measured"
    return "meets the bar" if part / whole >= bar else "below the bar"


@dataclass(slots=True)
class Score:
    """One engine over some marked time. `counted` is its trips that overlap marked time, `right` those matched one to
    one to a real trip; `real` the trips marked; `kinds` the marked noise by kind and `named` those it got right."""

    counted: int = 0
    right: int = 0
    real: int = 0
    kinds: Counter[str] = field(default_factory=Counter)
    named: Counter[str] = field(default_factory=Counter)

    @classmethod
    def of(cls, runs: Sequence[Row], marked: Sequence[Row]) -> "Score":
        score = cls()
        trips = [r for r in runs if r.run == TRIP]
        real = [m for m in marked if m.label == TRIP]
        score.counted = sum(any(t.touches(m) for m in marked) for t in trips)
        score.real = len(real)
        pairs = sorted(
            ((t.overlap_s(m), i, j) for i, t in enumerate(trips) for j, m in enumerate(real) if t.touches(m)),
            key=lambda p: (-p[0], p[1], p[2]),
        )
        taken_t: set[int] = set()
        taken_m: set[int] = set()
        for _, i, j in pairs:
            if i not in taken_t and j not in taken_m:
                taken_t.add(i)
                taken_m.add(j)
        score.right = len(taken_t)
        for m in marked:
            if m.label not in KINDS:
                continue
            score.kinds[m.label] += 1
            as_trip = any(t.touches(m) for t in trips)
            as_kind = any(r.run == m.label and r.touches(m) for r in runs)
            score.named[m.label] += as_kind and not as_trip
        return score

    def add(self, other: "Score") -> "Score":
        self.counted += other.counted
        self.right += other.right
        self.real += other.real
        self.kinds.update(other.kinds)
        self.named.update(other.named)
        return self

    @property
    def service(self) -> tuple[int, int]:
        return sum(self.named[k] for k in SERVICE), sum(self.kinds[k] for k in SERVICE)

    def lines(self) -> Iterator[str]:
        r, c, real = self.right, self.counted, self.real
        yield (
            f"trips it counted that were real trips: {r} of {c} ({pct(r, c)}), "
            f"bar 98%: {against(r, c, BAR['precision'])}"
        )
        yield f"real trips it found: {r} of {real} ({pct(r, real)}), bar 97%: {against(r, real, BAR['recall'])}"
        named, kinds = self.service
        yield (
            f"garage, car wash and fuel visits told as that kind and never a trip: {named} of {kinds} "
            f"({pct(named, kinds)}), bar 95%: {against(named, kinds, BAR['service'])}"
        )
        loops = self.named[LOOP], self.kinds[LOOP]
        yield (
            f"stage loops told as loops and never a trip: {loops[0]} of {loops[1]} ({pct(*loops)}), "
            f"bar always: {against(*loops, BAR[LOOP])}"
        )
        each = [f"{WORDS[k]} {self.named[k]} of {self.kinds[k]}" for k in KINDS if self.kinds[k]]
        yield "noise kinds one by one: " + (", ".join(each) if each else "none marked")

    def in_short(self) -> str:
        named, kinds = self.service
        return (
            f"trips {self.right} of {self.counted} real, {self.right} of {self.real} found; "
            f"service {named} of {kinds}; loops {self.named[LOOP]} of {self.kinds[LOOP]}"
        )


@dataclass(slots=True)
class Scorecard:
    engines: dict[int, dict[tuple[str, date], Score]] = field(default_factory=dict)
    marked: int = 0

    @classmethod
    def of(cls, rows: Sequence[Row]) -> "Scorecard":
        real = truths(rows)
        card = cls(marked=len(real))
        days = sorted({(m.vehicle, m.day) for m in real})
        for engine in sorted({r.engine for r in rows}):
            runs = [r for r in rows if r.engine == engine]
            card.engines[engine] = {
                (plate, on): Score.of(
                    [r for r in runs if (r.vehicle, r.day) == (plate, on)],
                    [m for m in real if (m.vehicle, m.day) == (plate, on)],
                )
                for plate, on in days
            }
        return card

    def lines(self, source: str) -> Iterator[str]:
        days = len(next(iter(self.engines.values()), {}))
        yield f"Each engine against the labels in {source}: {self.marked} marked events over {days} vehicle-days."
        yield "Time with no label is not judged. The bar is sprint-learning.md section 3."
        if not self.marked:
            yield "No row has a label yet, so there is nothing to score: mark the label column and run this again."
            return
        for engine, by_day in self.engines.items():
            total = Score()
            for score in by_day.values():
                total.add(score)
            yield ""
            yield f"engine {engine}, every marked day"
            yield from ("  " + line for line in total.lines())
            for (plate, on), score in by_day.items():
                yield f"  {plate} {on:%a %d %b}: {score.in_short()}"

    def report(self, source: str) -> str:
        return "\n".join(self.lines(source)) + "\n"
