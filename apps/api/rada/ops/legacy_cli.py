"""`radactl legacy`: the legacy history into Rada. `import --dry-run` reads the files and prints the reconciliation,
writing nothing; `import --actor` stores them as legacy positions; `report` proves afterwards that every distinct
record before the seam is in Rada; `link` back-dates a vehicle's link to the install time; `zones` prints where one
vehicle dwells in the legacy files, to check what `radactl zones auto` will find; `replay` turns the back-dated span
into history trips. The order is import, report, link, `radactl stages load`, `radactl zones auto --yes`, then replay,
since the trips replay into the published zones. The writes run as the super `--actor` names, through procedures
that check the permission and audit each call."""

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TextIO
from uuid import UUID

from rada.core.db import Db
from rada.core.errors import Conflict
from rada.core.settings import Settings
from rada.ops import legacy as lg
from rada.ops.legacy_pg import PgLegacy
from rada.ops.staff_cli import run
from rada.trips import dwell, history
from rada.trips.engines import V2

LAST = "last"
REFUSALS = {
    "actor_unknown": "the --actor is not a user",
    "actor_disabled": "the --actor is disabled",
    "not_staff": "the --actor is not a staff user",
    "permission_denied": "the --actor may not import legacy history; that needs legacy_import, which super holds",
    "db_unavailable": "the database could not be reached",
    "device_unknown": "the IMEI is not a Rada device: add it to the owner's stock first",
    "vehicle_not_found": "there is no vehicle with that id: add the vehicle first",
    "batch_too_large": "a batch held over 1000 records",
    "records_invalid": "a batch was not a JSON array of records",
    "from_before_first_legacy": "--from is before the IMEI's first legacy position in Rada: run the import first",
    "from_after_seam": "--from is at or after Rada's own first position for the IMEI",
    "to_invalid": "--to is not after --from, is past the last legacy record, or reaches Rada's own positions",
    "tenant_mismatch": "the vehicle and the tracker belong to different owners",
    "link_overlap": "the span overlaps another link of this tracker or this vehicle",
    "open_link_mismatch": "an open link moves the vehicle's current link back, and that link is another tracker's",
    "from_invalid": "--from is missing",
    "commissioned_invalid": "the commissioned time is in the future",
    "device_retired": "the tracker is retired",
    "history_exists": "the vehicle's history already belongs to another tracker",
    "engine_behind": "the live trips have not yet read the vehicle's earlier tracker; try again later",
    "zones_unpublished": "the tenant has no published zones yet, and the trips replay into those: run "
    "`radactl zones auto --yes` first",
    "trips_exist": "the vehicle already has a trip inside the history span",
    "history_none": "the vehicle has no back-dated span to replay: run `legacy link` first",
    "trips_invalid": "a batch was not a JSON array of at most 500 closed trips",
    "trip_times_invalid": "a trip ends before it starts",
    "outside_history": "a trip falls outside the vehicle's history span",
    "live_trip_conflict": "a live trip already starts at one of the replayed trips' times",
}


def _seam(value: str) -> tuple[str, datetime]:
    imei, _, when = value.partition("=")
    t = lg.parse_time(when)
    if not lg.IMEI.fullmatch(imei) or t is None:
        raise argparse.ArgumentTypeError("expected IMEI=2026-10-31T07:01:43+00:00")
    return imei, t


def _imei(value: str) -> str:
    if not lg.IMEI.fullmatch(value):
        raise argparse.ArgumentTypeError("an IMEI is 15 digits")
    return value


def _time(value: str) -> datetime:
    t = lg.parse_time(value)
    if t is None:
        raise argparse.ArgumentTypeError("expected a time with its offset, such as 2026-10-16T19:10:04+00:00")
    return t


def _end(value: str) -> datetime | str:
    return LAST if value == LAST else _time(value)


def _fmt(t: datetime | None) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S") if t else "-"


