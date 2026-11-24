"""What two replays made of the same positions, counted per vehicle per day and said in plain words: how many trips
each closed, and the noise runs the newer one found, by kind. It counts; it never reads a database and never
judges whether a number is good enough, so the same tally serves a replay of the real history and a scenario test.

Equal totals can hide swapped trips, so each vehicle's trips are also matched one to one by the time they overlap."""

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from rada.core.opday import NAIROBI

MOVED_S = 300.0
"""A matched trip whose start or end shifts by more than this was told differently, not merely rounded."""

LOOP = "loop"
KINDS = (LOOP, "garage", "car_wash", "fuel", "positioning")
WORDS: Mapping[str, str] = {
    LOOP: "stage loops",
    "garage": "garage",
    "car_wash": "car wash",
    "fuel": "fuel",
    "positioning": "positioning",
}


def kind_of(noise: Mapping[str, Any]) -> str:
    return str(noise.get("kind") or LOOP)


def loops_of(noise: Mapping[str, Any]) -> int:
    return max(1, int(noise.get("loops") or 1))


def day_of(record: Mapping[str, Any], at: str) -> date:
    return date.fromisoformat(str(record[at])[:10])


@dataclass(slots=True)
class Counts:
    """One engine's day: the trips it closed and the noise runs it recorded. `loops` holds how many times round a
    loop run went, which is more than its number of runs when loops merged."""

    trips: int = 0
    runs: Counter[str] = field(default_factory=Counter)
    loops: Counter[str] = field(default_factory=Counter)

    def trip(self) -> None:
        self.trips += 1

    def noise(self, kind: str, loops: int = 1) -> None:
        self.runs[kind] += 1
        self.loops[kind] += loops

    def add(self, other: "Counts") -> "Counts":
        self.trips += other.trips
        self.runs.update(other.runs)
        self.loops.update(other.loops)
        return self

    @property
    def noise_runs(self) -> int:
        return sum(self.runs.values())

    def in_words(self) -> str:
        if not self.runs:
            return "none"
        said = []
        for kind in KINDS:
            runs = self.runs.get(kind, 0)
            if not runs:
                continue
            times = self.loops.get(kind, runs)
            over = f" ({times} loops)" if kind == LOOP and times > runs else ""
            said.append(f"{WORDS.get(kind, kind)} {runs}{over}")
        return ", ".join(said)


@dataclass(slots=True)
class Pair:
    """The same positions under the engine in force and under the candidate."""

    before: Counts = field(default_factory=Counts)
    after: Counts = field(default_factory=Counts)

    def add(self, other: "Pair") -> "Pair":
        self.before.add(other.before)
        self.after.add(other.after)
        return self

    def in_words(self, label: str, width: int) -> str:
        fewer = self.before.trips - self.after.trips
        moved = "the same" if fewer == 0 else f"{abs(fewer)} {'fewer' if fewer > 0 else 'more'}"
        trips = f"trips {self.before.trips} -> {self.after.trips}, {moved}"
        return f"{label:<{width}}  {trips:<34}  noise runs: {self.after.in_words()}"


@dataclass(frozen=True, slots=True)
class Run:
    """One closed trip, as much of it as a reader needs to find it on the map."""

    started: datetime
    ended: datetime
    distance_m: int
    status: str = ""
    end_zone: str | None = None

    @classmethod
    def of(cls, trip: Mapping[str, Any]) -> "Run":
        return cls(
            datetime.fromisoformat(str(trip["started_at"])),
            datetime.fromisoformat(str(trip["ended_at"])),
            int(trip["distance_m"]),
            str(trip.get("status") or ""),
            trip.get("end_zone"),
        )

    def overlap_s(self, other: "Run") -> float:
        return (min(self.ended, other.ended) - max(self.started, other.started)).total_seconds()

    def told_differently_from(self, other: "Run") -> bool:
        """Its ends moved or its status changed. A new name for the same end place is not a different trip, so a set
        that only renames zones reads as no change."""
        return (
            abs((self.started - other.started).total_seconds()) > MOVED_S
            or abs((self.ended - other.ended).total_seconds()) > MOVED_S
            or self.status != other.status
        )

    def in_words(self) -> str:
        start, end = self.started.astimezone(NAIROBI), self.ended.astimezone(NAIROBI)
        told = f", {self.status}" if self.status else ""
        return f"{start:%a %d %b %H:%M} to {end:%H:%M}, {self.distance_m / 1000:.1f} km{told}, {self._ended_at()}"

    def _ended_at(self) -> str:
        return f"ended at {self.end_zone}" if self.end_zone else "ended at no zone"


