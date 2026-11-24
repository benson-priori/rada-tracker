import argparse
import asyncio
import re
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

from rada.core.db import Db
from rada.core.errors import Forbidden
from rada.core.settings import settings
from rada.devices.admin import ICCID_PATTERN, Change, Correction, DeviceAdmin, swap


def _iccid(value: str) -> str:
    if not re.fullmatch(ICCID_PATTERN, value):
        raise argparse.ArgumentTypeError("an ICCID is 18 to 22 digits")
    return value


def _iccid_or_none(value: str) -> str | None:
    return None if value.lower() == "none" else _iccid(value)


def _plate_or_none(value: str) -> str | None:
    return None if value.lower() == "none" else value


def _fmt(t: datetime | None) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S") if t else "-"


async def _open() -> Db:
    s = settings()
    return await Db.connect(s.db_api_dsn, min_size=1, max_size=2, statement_timeout_ms=s.db_api_statement_timeout_ms)


async def _list(args, adm: DeviceAdmin):
    rows = await adm.list_devices(status=args.status, online=args.online, imei=args.imei)
    print(f"{'imei':16} {'model':7} {'status':9} {'online':6} {'plate':9} {'last seen':19} peer")
    for d in rows:
        online = "yes" if d.online else "no"
        flag = "  QUARANTINED" if d.quarantined else ""
        print(
            f"{d.imei:16} {d.model:7} {d.status:9} {online:6} {d.plate or '-':9} {_fmt(d.last_seen):19} "
            f"{d.peer or '-'}{flag}"
        )
    return 0


async def _show(args, adm: DeviceAdmin):
    d = await adm.device(args.imei)
    if d is None:
        print(f"{args.imei} is not in inventory", file=sys.stderr)
        return 1
    matches = {None: "- (no SIM reported yet)", True: "yes", False: "NO"}[d.sim_matches]
    for label, value in (
        ("imei", d.imei),
        ("model", d.model),
        ("firmware", d.firmware or "-"),
        ("profile", d.profile or "-"),
        ("status", d.status),
        ("tenant", d.tenant_id or "-"),
        ("plate", d.plate or "-"),
        ("online", "yes" if d.online else "no"),
        ("first seen", _fmt(d.first_seen)),
        ("last seen", _fmt(d.last_seen)),
        ("peer", d.peer or "-"),
        ("quarantined", "YES" if d.quarantined else "no"),
        ("inventory SIM", d.sim_iccid or "-"),
        ("reported SIM", d.attested_iccid or "-"),
        ("reported at", _fmt(d.attested_at)),
        ("SIM matches", matches),
        ("commissioned", _fmt(d.commissioned_at)),
        ("added", _fmt(d.created_at)),
    ):
        print(f"{label:14} {value}")
    return 0


async def _add(args, adm: DeviceAdmin):
    d = await adm.add_to_stock(args.imei, args.model, args.sim, args.plate)
    plate = f", plate {d.plate}" if d.plate else ""
    print(f"{d.imei} in stock as {d.model}{plate}")
    return 0


async def _rejected(args, adm: DeviceAdmin):
    print(f"{'imei':16} {'attempts':8} {'first seen':19} {'last seen':19} peer")
    for r in await adm.list_rejected():
        print(f"{r.imei:16} {r.attempts:8} {_fmt(r.first_seen):19} {_fmt(r.last_seen):19} {r.peer or '-'}")
    return 0


async def _commissioned(args, adm: DeviceAdmin):
    await adm.mark_commissioned(args.imei)
    print(f"{args.imei} marked commissioned")
    return 0


async def _clear_quarantine(args, adm: DeviceAdmin):
    if args.accept_iccid and args.expected_iccid is None:
        print("error: --accept-iccid needs --expected-iccid, the reported SIM `show` gave you", file=sys.stderr)
        return 2
    await adm.clear_quarantine(args.imei, args.accept_iccid, args.expected_iccid)
    sim = "; the SIM it reports is now the inventory SIM" if args.accept_iccid else ""
    print(f"{args.imei} out of quarantine{sim}")
    return 0


async def _apply(adm: DeviceAdmin, corrections: Sequence[Correction], reason: str) -> int:
    before = {c.imei: await adm.device(c.imei) for c in corrections}
    rows = await adm.correct_records(corrections, reason)
    reports = {None: "no SIM reported yet", True: "the SIM it reports"}
    unchanged = 0
    for d in rows:
        was = before.get(d.imei)
        same = was is not None and (was.sim_iccid, was.plate) == (d.sim_iccid, d.plate)
        unchanged += same
        reported = reports.get(d.sim_matches, f"it reports {d.attested_iccid}")
        print(f"{d.imei}: {'unchanged, ' if same else ''}SIM {d.sim_iccid or '-'} ({reported}), plate {d.plate or '-'}")
        if d.quarantined:
            print(f"  still quarantined: run `devices clear-quarantine {d.imei}` once it is trusted")
    if unchanged == len(rows):
        print(
            "nothing changed: every tracker already held what was asked (check the order of the values)",
            file=sys.stderr,
        )
    return 0


