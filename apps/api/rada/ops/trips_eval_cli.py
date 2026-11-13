"""`radactl trips label-sheet --tenant <t> --days N` and `radactl trips scorecard --labels <file>`: how right each trip
engine is on real days, by the user's own marks.

The sheet replays the days in memory as `trips compare` does and writes nothing to the database. It prints CSV on
stdout, meant for a file kept on this device, and how to mark it on stderr. The scorecard reads that file back and
needs no database."""

import argparse
import codecs
import io
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO
from uuid import UUID

from rada.core.db import Db
from rada.core.settings import Settings
from rada.ops import trips_compare_cli
from rada.ops.staff_cli import run
from rada.trips.evaluation import MAX_DAYS, PgCompare, Window
from rada.trips.evaluation.labels import LABELS, Scorecard, Unreadable, label_sheet, read_sheet, write_sheet

DAYS = 7
REFUSALS = {
    **{
        h: trips_compare_cli.REFUSALS[h]
        for h in ("days_invalid", "zones_unpublished", "tenant_unknown", "db_unavailable")
    },
    "labels_missing": "that labels file could not be read; nothing was scored",
    "labels_unreadable": "that file is not a label sheet: its first line must be the sheet's own column names",
    "label_invalid": f"a label is one of {', '.join(LABELS)}, or empty to leave that time unjudged",
    "row_invalid": "a row's engine or times were changed; save the sheet as CSV without changing those columns",
}
HOW = (
    "\nmark the label column with what the vehicle really did: "
    + ", ".join(LABELS)
    + ". One marked row per real event "
    "is enough; an empty label leaves that time unjudged. Keep the file on this device, then run "
    "radactl trips scorecard --labels <file>\n"
)


async def sheet(db: Db, tenant: UUID, days: int, out: TextIO, err: TextIO) -> int:
    window = Window.ending(datetime.now(UTC), days)
    rows = await label_sheet(
        PgCompare(db),
        tenant,
        window,
        await trips_compare_cli.engines(db),
        lambda plate: err.write(f"replaying {plate}\n"),
    )
    write_sheet(rows, out)
    err.write(f"{len(rows)} runs under engines 2 and 3; nothing was written to the database\n{HOW}")
    return 0


def cmd_label_sheet(args: argparse.Namespace) -> int:
    if not 1 <= args.days <= MAX_DAYS:
        print(f"error: {REFUSALS['days_invalid']} (days_invalid)", file=sys.stderr)
        return 2

    async def connected(a: argparse.Namespace, db: Db, s: Settings) -> int:
        return await sheet(db, a.tenant, a.days, sys.stdout, sys.stderr)

    return run(connected, REFUSALS, worker=True)(args)


def scorecard(path: Path, out: TextIO, err: TextIO) -> int:
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-16" if raw[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE) else "utf-8-sig")
    except (OSError, UnicodeDecodeError):
        err.write(f"error: {REFUSALS['labels_missing']} (labels_missing)\n")
        return 1
    try:
        rows = read_sheet(io.StringIO(text, newline=""))
    except Unreadable as e:
        err.write(f"error: {REFUSALS[e.code]} (line {e.line}, {e.code})\n")
        return 1
    out.write(Scorecard.of(rows).report(path.name))
    return 0


def cmd_scorecard(args: argparse.Namespace) -> int:
    return scorecard(args.labels, sys.stdout, sys.stderr)


def add_eval_commands(trps: argparse._SubParsersAction, handlers: dict) -> None:
    ls = trps.add_parser(
        "label-sheet", help="print each vehicle-day's runs under engines 2 and 3 as CSV to label; writes nothing"
    )
    ls.add_argument("--tenant", type=UUID, required=True, help="the tenant to replay")
    ls.add_argument(
        "--days", type=int, default=DAYS, help=f"days back, today included; 1 to {MAX_DAYS}, default {DAYS}"
    )
    handlers[("trips", "label-sheet")] = cmd_label_sheet
    sc = trps.add_parser("scorecard", help="score engines 2 and 3 against a labelled sheet, against the bar")
    sc.add_argument("--labels", type=Path, required=True, help="the label sheet, marked")
    handlers[("trips", "scorecard")] = cmd_scorecard
