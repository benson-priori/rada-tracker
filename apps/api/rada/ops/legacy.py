"""The legacy listener's records.jsonl and its rotated archives into Rada's positions, with the reconciliation that
proves nothing was lost: every legacy line ends up imported, a duplicate, a reject, or already in Rada past the seam
(Rada's first own position for that IMEI), per IMEI and UTC day."""

import csv
import gzip
import itertools
import json
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import IO, NamedTuple, Protocol

from rada.trips.dwell import Place, dwell_places
from rada.trips.positions import Position

BATCH_MAX = 1000
FUTURE_SLACK = timedelta(minutes=5)
IMEI = re.compile(r"\d{15}")
GZIP_MAGIC = b"\x1f\x8b"
DRIVE_KMH = 20
DRIVE_RUN = 10


def _int(v: object) -> int | None:
    return None if v is None or isinstance(v, bool) else int(v)  # type: ignore[call-overload]


def parse_time(v: object) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return t.astimezone(UTC) if t.tzinfo else None


@dataclass(frozen=True, slots=True)
class LegacyRecord:
    imei: str
    time: datetime
    received: datetime | None
    lat: float
    lon: float
    speed: int | None
    angle: int | None
    sats: int | None
    alt: int | None
    priority: int | None
    event_io: int | None
    io: dict[str, object]

    @property
    def day(self) -> date:
        return self.time.date()

    def key(self) -> tuple[datetime, float, float, str]:
        """Rada's positions dedupe on (imei, time, lat, lon, md5(io::text)); jsonb orders keys canonically, so sorted
        JSON matches the same records."""
        return self.time, self.lat, self.lon, json.dumps(self.io, sort_keys=True)

    def as_record(self) -> dict[str, object]:
        received = {"received": self.received.isoformat()} if self.received else {}
        return {
            "time": self.time.isoformat(),
            **received,
            "priority": self.priority,
            "lon": self.lon,
            "lat": self.lat,
            "alt": self.alt,
            "angle": self.angle,
            "sats": self.sats,
            "speed": self.speed,
            "event_io": self.event_io,
            "io": self.io,
        }

    def as_position(self, seq: int) -> Position:
        ign = self.io.get("239")
        return Position(seq, self.time, self.lat, self.lon, self.speed or 0, self.sats or 0, _bool(ign))


def _bool(v: object) -> bool | None:
    return None if v is None else bool(v)


class Reject(NamedTuple):
    imei: str | None
    day: date | None
    reason: str


def parse_line(text: str, now: datetime) -> LegacyRecord | Reject:
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        return Reject(None, None, "unreadable")
    if not isinstance(obj, dict):
        return Reject(None, None, "unreadable")
    imei = obj.get("imei")
    if not isinstance(imei, str) or not IMEI.fullmatch(imei):
        return Reject(None, None, "no_imei")
    t = parse_time(obj.get("time"))
    if t is None:
        return Reject(imei, None, "no_time")
    lat, lon = obj.get("lat"), obj.get("lon")
    if (
        not isinstance(lat, int | float)
        or not isinstance(lon, int | float)
        or not (-90 <= lat <= 90 and -180 <= lon <= 180)
    ):
        return Reject(imei, t.date(), "position_invalid")
    if t > now + FUTURE_SLACK:
        return Reject(imei, t.date(), "future")
    io = obj.get("io")
    try:
        return LegacyRecord(
            imei,
            t,
            parse_time(obj.get("received")),
            float(lat),
            float(lon),
            _int(obj.get("speed")),
            _int(obj.get("angle")),
            _int(obj.get("sats")),
            _int(obj.get("alt")),
            _int(obj.get("priority")),
            _int(obj.get("event_io")),
            io if isinstance(io, dict) else {},
        )
    except (TypeError, ValueError):
        return Reject(imei, t.date(), "field_invalid")


def _open(path: Path) -> IO[str]:
    with open(path, "rb") as f:
        packed = f.read(2) == GZIP_MAGIC
    return gzip.open(path, "rt", encoding="utf-8") if packed else open(path, encoding="utf-8")


def read_lines(paths: Iterable[Path]) -> Iterator[str]:
    """Every non-blank line of the live file and its archives, plain or gzip; a torn last line is kept so it is
    counted as unreadable, not dropped."""
    for path in sorted(set(paths)):
        with _open(path) as f:
            for line in f:
                if line.strip():
                    yield line