async def _correct(args, adm: DeviceAdmin):
    given = vars(args)
    changes = {}
    for field in ("sim", "plate"):
        if (field in given) != (f"expected_{field}" in given):
            print(f"error: --{field} needs --expected-{field}, the value `show` gave you", file=sys.stderr)
            return 2
        if field in given:
            changes[field] = Change(given[f"expected_{field}"], given[field])
    if not changes:
        print("error: give --sim or --plate, each with its --expected- value", file=sys.stderr)
        return 2
    return await _apply(adm, [Correction(args.imei, changes.get("sim"), changes.get("plate"))], args.reason)


async def _swap(args, adm: DeviceAdmin):
    if args.expected_sims is None and args.expected_plates is None:
        print("error: give --expected-sims, --expected-plates or both: what each tracker holds now", file=sys.stderr)
        return 2
    pair = swap(args.first, args.second, sims=args.expected_sims, plates=args.expected_plates)
    return await _apply(adm, pair, args.reason)


async def _send(args, adm: DeviceAdmin):
    cid = await adm.enqueue_command(args.imei, args.command)
    print(f"queued #{cid}: {args.command}")
    if args.wait <= 0:
        return 0
    end = time.monotonic() + args.wait
    while time.monotonic() < end:
        c = await adm.get_command(cid)
        if c.status == "answered":
            print(c.response)
            return 0
        if c.status in ("timeout", "expired", "cancelled"):
            print(f"command {c.status}", file=sys.stderr)
            return 1
        await asyncio.sleep(1)
    print("no answer yet; check later with: radactl devices commands --actor <your staff id>", file=sys.stderr)
    return 1


async def _commands(args, adm: DeviceAdmin):
    for c in await adm.list_commands(args.imei, args.n):
        print(f"#{c.id} {c.imei} {_fmt(c.created_at)} {c.status:9} {c.command}")
        if c.response:
            print(f"    -> {c.response[:200]}")
    return 0


async def _cancel(args, adm: DeviceAdmin):
    ok = await adm.cancel_command(args.id)
    print(f"#{args.id} cancelled" if ok else f"#{args.id} was not queued")
    return 0 if ok else 1


async def _positions(args, adm: DeviceAdmin):
    since = datetime.now(UTC) - timedelta(hours=args.hours)
    rows = (await adm.positions(args.imei, since))[-args.n :]
    print(f"{'time (UTC)':19} {'lat':11} {'lon':11} {'spd':3} {'sats':4} ign  io")
    for p in rows:
        flag = "  QUARANTINED" if p.quarantined else ""
        print(f"{_fmt(p.time):19} {p.lat:11.6f} {p.lon:11.6f} {p.speed:3} {p.sats:4} {p.ignition:4} {p.io}{flag}")
    if not rows:
        print("no positions in the window")
    return 0


def _as_actor(fn):
    """Every call runs as the staff user named by --actor, and the procedures decide whether that user may: an unknown,
    disabled or non-staff actor, or a role without the command's permission, is refused there and reported here."""

    async def run(args):
        db = await _open()
        try:
            return await fn(args, DeviceAdmin(db, args.actor))
        finally:
            await db.close()

    def sync(args):
        try:
            return asyncio.run(run(args))
        except Forbidden as e:
            print(f"error: actor {args.actor} may not run `devices {args.action}`: {e.code}", file=sys.stderr)
            return 1

    return sync


