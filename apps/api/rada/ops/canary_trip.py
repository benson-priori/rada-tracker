"""The canary's trip check: a drive between two made-up termini, sent through the listener, read back the way the trip
engine reads a tracker's positions, and run through every engine a tenant can be on, on the thresholds in force.

The canary's tracker stays in stock, never fitted to a vehicle (docs/runbooks/canary-failure.md), and the worker builds
trips only for fitted vehicles (`trips.engine_work_list`). So no worker ever makes a trip of these positions, and none
can reach an owner, an alert, an SMS or a push. The check runs the engines itself and writes nothing but the positions:
it proves they are stored and readable as the worker reads them, and that the deployed engines close a trip on the
live thresholds. That the worker's loop runs is for worker-heartbeat and `trips.job_engine_behind` to show."""

import asyncio
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from rada.core.db import Db
from rada.core.geo import METRES_PER_DEGREE_LAT
from rada.core.settings import Settings
from rada.trips.engine_store import EngineStore
from rada.trips.engines import V2, V3, TripEngine, noise
from rada.trips.machine import MachineConfig
from rada.trips.positions import Position
from rada.trips.telemetry import PositionReader
from rada.trips.zones import Zone, ZoneKind, ZoneSet

ORIGIN, DESTINATION = "CANARY-A", "CANARY-B"
ROUTE = f"{ORIGIN} to {DESTINATION}"
WORKER_LOOP = "the worker loop is covered by worker-heartbeat and trips.job_engine_behind"
"""What the check does not prove, said in every pass: the worker never reads the canary's positions."""
RADIUS_M = 100
FIX_EVERY_S = 30
"""An FMB's usual period, kept while standing; `max_gap_s` is at least 300, so the engine never reads a gap. Moving,
the drive reports more often when the first checkpoint window is short."""
CRUISE_KMH = 50.0
JUMP_SHARE = 0.8
"""The drive never moves faster than this share of `jump_kmh`, so the engine never takes a fix for a GPS jump."""
WINDOW_SHARE = 0.5
"""The drive leaves its origin and covers `confirm_travel_m` within this share of `first_checkpoint_window_s`."""
MAX_FIXES = 255
"""One codec 8 packet."""
SATS = 11
PAGE = 1000
CONNECT_TIMEOUT_S = 10.0


class TripSource(Protocol):
    async def thresholds(self) -> MachineConfig: ...

    async def positions(self, imei: str, first: datetime, last: datetime) -> list[Position]: ...

    async def close(self) -> None: ...


class PgTripSource:
    """The worker's own reads, with the worker's database role: `trips.thresholds_active` and
    `telemetry.positions_since`. Its connection is read only (`Db.connect(read_only=True)`), so nothing the canary
    calls can persist a row, and the engines it feeds get no database handle at all: should an engine or one of
    these procs ever come to write, a canary trip still could not be stored."""

    def __init__(self, db: Db):
        self.db = db
        self.store = EngineStore(db)
        self.reader = PositionReader(db)

    @classmethod
    async def connect(cls, s: Settings) -> "PgTripSource":
        try:
            db = await asyncio.wait_for(
                Db.connect(
                    s.db_worker_dsn,
                    min_size=1,
                    max_size=1,
                    statement_timeout_ms=s.db_worker_statement_timeout_ms,
                    read_only=True,
                ),
                CONNECT_TIMEOUT_S,
            )
        except TimeoutError:
            raise RuntimeError(f"no worker database connection within {CONNECT_TIMEOUT_S:.0f}s") from None
        return cls(db)

    async def thresholds(self) -> MachineConfig:
        return await self.store.thresholds()

    async def positions(self, imei: str, first: datetime, last: datetime) -> list[Position]:
        out: list[Position] = []
        after, until = first - timedelta(microseconds=1), last + timedelta(seconds=1)
        while True:
            page, more = await self.reader.since(imei, after, limit=PAGE, until=until)
            out += page
            if not more or not page:
                return out
            after = page[-1].time

    async def close(self) -> None:
        await self.db.close()


Key = tuple[datetime, int, int]


def _key(at: datetime, lat: float, lon: float) -> Key:
    """A fix as codec 8 carries it: coordinates in 1e-7 degrees."""
    return at, round(lat * 1e7), round(lon * 1e7)


@dataclass(frozen=True)
class Drive:
    """Fixes standing in `ORIGIN`, driving east to `DESTINATION` and standing there for the arrival's stay, in whole
    seconds so the codec's milliseconds carry them exactly."""

    zones: ZoneSet
    records: tuple[dict[str, Any], ...]

    @property
    def first(self) -> datetime:
        return datetime.fromisoformat(self.records[0]["time"])

    @property
    def last(self) -> datetime:
        return datetime.fromisoformat(self.records[-1]["time"])

    def keys(self) -> set[Key]:
        return {_key(datetime.fromisoformat(r["time"]), r["lat"], r["lon"]) for r in self.records}

    def mine(self, stored: Sequence[Position]) -> list[Position]:
        """The stored positions that are this drive's. Others of the same tracker can share its span: the positions
        step's, and an earlier run's when two runs come close together."""
        keys = self.keys()
        return [p for p in stored if _key(p.time, p.lat, p.lon) in keys]


