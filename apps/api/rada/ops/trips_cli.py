"""`radactl trips back-fill` queues the last days of every vehicle for the worker's re-run job, as the staff `--actor`,
so trips made before an engine or threshold change are rebuilt under the one in force. It says what it would queue and
writes nothing unless given `--yes`. A rebuilt trip that starts when a stored one did keeps its id, and the same
positions under the same thresholds give the same trips, so running it twice costs a second rebuild and nothing more.

`radactl trips engine` moves one tenant between engine versions 2 and 3, or back, the same way: it says what it would
change and writes nothing unless given `--yes`. It rebuilds nothing, so a switch can be watched before anything is
rewritten."""

import argparse
import sys
from typing import TextIO
from uuid import UUID

from rada.core.db import Db
from rada.core.settings import Settings
from rada.ops.staff_cli import run
from rada.ops.trips_compare_cli import add_compare_command
from rada.ops.trips_eval_cli import add_eval_commands
from rada.trips.store import TripsStore

DAYS = 28
ACTOR_REFUSALS = {
    "actor_unknown": "the --actor is not a user",
    "actor_disabled": "the --actor is disabled",
    "not_staff": "the --actor is not a staff user",
    "db_unavailable": "the database could not be reached",
}
REFUSALS = {
    **ACTOR_REFUSALS,
    "permission_denied": "the --actor may not re-run trips; that needs engine_thresholds, which super holds",
    "days_invalid": "--days is 1 to 60; nothing was queued",
}
ENGINE_REFUSALS = {
    **ACTOR_REFUSALS,
    "permission_denied": "the --actor may not move a tenant; that needs engine_thresholds, which super holds",
    "engine_version_invalid": "--version is 2 or 3; nothing was moved",
    "tenant_not_found": "no such tenant; nothing was moved",
}


def preview(days: int, out: TextIO) -> None:
    out.write(
        f"queues the last {_days(days)}, today's included, of every active vehicle with a tracker on them, for the "
        "worker's re-run job to rebuild under the thresholds in force\npreview only, nothing was queued: --yes "
        "queues them\n"
    )


async def back_fill(store: TripsStore, actor: UUID, days: int, out: TextIO) -> int:
    queued = await store.rerun_back_fill(actor, days)
    out.write(
        f"queued {queued} vehicle-{'day' if queued == 1 else 'days'} over the last {_days(days)}; the worker's re-run "
        "job rebuilds them in turn and logs each as trips.rerun_applied\n"
    )
    return 0


def _days(n: int) -> str:
    return "operating day" if n == 1 else f"{n} operating days"


def cmd_back_fill(args: argparse.Namespace) -> int:
    if not args.yes:
        preview(args.days, sys.stdout)
        return 0

    async def connected(a: argparse.Namespace, db: Db, s: Settings) -> int:
        return await back_fill(TripsStore(db), a.actor, a.days, sys.stdout)

    return run(connected, REFUSALS)(args)


def cmd_engine(args: argparse.Namespace) -> int:
    if not args.yes:
        sys.stdout.write(
            f"moves tenant {args.tenant} to engine version {args.version} from the worker's next pass; "
            "trips already built stay as they are\npreview only, nothing was moved: --yes moves it\n"
        )
        return 0

    async def connected(a: argparse.Namespace, db: Db, s: Settings) -> int:
        now = await TripsStore(db).engine_version_set(a.actor, a.tenant, a.version)
        sys.stdout.write(f"tenant {a.tenant} is on engine version {now} from the worker's next pass\n")
        return 0

    return run(connected, ENGINE_REFUSALS)(args)


def add_trips_commands(sub: argparse._SubParsersAction, handlers: dict) -> None:
    trp = sub.add_parser("trips", help="trips the engine has made")
    trps = trp.add_subparsers(dest="action", required=True)
    bf = trps.add_parser(
        "back-fill", help="queue every vehicle's last days to be rebuilt under the thresholds in force; --yes queues"
    )
    bf.add_argument("--actor", type=UUID, required=True, help="your staff user id, a super; checked and audited")
    bf.add_argument("--days", type=int, default=DAYS, help=f"operating days back, today's included; default {DAYS}")
    bf.add_argument("--yes", action="store_true", help="queue them; without it, print and queue nothing")
    handlers[("trips", "back-fill")] = cmd_back_fill
    en = trps.add_parser("engine", help="move one tenant between engine versions 2 and 3; --yes moves it")
    en.add_argument("--actor", type=UUID, required=True, help="your staff user id, a super; checked and audited")
    en.add_argument("--tenant", type=UUID, required=True, help="the tenant to move")
    en.add_argument("--version", type=int, required=True, help="the engine version, 2 or 3")
    en.add_argument("--yes", action="store_true", help="move it; without it, print and move nothing")
    handlers[("trips", "engine")] = cmd_engine
    add_compare_command(trps, handlers)
    add_eval_commands(trps, handlers)
