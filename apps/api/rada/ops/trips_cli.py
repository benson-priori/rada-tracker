"""`radactl trips back-fill` queues the last days of every vehicle for the worker's re-run job, as the staff `--actor`,
so trips made before an engine or threshold change are rebuilt under the one in force. It says what it would queue and
writes nothing unless given `--yes`. A rebuilt trip that starts when a stored one did keeps its id, and the same
positions under the same thresholds give the same trips, so running it twice costs a second rebuild and nothing more.

`radactl trips engine` moves one tenant between engine versions 2 and 3, or back, the same way: it says what it would
change and writes nothing unless given `--yes`. It rebuilds nothing, so a switch can be watched before anything is
rewritten.

`radactl trips go-live` builds one fleet's trips by a reviewed proposal from the start of an operating day still to
come, or with `--off` by the rules in force again. Without `--yes` it shows the fleet's history and what it would
add; with it, it adds the change. It never changes the engine and rebuilds nothing, and days before the change keep
the rules they were built by, a re-run of them included. With `--rebuild` the day is one that has begun, within the
last 90, and the change also queues every day since of each of the fleet's vehicles for the re-run job, so the trips
already built are rebuilt by it; a later change still wins from its own day."""

import argparse
import sys
from collections.abc import Sequence
from datetime import date
from typing import TextIO
from uuid import UUID

from rada.core.db import Db
from rada.core.opday import operating_day_bounds
from rada.core.settings import Settings
from rada.ops.staff_cli import run
from rada.ops.trips_compare_cli import add_compare_command
from rada.ops.trips_eval_cli import add_eval_commands
from rada.trips.models import RulesAdoption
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
GO_LIVE_REFUSALS = {
    **ACTOR_REFUSALS,
    "permission_denied": "the --actor may not set a fleet's rules; that needs engine_thresholds, which super holds",
    "tenant_not_found": "no such tenant; nothing was changed",
    "rules_proposal_unknown": "no such proposal; nothing was changed",
    "rules_live_from_invalid": (
        "--from must be an operating day that has not started yet, or with --rebuild one that has, within the last 90; "
        "nothing was changed"
    ),
    "rules_engine_mismatch": (
        "the proposal is for another engine than the one building this fleet's trips, and this never changes the "
        "engine; nothing was changed"
    ),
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
        f"queued {_vehicle_days(queued)} over the last {_days(days)}; the worker's re-run "
        "job rebuilds them in turn and logs each as trips.rerun_applied\n"
    )
    return 0


def _days(n: int) -> str:
    return "operating day" if n == 1 else f"{n} operating days"


def _vehicle_days(n: int) -> str:
    return f"{n} vehicle-{'day' if n == 1 else 'days'}"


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


def _rules(proposal: int | None) -> str:
    return "the rules in force" if proposal is None else f"proposal {proposal}"


def _day(day: date) -> str:
    return f"operating day {day.isoformat()} (03:00 Nairobi)"


def history(rows: Sequence[RulesAdoption], out: TextIO) -> None:
    if not rows:
        out.write("no change yet: the rules in force build this fleet's trips\n")
        return
    out.write("changes so far, the latest first:\n")
    for r in rows:
        out.write(
            f"  {_rules(r.proposal_version)} from {r.live_from:%Y-%m-%d %H:%M} UTC, set {r.set_at:%Y-%m-%d %H:%M} "
            f"UTC by {r.set_by}\n"
        )


async def go_live(
    store: TripsStore, actor: UUID, tenant: UUID, proposal: int | None, day: date, yes: bool, out: TextIO
) -> int:
    if not yes:
        history(await store.rules_adoptions(actor, tenant), out)
        out.write(
            f"would build tenant {tenant}'s trips by {_rules(proposal)} from the start of {_day(day)}; days before "
            "keep the rules they were built by\npreview only, nothing was changed: --yes sets it\n"
        )
        return 0
    row = await store.rules_adopt(actor, tenant, proposal, operating_day_bounds(day)[0])
    out.write(
        f"tenant {tenant}'s trips are built by {_rules(row.proposal_version)} from the start of {_day(day)}; the "
        "engine is unchanged and nothing was rebuilt\n"
    )
    return 0


async def go_live_rebuild(
    store: TripsStore, actor: UUID, tenant: UUID, proposal: int | None, day: date, yes: bool, out: TextIO
) -> int:
    if not yes:
        history(await store.rules_adoptions(actor, tenant), out)
        out.write(
            f"would build tenant {tenant}'s trips by {_rules(proposal)} from the start of {_day(day)} and queue every "
            "day since, today's included, of each of its vehicles to be rebuilt by it; a later change still wins from "
            "its own day\npreview only, nothing was changed or queued: --yes sets it and queues them\n"
        )
        return 0
    row, queued = await store.rules_adopt_back(actor, tenant, proposal, operating_day_bounds(day)[0])
    out.write(
        f"tenant {tenant}'s trips are built by {_rules(row.proposal_version)} from the start of {_day(day)}; queued "
        f"{_vehicle_days(queued)} for the worker's re-run job to rebuild by it, each logged as trips.rerun_applied; "
        "the engine is unchanged\n"
    )
    return 0


def cmd_go_live(args: argparse.Namespace) -> int:
    proposal = None if args.off else args.proposal
    switch = go_live_rebuild if args.rebuild else go_live

    async def connected(a: argparse.Namespace, db: Db, s: Settings) -> int:
        return await switch(TripsStore(db), a.actor, a.tenant, proposal, a.from_day, a.yes, sys.stdout)

    return run(connected, GO_LIVE_REFUSALS)(args)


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
    gl = trps.add_parser(
        "go-live", help="build one fleet's trips by a reviewed proposal from an operating day to come; --yes sets it"
    )
    gl.add_argument("--actor", type=UUID, required=True, help="your staff user id, a super; checked and audited")
    gl.add_argument("--tenant", type=UUID, required=True, help="the fleet's tenant")
    which = gl.add_mutually_exclusive_group(required=True)
    which.add_argument("--proposal", type=int, help="the proposal version to build by")
    which.add_argument("--off", action="store_true", help="build by the rules in force again")
    gl.add_argument(
        "--from",
        dest="from_day",
        type=date.fromisoformat,
        required=True,
        help=(
            "the operating day it starts, YYYY-MM-DD; it starts at 03:00 Nairobi and must not have started yet, "
            "unless --rebuild"
        ),
    )
    gl.add_argument(
        "--rebuild",
        action="store_true",
        help="from a day that has begun, within the last 90, and queue every day since to be rebuilt by it",
    )
    gl.add_argument("--yes", action="store_true", help="set it; without it, show the history and change nothing")
    handlers[("trips", "go-live")] = cmd_go_live
    add_compare_command(trps, handlers)
    add_eval_commands(trps, handlers)
