"""What two engines made of the same positions, counted per vehicle per day and said in plain words: how many trips
each engine closed, and the noise runs the newer one found, by kind. It counts; it never reads a database and never
judges whether a number is good enough, so the same tally serves a replay of the real history and a scenario test."""

from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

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


@dataclass(slots=True)
class Vehicle:
    plate: str
    days: dict[date, Pair] = field(default_factory=dict)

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
    base_version: int
    candidate_version: int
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
        yield (
            f"Trips under engine {self.base_version}, the one in force, against engine {self.candidate_version}, over "
            f"{span}."
        )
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
            yield ""
        if len(self.vehicles) > 1:
            yield f"Every vehicle ({len(self.vehicles)})"
            yield "  " + self.total.in_words(f"all {self.days} days", width)

    def report(self) -> str:
        return "\n".join(self.lines()).rstrip() + "\n"