def add_device_commands(sub, handlers: dict) -> None:
    actor = argparse.ArgumentParser(add_help=False)
    actor.add_argument(
        "--actor", type=UUID, required=True, help="your staff user id; the call is checked and audited as that user"
    )
    dev = sub.add_parser("devices", help="tracker inventory, commands and positions")
    s = dev.add_subparsers(dest="action", required=True)
    ls = s.add_parser("list", parents=[actor], help="trackers in inventory with online state")
    ls.add_argument("--status", choices=["stock", "assigned", "online", "offline", "tamper", "retired"])
    ls.add_argument("--online", action="store_const", const=True)
    ls.add_argument("--imei", help="IMEI prefix")
    sh = s.add_parser("show", parents=[actor], help="one tracker in full: quarantine, inventory and reported SIM")
    sh.add_argument("imei")
    add = s.add_parser("add", parents=[actor], help="put a tracker into stock so it may connect")
    add.add_argument("imei")
    add.add_argument("--model", required=True, choices=["FMB140", "FMB150"])
    add.add_argument("--sim", help="ICCID, 18 to 22 digits")
    add.add_argument("--plate")
    s.add_parser("rejected", parents=[actor], help="trackers that tried to connect but are not in stock")
    com = s.add_parser("commissioned", parents=[actor], help="mark a tracker commissioned")
    com.add_argument("imei")
    cq = s.add_parser(
        "clear-quarantine", parents=[actor], help="trust a quarantined tracker again (positions stored stay flagged)"
    )
    cq.add_argument("imei")
    cq.add_argument(
        "--accept-iccid", action="store_true", help="make the SIM the tracker last reported the inventory SIM"
    )
    cq.add_argument(
        "--expected-iccid",
        type=_iccid,
        help="required with --accept-iccid: the reported SIM `show` gave you; refused if the tracker has reported "
        "another since",
    )
    reason = argparse.ArgumentParser(add_help=False)
    reason.add_argument("--reason", required=True, help="why, 1 to 200 characters; kept in the audit trail")
    guarded = (
        "Every value you change is checked against the one you read with `devices show` (give none for no value). If\n"
        "a tracker changed since, nothing is written and you read it again. A value already at its target is left\n"
        "alone, so repeating a call is safe. One audit row per tracker that changed. Quarantine is not touched: clear\n"
        "it with `devices clear-quarantine` once the tracker reports the SIM on record.\n\n"
    )
    cr = s.add_parser(
        "correct",
        parents=[actor, reason],
        help="correct one tracker's inventory SIM, plate or both, checked against what you read",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Correct one tracker's inventory SIM, plate or both.\n\n" + guarded,
        epilog="example:\n  radactl devices correct 354002395012527 --expected-plate 'KDM 295M' --plate 'KDM 259M' \\\n"
        "      --reason 'plate misread at fitting' --actor <your staff id>",
    )
    cr.add_argument("imei")
    cr.add_argument(
        "--sim", type=_iccid_or_none, default=argparse.SUPPRESS, help="the inventory SIM to set: an ICCID, or none"
    )
    cr.add_argument(
        "--expected-sim",
        type=_iccid_or_none,
        default=argparse.SUPPRESS,
        help="required with --sim: the inventory SIM `show` gave you, or none",
    )
    cr.add_argument("--plate", type=_plate_or_none, default=argparse.SUPPRESS, help="the plate to set, or none")
    cr.add_argument(
        "--expected-plate",
        type=_plate_or_none,
        default=argparse.SUPPRESS,
        help="required with --plate: the plate `show` gave you, or none",
    )
    sw = s.add_parser(
        "swap",
        parents=[actor, reason],
        help="give two trackers each other's inventory SIM, plate or both, in one step",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Give each of two trackers the other's inventory SIM, plate or both, in one transaction. This\n"
        "fixes SIMs crossed at fitting, which two one-tracker corrections cannot: a SIM is on one tracker only.\n\n"
        + guarded,
        epilog="example:\n  radactl devices swap 354002395012527 354002395012717 \\\n"
        "      --expected-sims <SIM of the first> <SIM of the second> \\\n"
        "      --reason 'SIMs crossed at fitting' --actor <your staff id>",
    )
    sw.add_argument("first", metavar="first", help="IMEI of one tracker")
    sw.add_argument("second", metavar="second", help="IMEI of the other tracker")
    sw.add_argument(
        "--expected-sims",
        nargs=2,
        type=_iccid_or_none,
        metavar=("FIRST", "SECOND"),
        help="swap SIMs: the inventory SIM each tracker holds now, in order, as `show` gave it (none if it has none)",
    )
    sw.add_argument(
        "--expected-plates",
        nargs=2,
        type=_plate_or_none,
        metavar=("FIRST", "SECOND"),
        help="swap plates: the plate each tracker holds now, in order, as `show` gave it (none if it has none)",
    )
    snd = s.add_parser("send", parents=[actor], help="queue a command (getinfo, getgps, getver, getparam 2004, ...)")
    snd.add_argument("imei")
    snd.add_argument("command")
    snd.add_argument("--wait", type=int, default=90, help="seconds to wait for the answer (0 = do not wait)")
    cm = s.add_parser("commands", parents=[actor], help="recent commands and answers")
    cm.add_argument("imei", nargs="?")
    cm.add_argument("-n", type=int, default=20)
    cn = s.add_parser("cancel", parents=[actor], help="cancel a queued command")
    cn.add_argument("id", type=int)
    pos = s.add_parser("positions", parents=[actor], help="recent positions for a tracker")
    pos.add_argument("imei")
    pos.add_argument("--hours", type=float, default=24)
    pos.add_argument("-n", type=int, default=50)
    for action, fn in (
        ("list", _list),
        ("show", _show),
        ("add", _add),
        ("rejected", _rejected),
        ("commissioned", _commissioned),
        ("clear-quarantine", _clear_quarantine),
        ("correct", _correct),
        ("swap", _swap),
        ("send", _send),
        ("commands", _commands),
        ("cancel", _cancel),
        ("positions", _positions),
    ):
        handlers[("devices", action)] = _as_actor(fn)
