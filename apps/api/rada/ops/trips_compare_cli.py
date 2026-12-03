"""`radactl trips compare --engine 3 --tenant <t> --days 28`: what engine 3 would have made of a tenant's last days,
beside what engine 2 made of them, per vehicle per day, in plain words.

It is the step before engine 3 is switched on for anyone. The replay runs in memory and writes nothing: no trip, no
noise run, no event, no cursor and no audit row are touched, and the side it replays through refuses to apply
anything, so the command cannot change what the owner sees however it is run. The thresholds in force are read from
the database, so the comparison is against the engine the fleet is actually on; `--loop-max-m` and `--loop-merge-s`
try other numbers for engine 3 without storing them. `--arrive-min-stay-s` and `--arrive-stay-m` try the stay an arrival
waits for, under engine 3 or, with `--engine 2`, under engine 2 alone, so the stay is measured apart from the noise
runs.

`--new-zones` builds the zones `radactl zones auto` would publish, prints them, and replays the days over them too:
under engine 2, which is what publishing them alone would do to live trips, and under engine 3. The publish itself runs
and is undone in the database, so those zones obey all its rules and no set is kept. The one thing this keeps is what a
provider answered, in the place cache, and it asks a provider only if `RADA_GEOCODER` names one."""

import argparse
import sys
from dataclasses import fields, replace
from datetime import UTC, datetime
from typing import TextIO
from uuid import UUID

from rada.adapters import geocoder as geocoders
from rada.adapters.geocoder import PgPlaceStore
from rada.adapters.geocoder.port import Geocoder
from rada.core.db import Db
from rada.core.settings import Settings
from rada.ops import zones_cli
from rada.ops.staff_cli import run
from rada.trips import autozones as az
from rada.trips.engines import V2, V3, TripEngine, noise
from rada.trips.evaluation import MAX_DAYS, PgCompare, Window, compare, compare_new_zones
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig
from rada.trips.zones import ZoneSet

DAYS = 28
ENGINES = (2, 3)
STAY = ("arrive_min_stay_s", "arrive_stay_m")
OWN = ("loop_max_m", "loop_merge_s", "park_radius_m", "edge_m")
REFUSALS = {
    "days_invalid": f"--days is 1 to {MAX_DAYS}",
    "zones_unpublished": "that tenant has never published a zone set, so there is no geometry to replay against",
    "tenant_unknown": "there is no tenant with that id",
    "db_unavailable": "the database could not be reached",
    **{
        hint: zones_cli.REFUSALS[hint]
        for hint in ("zones_invalid", "night_invalid", "vehicle_not_found", "zone_set_empty", "main_zone_required")
    },
}


def configs(
    row: dict,
    loop_max_m: float | None,
    loop_merge_s: float | None,
    arrive_min_stay_s: float | None = None,
    arrive_stay_m: float | None = None,
    park_radius_m: float | None = None,
    edge_m: float | None = None,
) -> tuple[MachineConfig, NoiseConfig]:
    """The engine in force and the candidate on the same thresholds, so only the engine differs, and the stay when one
    is tried. A threshold engine 3 adds that the row does not carry yet keeps its seed, which is what the staff panel
    will start from."""
    base = MachineConfig.from_thresholds(row)
    chosen = {name: float(row[name]) for name in OWN if row.get(name) is not None}
    flags = zip(OWN, (loop_max_m, loop_merge_s, park_radius_m, edge_m), strict=True)
    chosen |= {name: v for name, v in flags if v is not None}
    tried = {n: v for n, v in zip(STAY, (arrive_min_stay_s, arrive_stay_m), strict=True) if v is not None}
    return base, replace(noise(replace(base, **tried)), **chosen)


def candidate_engine(engine: int, candidate: NoiseConfig) -> TripEngine:
    """Engine 3 on the candidate, or engine 2 on the candidate's own engine 2 thresholds, the stay tried among them."""
    if engine == 3:
        return V3(candidate)
    return V2(MachineConfig(**{f.name: getattr(candidate, f.name) for f in fields(MachineConfig)}))


async def engines(db: Db) -> tuple[TripEngine, TripEngine]:
    """Engine 2 and engine 3 on the thresholds in force, for a replay that writes nothing."""
    base, candidate = configs(dict(await db.call_one("trips.thresholds_active")), None, None)
    return V2(base), V3(candidate)


async def new_zones(
    tenant: UUID, side: az.AutoZoneSide, geocoder: Geocoder | None, out: TextIO, err: TextIO, now: datetime
) -> ZoneSet | None:
    """The set a publish would make now, printed first so the report that follows can be read against it. None when
    there is nothing to replay it for: no vehicle to build from, or a set the same as the published one."""
    plan = await zones_cli.built(tenant, side, out, err, now, geocoder)
    if plan is None:
        return None
    preview = await side.preview(tenant, plan)
    demoted = f", with {preview.demoted} termini on a night spot made plain zones" if preview.demoted else ""
    if not preview.changed:
        out.write("these zones are the ones already published, so publishing them would change nothing\n\n")
        return None
    out.write(f"publishing them would make version {preview.zones.version}{demoted}; it has not been published\n\n")
    return preview.zones


