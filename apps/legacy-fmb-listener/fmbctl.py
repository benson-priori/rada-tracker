import argparse
import os
import re
import sys
import time

import commission
import credentials
import store

FINAL = {store.ANSWERED, store.TIMEOUT, store.EXPIRED, store.CANCELLED}
PLATE = re.compile(r"^[A-Z0-9][A-Z0-9 -]{1,15}$")


def clean_imei(value):
    imei = (value or "").strip()
    if not store.luhn_ok(imei):
        raise ValueError("IMEI must be 15 digits with a valid check digit")
    return imei


def clean_plate(value):
    plate = (value or "").strip().upper()
    if not plate:
        return None
    if not PLATE.match(plate):
        raise ValueError("plate must be 2 to 16 characters of A-Z, 0-9, space or hyphen")
    return plate


def cmd_devices(con, args):
    rows = con.execute(
        "select a.imei, a.plate, a.commissioned_at, d.online, d.last_seen, d.peer, "
        "(select count(*) from commands c where c.imei=a.imei and c.status='queued') queued "
        "from allowed a left join devices d on d.imei=a.imei order by d.last_seen desc"
    ).fetchall()
    for r in rows:
        state = "online " if r["online"] else "offline"
        done = f"commissioned {r['commissioned_at']}" if r["commissioned_at"] else "not commissioned"
        print(f"{r['imei']}  {r['plate'] or '-':10}  {state}  last seen {r['last_seen'] or 'never'}  "
              f"{done}  queued {r['queued']}")


def cmd_rejected(con, args):
    for r in con.execute("select * from rejected order by last_seen desc").fetchall():
        print(f"{r['imei']}  {r['attempts']} attempt(s)  first {r['first_seen']}  last {r['last_seen']}  from {r['peer']}")


def cmd_allow(con, args):
    store.allow(con, args.imei, args.plate)
    print(f"{args.imei} allowed")


def cmd_enrol(con, args):
    imei, plate = clean_imei(args.imei), clean_plate(args.plate)
    already = store.is_allowed(con, imei)
    store.allow(con, imei, plate)
    queued, pending = [], store.queued_commands(con, imei)
    if not args.no_config:
        for text in commission.setparam_commands(commission.standard(commission.load_profile(args.profile))):
            if text not in pending:
                queued.append(store.enqueue(con, imei, text, source="enrol"))
    print(f"{imei} {'already allowed, details updated' if already else 'allowed'}"
          + (f" as {plate}" if plate else " with no plate"))
    if queued:
        print(f"{len(queued)} configuration command(s) queued, sent on the tracker's first connection")
    elif args.no_config:
        print("configuration not queued (--no-config)")
    else:
        print("configuration already queued, nothing added")
    if not args.no_config:
        credentials.lock(con, imei, "enrol")
        print(f"SMS login and password set up; read them with: fmbctl credentials {imei}")
    return 0


def cmd_lock(con, args):
    imei = clean_imei(args.imei)
    pending = store.queued_commands(con, imei)
    for text in commission.setparam_commands(commission.LOCK_PARAMS):
        if text not in pending:
            store.enqueue(con, imei, text, source="lock")
    cid = credentials.lock(con, imei, "lock", rotate=args.rotate)
    print(f"{imei}: Bluetooth off and second server off queued; SMS credentials command #{cid}. "
          f"Check with: fmbctl credentials {imei}")
    return 0


def cmd_credentials(con, args):
    entries = credentials.load()
    for imei in [args.imei] if args.imei else sorted(entries):
        entry = entries.get(imei)
        if entry is None:
            print(f"{imei}  no SMS credentials recorded")
            continue
        current = credentials.state(con, entry)
        print(f"{imei}  login {entry['login']}  password {entry['password']}  {current} (command #{entry['command']})")
        previous = entry.get("previous")
        if current != "applied" and previous:
            print(f"{imei}  until then the tracker still uses login {previous['login']}  password {previous['password']}")


def cmd_scrub(con, args):
    print(f"{store.scrub_history(con)} command row(s) masked")


def cmd_commission(con, args):
    profile = commission.load_profile(args.profile)
    job = commission.Commission(con, args.imei, args.plate, profile, connect_timeout=args.connect_timeout)
    return 0 if job.run(skip_ignition=args.skip_ignition) else 1