def _parsed(args: argparse.Namespace) -> lg.Parsed:
    parsed = lg.parse_all(lg.read_lines(args.paths), datetime.now(UTC))
    return parsed.only(args.imei) if args.imei else parsed


def _allowed(args: argparse.Namespace) -> dict[str, lg.Allowed]:
    return lg.read_allowed(args.allowed) if args.allowed else {}


def render_seams(p: lg.Plan, allowed: dict[str, lg.Allowed], out: TextIO) -> None:
    out.write(
        f"{'imei':16} {'first legacy':19} {'last legacy kept':19} {'first Rada':19} {'gap s':>7} "
        f"{'plate':10} {'added':19} {'commissioned':19} install guess\n"
    )
    for imei, s in sorted(p.seams.items()):
        a = allowed.get(imei, lg.Allowed(None, None, None))
        gap = "-" if s.gap_s is None else f"{s.gap_s:.0f}"
        guess = lg.first_drive(p.kept.get(imei, []))
        out.write(
            f"{imei:16} {_fmt(s.first_legacy):19} {_fmt(s.last_legacy):19} {_fmt(s.rada_first):19} {gap:>7} "
            f"{a.plate or '-':10} {_fmt(a.added_at):19} {_fmt(a.commissioned_at):19} {_fmt(guess)}\n"
        )


def render(p: lg.Plan, allowed: dict[str, lg.Allowed], dry_run: bool, out: TextIO) -> None:
    w = out.write
    w(
        f"{'imei':16} {'day (UTC)':10} {'legacy':>7} {'to import':>9} {'imported':>8} {'duplicates':>10} "
        f"{'rejects':>7} {'in Rada':>7}  ok\n"
    )
    for (imei, day), d in sorted(p.days.items(), key=lambda kv: (kv[0][0], kv[0][1] or datetime.min.date())):
        w(
            f"{imei:16} {day or '-'!s:10} {d.legacy:7} {d.pending:9} {d.imported:8} {d.duplicates:10} "
            f"{d.rejects:7} {d.past_seam:7}  {'yes' if d.balanced else 'NO'}\n"
        )
    t = p.totals()
    w(f"{'total':27} {t.legacy:7} {t.pending:9} {t.imported:8} {t.duplicates:10} {t.rejects:7} {t.past_seam:7}\n")
    w(f"unreadable lines (no IMEI): {p.unreadable}\n\n")
    render_seams(p, allowed, out)
    if not p.balanced:
        verdict = "NOT BALANCED: a row above does not add up"
    elif p.unsent and not dry_run:
        verdict = f"{p.unsent} records were not sent; run it again to finish, a rerun stores nothing twice"
    else:
        verdict = "every legacy line is accounted for"
    w(f"\n{'dry run, nothing written' if dry_run else 'imported'}; {verdict}\n")


def cmd_import(args: argparse.Namespace) -> int:
    if not args.dry_run:
        if args.seam:
            raise RuntimeError("the import takes each seam from Rada; --seam is for --dry-run only")
        return _as_super(import_into)(args)
    parsed = _parsed(args)
    seams = dict(args.seam or [])
    p = lg.plan(parsed, {imei: seams.get(imei) for imei in parsed.imeis})
    render(p, _allowed(args), True, sys.stdout)
    return 0 if p.balanced else 1


async def import_into(args: argparse.Namespace, rada: PgLegacy, out: TextIO, err: TextIO | None = None) -> int:
    err = err or sys.stderr
    parsed = _parsed(args)
    p = lg.plan(parsed, {imei: await rada.seam(imei) for imei in parsed.imeis})
    batches = sum(len(b) for b in p.batches.values())
    err.write(
        f"storing {p.unsent} legacy records for {', '.join(p.batches) or 'no IMEI'} in {batches} batches as "
        f"{args.actor}; each batch is audited, and a rerun stores nothing twice\n"
    )
    try:
        await lg.run_import(p, rada, lambda imei, done, total: err.write(f"{imei}: batch {done} of {total}\n"))
    finally:
        render(p, _allowed(args), False, out)
    return 0 if p.balanced and not p.unsent else 1


