"""`radactl trips compare --engine 3 --tenant <t> --days 28`: what engine 3 would have made of a tenant's last days,
beside what engine 2 made of them, per vehicle per day, in plain words.

It is the step before engine 3 is switched on for anyone. The replay runs in memory and writes nothing: no trip, no
noise run, no event, no cursor and no audit row are touched, and the side it replays through refuses to apply
anything, so the command cannot change what the owner sees however it is run. The thresholds in force are read from
the database, so the comparison is against the engine the fleet is actually on; `--loop-max-m` and `--loop-merge-s`
try other numbers for engine 3 without storing them."""

import argparse
import sys
from datetime import UTC, datetime
from typing import TextIO
from uuid import UUID

from rada.core.db import Db
from rada.core.settings import Settings
from rada.ops.staff_cli import run
from rada.trips.engines import V2, V3, TripEngine
from rada.trips.evaluation import MAX_DAYS, PgCompare, Window, compare
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig

DAYS = 28
ENGINES = (3,)
REFUSALS = {
    "days_invalid": f"--days is 1 to {MAX_DAYS}",
    "zones_unpublished": "that tenant has never published a zone set, so there is no geometry to replay against",
    "tenant_unknown": "there is no tenant with that id",
    "db_unavailable": "the database could not be reached",
}


def configs(row: dict, loop_max_m: float | None, loop_merge_s: float | None) -> tuple[MachineConfig, NoiseConfig]:
    """The engine in force and the candidate on the same thresholds, so only the engine differs. A threshold engine 3
    adds that the row does not carry yet keeps its seed, which is what the staff panel will start from."""
    base = MachineConfig.from_thresholds(row)
    extra = {
        name: row[name] if name in row and row[name] is not None else getattr(NoiseConfig, name)
        for name in ("loop_max_m", "loop_merge_s")
    }
    if loop_max_m is not None:
        extra["loop_max_m"] = loop_max_m
    if loop_merge_s is not None:
        extra["loop_merge_s"] = loop_merge_s
    return base, NoiseConfig(**{f: getattr(base, f) for f in MachineConfig.__dataclass_fields__}, **extra)


async def run_compare(
    db: Db, tenant: UUID, days: int, loop_max_m: float | None, loop_merge_s: float | None, out: TextIO
) -> int:
    row = await db.call_one("trips.thresholds_active")
    base, candidate = configs(dict(row), loop_max_m, loop_merge_s)
    engines: tuple[TripEngine, TripEngine] = (V2(base), V3(candidate))
    window = Window.ending(datetime.now(UTC), days)
    out.write(
        f"replaying {_days(days)} of this tenant in memory, a vehicle at a time; nothing is written. Engine 3 calls a "
        f"run back to where it started a holding loop when it never went further than {candidate.loop_max_m:.0f} m "
        f"out, and merges the next loop within {candidate.loop_merge_s / 60:.0f} min.\n\n"
    )
    out.flush()
    done = await compare(PgCompare(db), tenant, window, *engines, progress=lambda plate: None)
    out.write(done.report())
    return 0


def _days(n: int) -> str:
    return "the last day" if n == 1 else f"the last {n} days"


def cmd_compare(args: argparse.Namespace) -> int:
    if args.engine not in ENGINES:
        print(f"--engine is {' or '.join(str(e) for e in ENGINES)}: engine 2 is the one it is compared against")
        return 2
    if not 1 <= args.days <= MAX_DAYS:
        print(REFUSALS["days_invalid"])
        return 2

    async def connected(a: argparse.Namespace, db: Db, s: Settings) -> int:
        return await run_compare(db, a.tenant, a.days, a.loop_max_m, a.loop_merge_s, sys.stdout)

    return run(connected, REFUSALS, worker=True)(args)


def add_compare_command(trps: argparse._SubParsersAction, handlers: dict) -> None:
    cmp_ = trps.add_parser(
        "compare",
        help="replay a tenant's last days through engine 3 beside engine 2 and print both, per vehicle per day; "
        "writes nothing",
    )
    cmp_.add_argument("--engine", type=int, default=3, help="the engine to try; 3, compared against 2")
    cmp_.add_argument("--tenant", type=UUID, required=True, help="the tenant to replay")
    cmp_.add_argument(
        "--days", type=int, default=DAYS, help=f"days back, today included; 1 to {MAX_DAYS}, default {DAYS}"
    )
    cmp_.add_argument("--loop-max-m", type=float, default=None, help="try another loop radius for engine 3 (metres)")
    cmp_.add_argument("--loop-merge-s", type=float, default=None, help="try another loop merge window (seconds)")
    handlers[("trips", "compare")] = cmd_compare