@dataclass(slots=True)
class Parsed:
    records: dict[str, list[LegacyRecord]] = field(default_factory=lambda: defaultdict(list))
    rejects: list[Reject] = field(default_factory=list)

    @property
    def imeis(self) -> list[str]:
        return sorted(set(self.records) | {r.imei for r in self.rejects if r.imei})

    def only(self, imeis: Iterable[str]) -> "Parsed":
        """The same lines narrowed to some IMEIs; lines with no IMEI stay, so they are still counted."""
        keep = set(imeis)
        out = Parsed(rejects=[r for r in self.rejects if r.imei is None or r.imei in keep])
        out.records.update({i: recs for i, recs in self.records.items() if i in keep})
        return out


def parse_all(lines: Iterable[str], now: datetime) -> Parsed:
    out = Parsed()
    for text in lines:
        got = parse_line(text, now)
        if isinstance(got, Reject):
            out.rejects.append(got)
        else:
            out.records[got.imei].append(got)
    for recs in out.records.values():
        recs.sort(key=lambda r: (r.time, r.received or r.time))
    return out


@dataclass(slots=True)
class DayCount:
    legacy: int = 0
    pending: int = 0
    imported: int = 0
    duplicates: int = 0
    rejects: int = 0
    past_seam: int = 0

    @property
    def balanced(self) -> bool:
        return self.legacy == self.pending + self.imported + self.duplicates + self.rejects + self.past_seam

    def settle(self, sent: int, inserted: int, duplicates: int, rejected: int) -> None:
        if inserted + duplicates + rejected != sent or sent > self.pending:
            raise RuntimeError(f"import counts {inserted}+{duplicates}+{rejected} do not match the {sent} records sent")
        self.pending -= sent
        self.imported += inserted
        self.duplicates += duplicates
        self.rejects += rejected

    def add(self, other: "DayCount") -> None:
        for name in ("legacy", "pending", "imported", "duplicates", "rejects", "past_seam"):
            setattr(self, name, getattr(self, name) + getattr(other, name))


@dataclass(frozen=True, slots=True)
class Seam:
    first_legacy: datetime | None
    last_legacy: datetime | None
    rada_first: datetime | None

    @property
    def gap_s(self) -> float | None:
        if self.last_legacy is None or self.rada_first is None:
            return None
        return (self.rada_first - self.last_legacy).total_seconds()


@dataclass(slots=True)
class Plan:
    """What the import sends and the reconciliation it must balance. Batches never cross a UTC day, so each batch's
    counts settle exactly one row."""

    days: dict[tuple[str, date | None], DayCount]
    seams: dict[str, Seam]
    batches: dict[str, list[list[LegacyRecord]]]
    kept: dict[str, list[LegacyRecord]]
    unreadable: int

    @property
    def balanced(self) -> bool:
        return all(d.balanced for d in self.days.values())

    def settle(self, imei: str, batch: Sequence[LegacyRecord], inserted: int, duplicates: int, rejected: int) -> None:
        self.days[(imei, batch[0].day)].settle(len(batch), inserted, duplicates, rejected)

    @property
    def unsent(self) -> int:
        return sum(d.pending for d in self.days.values())

    def totals(self, imei: str | None = None) -> DayCount:
        out = DayCount()
        for (i, _), d in self.days.items():
            if imei is None or i == imei:
                out.add(d)
        return out