def render_check(checks: list[lg.DayCheck], p: lg.Plan, out: TextIO) -> None:
    w = out.write
    w(
        f"{'imei':16} {'day (UTC)':10} {'legacy':>7} {'distinct':>8} {'in Rada':>7} {'native':>7} {'missing':>7}  "
        "ok   driven\n"
    )
    for c in checks:
        lines = p.days.get((c.imei, c.day), lg.DayCount()).legacy
        w(
            f"{c.imei:16} {c.day!s:10} {lines:7} {c.expected:8} {c.legacy:7} {c.native:7} {c.missing:7}  "
            f"{'yes' if c.ok else 'NO':4} {'yes' if c.driven else 'no'}\n"
        )
    w("\n")
    render_seams(p, {}, out)
    t, bad = p.totals(), [c for c in checks if not c.ok]
    if bad:
        missing, extra = sum(c.missing for c in bad if c.missing > 0), -sum(c.missing for c in bad if c.missing < 0)
        w(
            f"\nNOT PROVEN on {len(bad)} days: missing from Rada {missing}, legacy rows the files do not hold {extra}. "
            "Rerun the import for a missing record, and pass every archive for an extra row\n"
        )
    else:
        w(
            f"\nevery distinct legacy record before the seam is in Rada; the other lines are {t.duplicates} "
            f"retransmits, {t.rejects} rejects and {t.past_seam} records Rada stored itself past the seam, "
            f"with {p.unreadable} unreadable lines\n"
        )
    parked = [c for c in checks if c.expected and not c.driven]
    if parked:
        w(
            f"\nrecords but no driving (no {lg.DRIVE_RUN} records in a row at {lg.DRIVE_KMH} km/h or more) on "
            f"{len(parked)} days: "
            + ", ".join(f"{c.imei} {c.day} ({c.expected} records)" for c in parked)
            + "; check the vehicle was parked then\n"
        )


async def report(args: argparse.Namespace, rada: PgLegacy, out: TextIO) -> int:
    parsed = _parsed(args)
    p = lg.plan(parsed, {imei: await rada.seam(imei) for imei in parsed.imeis})
    checks = lg.check(p, {imei: await rada.day_counts(imei) for imei in parsed.imeis})
    render_check(checks, p, out)
    return 0 if p.balanced and all(c.ok for c in checks) else 1


async def link(args: argparse.Namespace, rada: PgLegacy, out: TextIO) -> int:
    """An open link moves the tracker's current link back; `--to` closes it instead, for a tracker Rada never
    linked, at the given time or, alone, just after its last legacy record, since a link's end is exclusive."""
    parsed = lg.parse_all(lg.read_lines(args.paths), datetime.now(UTC)).only([args.imei])
    kept = lg.plan(parsed, {args.imei: await rada.seam(args.imei)}).kept.get(args.imei, [])
    if not kept:
        raise RuntimeError(f"no legacy records for {args.imei} before its seam in the files given")
    start = args.start or lg.first_drive(kept)
    if start is None:
        raise RuntimeError(
            f"the records hold no driving ({lg.DRIVE_RUN} records in a row at {lg.DRIVE_KMH} km/h or more) to infer "
            "the install time from: pass --from"
        )
    end = kept[-1].time + timedelta(seconds=1) if args.end == LAST else args.end
    commissioned = args.commissioned or _allowed(args).get(args.imei, lg.Allowed(None, None, None)).commissioned_at
    inferred = " (the inferred install time; --from sets another)" if args.start is None else ""
    if end:
        span = f"until {_fmt(end)} UTC (exclusive), a closed link"
        trips = "live trips never read this span"
    else:
        span = "onward, moving its current link back"
        trips = "live trips carry on from the current link's start"
    out.write(
        f"links {args.imei} to vehicle {args.vehicle} from {_fmt(start)} UTC{inferred}, {span}, commissioned "
        f"{_fmt(commissioned)} UTC.\n{trips}; run `radactl zones auto --yes`, then `legacy replay`\n"
    )
    if not args.yes:
        out.write("nothing written; pass --yes to back-date it\n")
        return 1
    try:
        link_id = await rada.backdate_link(args.vehicle, args.imei, start, end, commissioned)
    except Conflict as e:
        if e.code != "already_backdated":
            raise
        out.write(f"already done: the link already starts at {_fmt(start)} UTC, so nothing changed\n")
        return 0
    out.write(f"back-dated: link {link_id}\n")
    return 0


