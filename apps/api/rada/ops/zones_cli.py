"""`radactl stages load` stores the stage catalogue the automatic zones are named after, as the staff `--actor`;
`radactl zones auto` builds a tenant's automatic zones from where its vehicles stand still and prints them, writing
nothing, and with `--yes` publishes them as the system. The database keeps the owner's own zones, renames and
removals over the automatic ones, and publishes a new version only when the set changes."""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO
from uuid import UUID

from rada.adapters import geocoder as geocoders
from rada.adapters.geocoder import PgPlaceStore
from rada.adapters.geocoder.port import Geocoder
from rada.core.db import Db
from rada.core.settings import Settings
from rada.ops.staff_cli import run
from rada.trips import autozones as az
from rada.trips.stages import BUNDLED, BUNDLED_KEY, Catalogue, CatalogueInvalid, PgCatalogues

FITS_SHOWN = 3
REFUSALS = {
    "actor_unknown": "the --actor is not a user",
    "actor_disabled": "the --actor is disabled",
    "not_staff": "the --actor is not a staff user",
    "permission_denied": "the --actor may not load the stage catalogue; that needs stage_catalogue",
    "db_unavailable": "the database could not be reached",
    "catalogue_invalid": "the catalogue's key, licence, attribution or size is not accepted; nothing was stored",
    "stages_invalid": "a stage's id, name, point or radius is not accepted; nothing was stored",
    "routes_invalid": "a route's id, name or stages are not accepted; nothing was stored",
    "zones_invalid": "a built zone was not accepted; nothing was published",
    "night_invalid": "a built night spot was not accepted; nothing was published",
    "vehicle_not_found": "a night spot's vehicle is not the tenant's; nothing was published",
    "zone_set_empty": "neither the plan nor the owner holds a zone, and an empty set cannot be published",
    "main_zone_required": "no zone is a terminus, in the plan or the owner's own, and a set needs one",
}


async def load(cat: Catalogue, side: PgCatalogues, out: TextIO) -> int:
    loaded = await side.load(cat)
    out.write(
        f"stored catalogue {cat.key}: {_n(loaded.stages, 'stage')} and {_n(loaded.routes, 'route')}; retired "
        f"{loaded.retired} that the file no longer holds, and loading them again restores them\n"
    )
    _notes(cat, out)
    return 0


def _notes(cat: Catalogue, out: TextIO) -> None:
    for note in cat.dropped:
        out.write(f"note: {note}\n")


def _catalogue(args: argparse.Namespace) -> Catalogue:
    key = args.key or (BUNDLED_KEY if args.path == BUNDLED else None)
    if key is None:
        raise RuntimeError("a catalogue other than the bundled one needs --key")
    try:
        return Catalogue.read(args.path, key)
    except CatalogueInvalid as e:
        raise RuntimeError(f"{e}; nothing was stored") from e
    except (OSError, ValueError) as e:
        raise RuntimeError(f"{args.path} is not a readable JSON catalogue: {e}; nothing was stored") from e


def render_plan(
    tenant: UUID, catalogue: Catalogue | None, evidence: list[az.Evidence], plan: az.AutoPlan, out: TextIO
) -> None:
    named = (
        f"named after catalogue {catalogue.key}"
        if catalogue
        else "no catalogue is loaded, so none is named after a stage: run `radactl stages load` first"
    )
    out.write(
        f"automatic zones for tenant {tenant} from {_n(sum(e.positions for e in evidence), 'position')} of "
        f"{_n(len(evidence), 'vehicle')} over the last {az.LOOKBACK.days} days; {named}\n"
    )
    for e in evidence:
        routes = [f.route.name for f in e.fits]
        more = f" and {len(routes) - FITS_SHOWN} more" if len(routes) > FITS_SHOWN else ""
        follows = ", ".join(routes[:FITS_SHOWN]) + more if routes else "no catalogue route"
        out.write(
            f"  vehicle {e.vehicle}: {_n(e.positions, 'position')}, {_n(len(e.places), 'place')}; follows {follows}\n"
        )
    out.write(f"{'kind':8} {'lat':>9} {'lon':>9} {'still h':>7} {'vehicles':>8} name\n")
    for z in plan.zones:
        out.write(f"{z.kind:8} {z.lat:9.5f} {z.lon:9.5f} {z.still_s / 3600:7.1f} {z.vehicles:8} {z.name}\n")
    termini = sum(z.main for z in plan.zones)
    spots = sum(len(s) for s in plan.night.values())
    parked = sum(1 for s in plan.night.values() if s)
    out.write(
        f"{_n(len(plan.zones), 'zone')}, {termini} of them termini; {_n(spots, 'night spot')} of "
        f"{_n(parked, 'vehicle')}, never termini\n"
    )
    if plan.retire:
        out.write(
            f"retires {_n(len(plan.retire), 'automatic zone')} unseen for {az.RETIRE_AFTER.days} days: "
            f"{', '.join(plan.retire)}\n"
        )
    if plan.skipped:
        out.write(
            f"not published: {_n(plan.skipped, 'place')} the owner removed, on a zone already listed, or past the "
            f"{az.MAX_ZONES} zones a set holds\n"
        )
    if not termini:
        out.write("no terminus was found: the publish needs one, unless the owner's own zones hold one\n")