def plan(config: MachineConfig, home: tuple[float, float], end: datetime) -> Drive:
    """A drive the engines must close as one done trip from `ORIGIN` at `home` to `DESTINATION` east of it, on
    `config`, its last fix at `end` (whole seconds). Each zone change has its `zone_debounce_pings` fixes, the moving
    fixes alone span more than `confirm_travel_m` and do it within half the first checkpoint window where the speed
    allows, and the stand at the destination outlasts `arrive_min_stay_s`."""
    if end.tzinfo is None or end.microsecond:
        raise ValueError("drive_end_invalid")
    pings, window = config.zone_debounce_pings, WINDOW_SHARE * config.first_checkpoint_window_s
    leg_m = config.confirm_travel_m + 2 * RADIUS_M
    kmh = min(max(CRUISE_KMH, leg_m / window * 3.6), JUMP_SHARE * config.jump_kmh)
    every = max(1, min(FIX_EVERY_S, math.floor(window / (pings + 2))))
    step_m = kmh / 3.6 * every
    moving = math.ceil(leg_m / step_m) + max(pings, 2)
    lat, lon = home
    east = 1 / (METRES_PER_DEGREE_LAT * math.cos(math.radians(lat)))
    there = (lat, lon + (moving + 1) * step_m * east)
    stand = pings + math.ceil(config.arrive_min_stay_s / FIX_EVERY_S) + 1
    route = (
        [(FIX_EVERY_S, home, 0)] * (pings + 1)
        + [(every, (lat, lon + k * step_m * east), round(kmh)) for k in range(1, moving + 1)]
        + [(every, there, 0)]
        + [(FIX_EVERY_S, there, 0)] * (stand - 1)
    )
    if len(route) > MAX_FIXES:
        raise ValueError("drive_too_long")
    at = end - timedelta(seconds=sum(gap for gap, _, _ in route[1:]))
    sats = max(SATS, config.min_sats)
    records = []
    for i, (gap, where, speed) in enumerate(route):
        at += timedelta(seconds=gap if i else 0)
        records.append(_record(at, where, speed, sats))
    zones = ZoneSet(
        1,
        (
            Zone(ORIGIN, *home, RADIUS_M, True, ZoneKind.TERMINUS),
            Zone(DESTINATION, *there, RADIUS_M, True, ZoneKind.TERMINUS),
        ),
    )
    return Drive(zones, tuple(records))


def _record(at: datetime, where: tuple[float, float], speed: int, sats: int) -> dict[str, Any]:
    return {
        "time": at.isoformat(),
        "priority": 0,
        "lat": where[0],
        "lon": where[1],
        "alt": 1660,
        "angle": 90,
        "sats": sats,
        "speed": speed,
        "event_io": 0,
        "io": {"239": 1, "240": 1 if speed else 0, "21": 4, "66": 12800},
    }


def engines(config: MachineConfig) -> tuple[TripEngine, ...]:
    """Every engine a tenant can be switched to, as the worker builds it (`engines.per_tenant`)."""
    return V2(config), V3(noise(config))


def judge(drive: Drive, stored: Sequence[Position], config: MachineConfig) -> str:
    """What the check reports when every engine closes the drive as one done trip; raises with what went wrong
    otherwise."""
    mine = drive.mine(stored)
    missing = len(drive.records) - len({_key(p.time, p.lat, p.lon) for p in mine})
    if missing:
        raise RuntimeError(
            f"{missing} of {len(drive.records)} drive positions not readable through telemetry.positions_since "
            "(ingest dropped them, or the tracker is quarantined)"
        )
    versions = []
    for engine in engines(config):
        batch = engine.run(None, mine, drive.zones)
        trips = batch.trips
        done = [t for t in trips if (t["status"], t["start_zone"], t["end_zone"]) == ("done", ORIGIN, DESTINATION)]
        if len(trips) != 1 or not done:
            raise RuntimeError(f"engine v{engine.version} {_made(trips, batch.excursions)}, not one done trip {ROUTE}")
        versions.append(f"v{engine.version}")
    return (
        f"engines {' and '.join(versions)} closed a synthetic {ROUTE} trip on the active thresholds from {len(mine)} "
        f"stored positions; {WORKER_LOOP}"
    )


def _made(trips: Sequence[dict[str, Any]], excursions: Sequence[dict[str, Any]]) -> str:
    if not trips:
        return f"made no trip (excursions: {len(excursions)})"
    return "made " + "; ".join(
        f"a {t['status']} trip {t['start_zone']} to {t['end_zone'] or 'nowhere yet'}"
        + (f" ({t['reason']})" if t.get("reason") else "")
        for t in trips
    )