def plan(parsed: Parsed, seams: Mapping[str, datetime | None]) -> Plan:
    days: dict[tuple[str, date | None], DayCount] = defaultdict(DayCount)
    unreadable = 0
    for r in parsed.rejects:
        if r.imei is None:
            unreadable += 1
            continue
        days[(r.imei, r.day)].legacy += 1
        days[(r.imei, r.day)].rejects += 1
    out_seams, batches, kept_all = {}, {}, {}
    for imei, recs in parsed.records.items():
        cut = seams.get(imei)
        seen: set[tuple[datetime, float, float, str]] = set()
        kept: list[LegacyRecord] = []
        for r in recs:
            d = days[(imei, r.day)]
            d.legacy += 1
            if cut is not None and r.time >= cut:
                d.past_seam += 1
            elif r.key() in seen:
                d.duplicates += 1
            else:
                seen.add(r.key())
                kept.append(r)
                d.pending += 1
        out_seams[imei] = Seam(recs[0].time if recs else None, kept[-1].time if kept else None, cut)
        kept_all[imei] = kept
        batches[imei] = [
            list(chunk)
            for _, same_day in itertools.groupby(kept, key=lambda r: r.day)
            for chunk in itertools.batched(same_day, BATCH_MAX, strict=False)
        ]
    for imei in parsed.imeis:
        out_seams.setdefault(imei, Seam(None, None, seams.get(imei)))
    return Plan(dict(days), out_seams, batches, kept_all, unreadable)


def first_drive(recs: Sequence[LegacyRecord], min_kmh: int = DRIVE_KMH, run: int = DRIVE_RUN) -> datetime | None:
    """The start of the first `run` records in a row at `min_kmh` or more, which is driving rather than a tracker on a
    bench or a parked vehicle. It is the guess at when the tracker went into a vehicle, which the user confirms before
    any link is back-dated, and a day without it has records but no driving."""
    n = 0
    for i, r in enumerate(recs):
        n = n + 1 if (r.speed or 0) >= min_kmh else 0
        if n == run:
            return recs[i - run + 1].time
    return None


def suggest_zones(recs: Sequence[LegacyRecord], k: int = 6, radius_m: int = 150) -> list[Place]:
    return dwell_places([r.as_position(n) for n, r in enumerate(recs)], k, radius_m)


class Allowed(NamedTuple):
    plate: str | None
    added_at: datetime | None
    commissioned_at: datetime | None


def read_allowed(path: Path) -> dict[str, Allowed]:
    """The legacy `allowed` table, from a copy of fmb.db (opened read-only) or its CSV export."""
    if path.suffix == ".csv":
        with open(path, encoding="utf-8", newline="") as f:
            rows = [(r["imei"], r.get("plate"), r.get("added_at"), r.get("commissioned_at")) for r in csv.DictReader(f)]
    else:
        with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as con:
            rows = con.execute("select imei, plate, added_at, commissioned_at from allowed").fetchall()
    return {imei: Allowed(plate or None, parse_time(added), parse_time(comm)) for imei, plate, added, comm in rows}


class RadaSide(Protocol):
    async def seam(self, imei: str) -> datetime | None: ...

    async def import_batch(self, imei: str, records: list[dict[str, object]]) -> tuple[int, int, int]: ...


async def run_import(p: Plan, rada: RadaSide, progress=lambda imei, done, total: None) -> None:
    for imei, batches in p.batches.items():
        for n, batch in enumerate(batches, 1):
            inserted, duplicates, rejected = await rada.import_batch(imei, [r.as_record() for r in batch])
            p.settle(imei, batch, inserted, duplicates, rejected)
            progress(imei, n, len(batches))


class InRada(NamedTuple):
    legacy: int
    native: int


@dataclass(frozen=True, slots=True)
class DayCheck:
    """One UTC day of one IMEI after the import: the distinct legacy records before the seam against the legacy rows
    Rada holds for that day, and whether those records show any driving."""

    imei: str
    day: date
    expected: int
    legacy: int
    native: int
    driven: bool

    @property
    def missing(self) -> int:
        return self.expected - self.legacy

    @property
    def ok(self) -> bool:
        return self.missing == 0


def check(p: Plan, in_rada: Mapping[str, Mapping[date, InRada]]) -> list[DayCheck]:
    """Every day the files or Rada's legacy rows cover; a native-only day is left out, as it has nothing to prove."""
    out = []
    for imei in sorted(set(p.kept) | set(in_rada)):
        by_day: dict[date, list[LegacyRecord]] = defaultdict(list)
        for r in p.kept.get(imei, []):
            by_day[r.day].append(r)
        held = in_rada.get(imei, {})
        for day in sorted(set(by_day) | {d for d, c in held.items() if c.legacy}):
            c, recs = held.get(day, InRada(0, 0)), by_day.get(day, [])
            out.append(DayCheck(imei, day, len(recs), c.legacy, c.native, first_drive(recs) is not None))
    return out