@dataclass(slots=True)
class Differences:
    """Each replay's trips matched one to one, biggest overlap first: `same` agree, `gone` only the one in force made,
    `new` only the candidate made, and `moved` pairs the same trip told with different ends or a different status."""

    same: int = 0
    gone: list[Run] = field(default_factory=list)
    new: list[Run] = field(default_factory=list)
    moved: list[tuple[Run, Run]] = field(default_factory=list)

    @classmethod
    def between(cls, before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]) -> "Differences":
        old = [Run.of(t) for t in before]
        fresh = [Run.of(t) for t in after]
        pairs = sorted(
            ((o.overlap_s(f), i, j) for i, o in enumerate(old) for j, f in enumerate(fresh) if o.overlap_s(f) > 0),
            key=lambda p: (-p[0], p[1], p[2]),
        )
        out = cls()
        taken_old: set[int] = set()
        taken_new: set[int] = set()
        for _, i, j in pairs:
            if i in taken_old or j in taken_new:
                continue
            taken_old.add(i)
            taken_new.add(j)
            if old[i].told_differently_from(fresh[j]):
                out.moved.append((old[i], fresh[j]))
            else:
                out.same += 1
        out.gone = [r for i, r in enumerate(old) if i not in taken_old]
        out.new = [r for j, r in enumerate(fresh) if j not in taken_new]
        return out

    def add(self, other: "Differences") -> "Differences":
        self.same += other.same
        self.gone += other.gone
        self.new += other.new
        self.moved += other.moved
        return self

    def summary(self) -> str:
        return (
            f"trip by trip: {self.same} the same, {len(self.gone)} no longer trips, {len(self.new)} new, "
            f"{len(self.moved)} changed"
        )

    def lines(self) -> Iterator[str]:
        for run in sorted(self.gone, key=lambda r: r.started):
            yield f"no longer a trip: {run.in_words()}"
        for run in sorted(self.new, key=lambda r: r.started):
            yield f"new trip: {run.in_words()}"
        for was, now in sorted(self.moved, key=lambda m: m[0].started):
            yield f"changed: {was.in_words()}, now {now.in_words()}"


@dataclass(slots=True)
class Vehicle:
    plate: str
    days: dict[date, Pair] = field(default_factory=dict)
    changes: Differences = field(default_factory=Differences)

    def day(self, on: date) -> Pair:
        return self.days.setdefault(on, Pair())

    @property
    def total(self) -> Pair:
        total = Pair()
        for pair in self.days.values():
            total.add(pair)
        return total


@dataclass(slots=True)
class Comparison:
    """Every vehicle of one tenant over the window, in the order the vehicles were read."""

    days: int
    base: str
    candidate: str
    vehicles: list[Vehicle] = field(default_factory=list)

    def vehicle(self, plate: str) -> Vehicle:
        found = next((v for v in self.vehicles if v.plate == plate), None)
        if found is None:
            found = Vehicle(plate)
            self.vehicles.append(found)
        return found

    @property
    def total(self) -> Pair:
        total = Pair()
        for vehicle in self.vehicles:
            total.add(vehicle.total)
        return total

    def lines(self) -> Iterator[str]:
        span = f"the last {self.days} days" if self.days != 1 else "the last day"
        yield f"Trips under {self.base}, against {self.candidate}, over {span}."
        yield "Nothing was written: every trip below was made in memory and thrown away."
        yield ""
        if not self.vehicles:
            yield "No vehicle of this tenant has a tracker with positions in the window."
            return
        width = max(len(f"all {self.days} days"), 11)
        for vehicle in self.vehicles:
            yield vehicle.plate
            for on in sorted(vehicle.days):
                yield "  " + vehicle.days[on].in_words(on.strftime("%a %d %b"), width)
            yield "  " + vehicle.total.in_words(f"all {self.days} days", width)
            yield "  " + vehicle.changes.summary()
            yield from ("    " + line for line in vehicle.changes.lines())
            yield ""
        if len(self.vehicles) > 1:
            yield f"Every vehicle ({len(self.vehicles)})"
            yield "  " + self.total.in_words(f"all {self.days} days", width)
            yield "  " + self.changes.summary()

    @property
    def changes(self) -> Differences:
        total = Differences()
        for vehicle in self.vehicles:
            total.add(vehicle.changes)
        return total

    def report(self) -> str:
        return "\n".join(self.lines()).rstrip() + "\n"