def render_replay(vehicle: UUID, r: history.Replayed, out: TextIO) -> None:
    w, p = out.write, r.plan
    w(
        f"replays vehicle {vehicle} ({p.imei}) from {_fmt(p.from_at)} to {_fmt(p.until)} UTC (exclusive) into zone set "
        f"version {p.zones.version} under engine version {r.engine_version}\n"
        f"{'day (UTC)':10} {'positions':>9} {'trips':>5} {'done':>5} {'km':>7}\n"
    )
    for day, d in sorted(r.days.items()):
        w(f"{day!s:10} {d.positions:9} {d.trips:5} {d.done:5} {d.distance_m / 1000:7.1f}\n")
    t = r.total()
    w(f"{'total':10} {t.positions:9} {t.trips:5} {t.done:5} {t.distance_m / 1000:7.1f}\n")


async def replay(args: argparse.Namespace, side: history.PgHistory, out: TextIO, err: TextIO | None = None) -> int:
    err = err or sys.stderr
    r = await history.replay(
        side,
        args.vehicle,
        V2(await side.thresholds()),
        progress=lambda n, upto: err.write(f"read {n} positions to {_fmt(upto)}\n"),
    )
    render_replay(args.vehicle, r, out)
    if not args.yes:
        out.write(f"nothing written; pass --yes to write these {len(r.trips)} trips as history\n")
        return 1
    await history.write(side, args.vehicle, r)
    out.write(
        f"wrote {r.written} history trips, kept out of expected takings and payment alerts; a rerun with the same "
        "zones rewrites the same trips\n"
    )
    return 0


def _as_super(fn, side=PgLegacy):
    async def connected(args: argparse.Namespace, db: Db, s: Settings) -> int:
        return await fn(args, side(db, args.actor), sys.stdout)

    def checked(args: argparse.Namespace) -> int:
        if args.actor is None:
            raise RuntimeError("this writes or reads Rada as a super: pass --actor with your staff user id")
        return run(connected, REFUSALS)(args)

    return checked


def cmd_zones(args: argparse.Namespace) -> int:
    parsed = lg.parse_all(lg.read_lines(args.paths), datetime.now(UTC))
    recs = [
        r
        for r in parsed.records.get(args.imei, [])
        if (args.after is None or r.time >= args.after) and (args.before is None or r.time < args.before)
    ]
    if not recs:
        print(f"no readable records for {args.imei}", file=sys.stderr)
        return 1
    places = lg.suggest_zones(recs, args.k, args.radius)
    print(
        f"draft zones for {args.imei} from {len(recs)} records, {args.radius} m each, longest still first; review, "
        "`radactl zones auto` names and publishes the tenant's zones"
    )
    print(f"{'rank':4} {'lat':>9} {'lon':>9} {'still h':>7} {'night h':>7} {'days':>4} when")
    night = max(places, key=lambda p: p.night_s) if places else None
    for i, p in enumerate(places, 1):
        when = "mostly nights" if p.mostly_nights else "mostly daytime"
        spot = ", the overnight spot" if p is night and p.night_s else ""
        print(
            f"{i:4} {p.lat:9.5f} {p.lon:9.5f} {p.still_s / 3600:7.1f} {p.night_s / 3600:7.1f} {p.days:4} {when}{spot}"
        )
    print(
        f"night is {dwell.NIGHT_FROM}:00 to {dwell.NIGHT_UNTIL:02}:00 Nairobi time; the overnight spot may not be a "
        "terminus"
    )
    return 0