async def run_compare(
    db: Db,
    tenant: UUID,
    days: int,
    loop_max_m: float | None,
    loop_merge_s: float | None,
    out: TextIO,
    proposed: ZoneSet | None = None,
    engine: int = 3,
    arrive_min_stay_s: float | None = None,
    arrive_stay_m: float | None = None,
    park_radius_m: float | None = None,
    edge_m: float | None = None,
) -> int:
    row = await db.call_one("trips.thresholds_active")
    tried = (arrive_min_stay_s, arrive_stay_m, park_radius_m, edge_m)
    base, candidate = configs(dict(row), loop_max_m, loop_merge_s, *tried)
    engines: tuple[TripEngine, TripEngine] = (V2(base), candidate_engine(engine, candidate))
    window = Window.ending(datetime.now(UTC), days)
    out.write(f"replaying {_days(days)} of this tenant in memory, a vehicle at a time; nothing is written.")
    if engine == 3:
        out.write(
            f" Engine 3 calls a run back to where it started a holding loop when it never went further than "
            f"{candidate.loop_max_m:.0f} m out, and merges the next loop within {candidate.loop_merge_s / 60:.0f} min."
        )
        if candidate.park_radius_m > 0:
            out.write(
                f" A run that times out parked ends when it stopped, and is a yard move, not a trip, when it never "
                f"went further than {candidate.park_radius_m:.0f} m from its terminus."
            )
        if candidate.edge_m > 0 and candidate.arrive_min_stay_s > 0:
            out.write(
                f" A trip that stands for the stay within {candidate.edge_m:.0f} m outside a terminus's circle, then "
                f"turns back the way it came, arrived there."
            )
    out.write(f" {_stay(candidate)}\n\n")
    out.flush()
    side = PgCompare(db)
    if proposed is None:
        out.write((await compare(side, tenant, window, *engines)).report())
        return 0
    for done in await compare_new_zones(side, tenant, window, *engines, proposed):
        out.write(done.report() + "\n")
    return 0


def _days(n: int) -> str:
    return "the last day" if n == 1 else f"the last {n} days"


def _stay(c: MachineConfig) -> str:
    if c.arrive_min_stay_s <= 0:
        return "The engine tried arrives on entering a terminus."
    return (
        f"The engine tried counts an arrival once the vehicle stays {c.arrive_min_stay_s:.0f} s within "
        f"{c.arrive_stay_m:.0f} m in the terminus, and closes the trip at the entry."
    )


def cmd_compare(args: argparse.Namespace) -> int:
    if args.engine not in ENGINES:
        print(f"--engine is {' or '.join(str(e) for e in ENGINES)}: engine 2 is the one it is compared against")
        return 2
    if not 1 <= args.days <= MAX_DAYS:
        print(REFUSALS["days_invalid"])
        return 2

    async def connected(a: argparse.Namespace, db: Db, s: Settings) -> int:
        proposed = None
        if a.new_zones:
            geocoder = geocoders.select(s, store=PgPlaceStore(db))
            at = datetime.now(UTC)
            proposed = await new_zones(a.tenant, az.PgAutoZones(db), geocoder, sys.stdout, sys.stderr, at)
        return await run_compare(
            db,
            a.tenant,
            a.days,
            a.loop_max_m,
            a.loop_merge_s,
            sys.stdout,
            proposed,
            a.engine,
            a.arrive_min_stay_s,
            a.arrive_stay_m,
            a.park_radius_m,
            a.edge_m,
        )

    return run(connected, REFUSALS, worker=True)(args)


def add_compare_command(trps: argparse._SubParsersAction, handlers: dict) -> None:
    cmp_ = trps.add_parser(
        "compare",
        help="replay a tenant's last days through engine 3 beside engine 2 and print both, per vehicle per day; "
        "writes nothing",
    )
    cmp_.add_argument(
        "--engine", type=int, default=3, help="the engine to try against engine 2 as it runs: 3, or 2 to try a stay"
    )
    cmp_.add_argument("--tenant", type=UUID, required=True, help="the tenant to replay")
    cmp_.add_argument(
        "--days", type=int, default=DAYS, help=f"days back, today included; 1 to {MAX_DAYS}, default {DAYS}"
    )
    cmp_.add_argument("--loop-max-m", type=float, default=None, help="try another loop radius for engine 3 (metres)")
    cmp_.add_argument("--loop-merge-s", type=float, default=None, help="try another loop merge window (seconds)")
    cmp_.add_argument(
        "--arrive-min-stay-s", type=float, default=None, help="try the stay an arrival waits for (seconds; 0 is off)"
    )
    cmp_.add_argument(
        "--arrive-stay-m", type=float, default=None, help="try how far the fixes of a stay may wander (metres)"
    )
    cmp_.add_argument(
        "--park-radius-m", type=float, default=None, help="try how far a yard move may park from its terminus (metres)"
    )
    cmp_.add_argument(
        "--edge-m",
        type=float,
        default=None,
        help="try how far outside a terminus's circle a stand that turns back arrives there (metres; 0 is off)",
    )
    cmp_.add_argument(
        "--new-zones",
        action="store_true",
        help="also replay over the zones `zones auto` would publish, under engines 2 and 3; publishes nothing",
    )
    handlers[("trips", "compare")] = cmd_compare