def cmd_send(con, args):
    cid = store.enqueue(con, args.imei, args.command, source="cli")
    print(f"#{cid} queued for {args.imei}: {store.redact(args.command)}")
    if args.wait <= 0:
        return 0
    deadline = time.monotonic() + args.wait
    shown = None
    while time.monotonic() < deadline:
        row = store.get(con, cid)
        if row["status"] != shown:
            shown = row["status"]
            if shown != store.QUEUED:
                print(f"#{cid} {shown}")
        if row["status"] in FINAL:
            if row["response"] is not None:
                print(row["response"])
            return 0 if row["status"] == store.ANSWERED else 1
        time.sleep(1)
    print(f"#{cid} still {shown} after {args.wait}s; it stays queued until the tracker connects. "
          f"Check later with: fmbctl history {args.imei}")
    return 2


def cmd_history(con, args):
    sql = "select * from commands"
    params = []
    if args.imei:
        sql += " where imei=?"
        params.append(args.imei)
    rows = con.execute(sql + " order by id desc limit ?", (*params, args.n)).fetchall()
    for r in reversed(rows):
        print(f"#{r['id']} {r['imei']} {r['created_at']} {r['status']:9} {store.redact(r['command'])}")
        if r["response"] is not None:
            print(f"    -> {r['response']}")


def cmd_cancel(con, args):
    if store.cancel(con, args.id):
        print(f"#{args.id} cancelled")
        return 0
    print(f"#{args.id} is not queued; only queued commands can be cancelled")
    return 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="fmbctl", description="Talk to Teltonika trackers through fmb-listener")
    p.add_argument("--db", help="database path (default: $FMB_DB or /var/lib/fmb-listener/fmb.db)")
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("devices", help="trackers seen, online state and queued commands")
    s = sub.add_parser("send", help="queue a command (e.g. getinfo, getgps, getver, cpureset)")
    s.add_argument("imei")
    s.add_argument("command")
    s.add_argument("--wait", type=int, default=90, help="seconds to wait for the answer (0 = don't wait)")
    h = sub.add_parser("history", help="recent commands and answers")
    h.add_argument("imei", nargs="?")
    h.add_argument("-n", type=int, default=20)
    c = sub.add_parser("cancel", help="cancel a queued command")
    c.add_argument("id", type=int)
    k = sub.add_parser("commission", help="allow, connect, configure, check GPS and ignition for a new tracker")
    k.add_argument("imei")
    k.add_argument("--plate")
    k.add_argument("--profile", default=os.environ.get("FMB_PROFILE", "/opt/fmb-listener/profile.txt"))
    k.add_argument("--skip-ignition", action="store_true", help="skip the ignition on/off test")
    k.add_argument("--connect-timeout", type=int, default=600)
    a = sub.add_parser("allow", help="let an IMEI connect without commissioning it")
    a.add_argument("imei")
    a.add_argument("--plate")
    e = sub.add_parser("enrol", help="allow an IMEI and queue its configuration, without waiting for it")
    e.add_argument("imei")
    e.add_argument("--plate")
    e.add_argument("--profile", default=os.environ.get("FMB_PROFILE", "/opt/fmb-listener/profile.txt"))
    e.add_argument("--no-config", action="store_true", help="allow the IMEI without queueing any setparam")
    sub.add_parser("rejected", help="trackers that tried to connect but are not allowed")
    lk = sub.add_parser("lock", help="queue Bluetooth off, second server off and a random SMS login/password")
    lk.add_argument("imei")
    lk.add_argument("--rotate", action="store_true", help="replace SMS credentials that are already applied")
    cr = sub.add_parser("credentials", help="show recorded SMS login/password")
    cr.add_argument("imei", nargs="?")
    sub.add_parser("scrub-history", help="mask SMS credentials and Bluetooth PINs in past command history")
    args = p.parse_args(argv)
    con = store.connect(args.db or os.environ.get("FMB_DB") or "/var/lib/fmb-listener/fmb.db")
    handler = {
        "devices": cmd_devices, "send": cmd_send, "history": cmd_history, "cancel": cmd_cancel,
        "commission": cmd_commission, "allow": cmd_allow, "enrol": cmd_enrol,
        "rejected": cmd_rejected, "lock": cmd_lock, "credentials": cmd_credentials, "scrub-history": cmd_scrub,
    }
    try:
        return handler[args.action](con, args) or 0
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"error: {e} (SMS credentials live in {credentials.default_path()}, readable by the fmb user only)",
              file=sys.stderr)
        return 1
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