def add_legacy_commands(sub: argparse._SubParsersAction, handlers: dict) -> None:
    files = argparse.ArgumentParser(add_help=False)
    files.add_argument(
        "paths", nargs="+", type=Path, help="records.jsonl and its records.jsonl-* archives, plain or .gz"
    )
    files.add_argument("--imei", type=_imei, action="append", help="only this IMEI; repeat for more, default all")
    files.add_argument("--allowed", type=Path, help="a copy of the legacy fmb.db, or its allowed-table CSV")
    actor = argparse.ArgumentParser(add_help=False)
    actor.add_argument("--actor", type=UUID, help="your staff user id, a super; checked and audited as that user")
    lg_ = sub.add_parser("legacy", help="bring the legacy listener's history into Rada")
    acts = lg_.add_subparsers(dest="action", required=True)
    imp = acts.add_parser(
        "import", parents=[files, actor], help="store records.jsonl and its archives; --dry-run prints the plan"
    )
    imp.add_argument(
        "--dry-run",
        action="store_true",
        help="write nothing, print the reconciliation; the real run must come within 60 days of the oldest record, "
        "since Rada rejects older times",
    )
    imp.add_argument(
        "--seam",
        type=_seam,
        action="append",
        metavar="IMEI=TIME",
        help="with --dry-run, Rada's first own position for an IMEI; records at or after it are already in Rada",
    )
    acts.add_parser(
        "report", parents=[files, actor], help="after the import, check every legacy day against what Rada holds"
    )
    lnk = acts.add_parser(
        "link",
        parents=[actor],
        help="back-date a vehicle's link to when the tracker went in; after the import, and zones are not needed yet",
    )
    lnk.add_argument("paths", nargs="+", type=Path, help="the same files the import read")
    lnk.add_argument("--vehicle", type=UUID, required=True)
    lnk.add_argument("--imei", type=_imei, required=True)
    lnk.add_argument(
        "--from",
        dest="start",
        type=_time,
        help=f"the install time; default the first {lg.DRIVE_RUN} records in a row at {lg.DRIVE_KMH} km/h or more",
    )
    lnk.add_argument(
        "--to",
        dest="end",
        type=_end,
        nargs="?",
        const=LAST,
        help="close the link at this time (exclusive), or alone just after the last legacy record; default open",
    )
    when = lnk.add_mutually_exclusive_group()
    when.add_argument("--commissioned", type=_time, help="when the tracker was commissioned")
    when.add_argument("--allowed", type=Path, help="take the commissioned time from the legacy fmb.db or its CSV")
    lnk.add_argument("--yes", action="store_true", help="back-date it; without this it only says what it would do")
    rep = acts.add_parser(
        "replay",
        parents=[actor],
        help="turn a vehicle's back-dated span into history trips on the trip engine's thresholds in force; after "
        "`legacy link` and `radactl zones auto --yes`",
    )
    rep.add_argument("--vehicle", type=UUID, required=True)
    rep.add_argument("--yes", action="store_true", help="write the trips; without this it only prints them")
    zon = acts.add_parser("zones", help="print a draft zone set from where a vehicle dwells")
    zon.add_argument("paths", nargs="+", type=Path)
    zon.add_argument("--imei", required=True)
    zon.add_argument("--k", type=int, default=6, help="how many zones, default 6")
    zon.add_argument("--radius", type=int, default=150, help="each zone's radius in metres, default 150")
    zon.add_argument("--after", type=_time, help="use only records at or after this time, such as the install")
    zon.add_argument("--before", type=_time, help="use only records before this time")
    handlers[("legacy", "import")] = cmd_import
    handlers[("legacy", "report")] = _as_super(report)
    handlers[("legacy", "link")] = _as_super(link)
    handlers[("legacy", "replay")] = _as_super(replay, history.PgHistory)
    handlers[("legacy", "zones")] = cmd_zones