def render_published(p: az.Published, out: TextIO) -> None:
    if not p.published:
        out.write(f"nothing changed: version {p.version} stays current, and the zones were marked as seen\n")
        return
    demoted = f"; {p.demoted} termini on a night spot were made plain zones" if p.demoted else ""
    out.write(
        f"published version {p.version} as the system: the set now holds {_n(p.zones, 'zone')}, the owner's "
        f"included, {p.main} of them termini{demoted}\n"
    )


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


async def built(
    tenant: UUID, side: az.AutoZoneSide, out: TextIO, err: TextIO, now: datetime, geocoder: Geocoder | None = None
) -> az.AutoPlan | None:
    """The tenant's automatic zones, named and printed, or None once it has said why there are none."""
    catalogue = await side.catalogue()
    evidence = await az.gather(
        side, tenant, catalogue, now, progress=lambda v, n: err.write(f"read {_n(n, 'position')} of vehicle {v}\n")
    )
    if not evidence:
        out.write(f"tenant {tenant} has no active vehicle with a tracker linked; nothing to build\n")
        return None
    names = await side.passenger_names()
    plan = await az.resolve(az.plan(evidence, catalogue, await side.known(tenant), now, names), geocoder)
    render_plan(tenant, catalogue, evidence, plan, out)
    return plan


async def auto(
    args: argparse.Namespace,
    side: az.AutoZoneSide,
    out: TextIO,
    err: TextIO,
    now: datetime,
    geocoder: Geocoder | None = None,
) -> int:
    plan = await built(args.tenant, side, out, err, now, geocoder)
    if plan is None:
        return 1
    if not args.yes:
        out.write("preview only, nothing was written: --yes publishes these as the system\n")
        return 0
    render_published(await side.publish(args.tenant, plan), out)
    return 0


def cmd_load(args: argparse.Namespace) -> int:
    cat = _catalogue(args)
    if args.check:
        print(
            f"catalogue {cat.key}: {_n(len(cat.stages), 'stage')} and {_n(len(cat.routes), 'route')}, "
            f"{cat.meta['licence']}, {cat.meta['attribution'].rstrip('.')}; checked only, nothing was stored"
        )
        _notes(cat, sys.stdout)
        return 0
    if args.actor is None:
        raise RuntimeError("storing a catalogue is audited as you: pass --actor with your staff user id, or --check")

    async def connected(a: argparse.Namespace, db: Db, s: Settings) -> int:
        return await load(cat, PgCatalogues(db, a.actor), sys.stdout)

    return run(connected, REFUSALS)(args)


def cmd_auto(args: argparse.Namespace) -> int:
    async def connected(a: argparse.Namespace, db: Db, s: Settings) -> int:
        return await auto(
            a,
            az.PgAutoZones(db),
            sys.stdout,
            sys.stderr,
            datetime.now(UTC),
            geocoders.select(s, store=PgPlaceStore(db)),
        )

    return run(connected, REFUSALS, worker=True)(args)


def add_zones_commands(sub: argparse._SubParsersAction, handlers: dict) -> None:
    stg = sub.add_parser("stages", help="the stage catalogue automatic zones are named after")
    stgs = stg.add_subparsers(dest="action", required=True)
    ld = stgs.add_parser("load", help="store a catalogue, by default the bundled Digital Matatus 2019 feed")
    ld.add_argument("path", nargs="?", type=Path, default=BUNDLED, help="a stages.nairobi.json-shaped file")
    ld.add_argument("--key", help=f"the catalogue's key, lowercase letters, digits and hyphens; default {BUNDLED_KEY}")
    ld.add_argument("--actor", type=UUID, help="your staff user id; checked and audited as that user")
    ld.add_argument("--check", action="store_true", help="check the file and print its totals, storing nothing")
    zn = sub.add_parser("zones", help="a tenant's automatic zones")
    zns = zn.add_subparsers(dest="action", required=True)
    au = zns.add_parser(
        "auto", help="build the tenant's zones from where its vehicles stand still; --yes publishes them"
    )
    au.add_argument("--tenant", type=UUID, required=True, help="the owner's tenant id")
    au.add_argument("--yes", action="store_true", help="publish as the system; without it, print and write nothing")
    handlers[("stages", "load")] = cmd_load
    handlers[("zones", "auto")] = cmd_auto
