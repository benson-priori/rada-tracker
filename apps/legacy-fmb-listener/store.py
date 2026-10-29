import json
import os
import re
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
create table if not exists devices(
    imei text primary key,
    first_seen text not null,
    last_seen text not null,
    peer text,
    online integer not null default 0
);
create table if not exists commands(
    id integer primary key,
    imei text not null,
    command text not null,
    status text not null default 'queued',
    source text,
    created_at text not null,
    sent_at text,
    answered_at text,
    response text
);
create index if not exists commands_queue on commands(imei, status, id);
create table if not exists allowed(
    imei text primary key,
    plate text,
    added_at text not null,
    commissioned_at text
);
create table if not exists rejected(
    imei text primary key,
    attempts integer not null,
    first_seen text not null,
    last_seen text not null,
    peer text
);
create table if not exists latest(
    imei text primary key,
    time text not null,
    lat real,
    lon real,
    sats integer,
    speed integer,
    ignition integer,
    io text,
    received text not null
);
create table if not exists events(
    id integer primary key,
    imei text not null,
    time text not null,
    kind text not null,
    value integer,
    received text not null
);
create index if not exists events_by_imei on events(imei, kind, id);
"""

QUEUED, SENT, ANSWERED, TIMEOUT, EXPIRED, CANCELLED = (
    "queued", "sent", "answered", "timeout", "expired", "cancelled",
)
MAX_COMMAND = 1000
SECRET_PARAMS = ("3003", "3004", "802")
SECRET_VALUE = re.compile(r"(?<!\d)(%s)(:|\s+Value:)([^;\s]+)" % "|".join(SECRET_PARAMS))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def redact(text):
    """Mask SMS login/password and Bluetooth PIN values in setparam text and tracker answers."""
    return SECRET_VALUE.sub(r"\1\2***", text) if text else text


def default_path():
    return os.environ.get("FMB_DB") or os.path.join(os.environ.get("STATE_DIRECTORY", "."), "fmb.db")


def connect(path=None):
    con = sqlite3.connect(path or default_path(), timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.create_function("redact", 1, redact, deterministic=True)
    con.execute("pragma journal_mode=wal")
    con.execute("pragma busy_timeout=10000")
    con.executescript(SCHEMA)
    return con


def device_seen(con, imei, peer, online=True):
    t = now()
    con.execute(
        "insert into devices(imei, first_seen, last_seen, peer, online) values(?,?,?,?,?) "
        "on conflict(imei) do update set last_seen=excluded.last_seen, peer=excluded.peer, online=excluded.online",
        (imei, t, t, peer, int(online)),
    )


def device_offline(con, imei, peer):
    con.execute("update devices set online=0 where imei=? and peer=?", (imei, peer))


def enqueue(con, imei, command, source="cli"):
    command = command.strip()
    if not command or len(command) > MAX_COMMAND or not (command.isascii() and command.isprintable()):
        raise ValueError("command must be 1-%d printable ASCII characters" % MAX_COMMAND)
    cur = con.execute(
        "insert into commands(imei, command, source, created_at) values(?,?,?,?)",
        (imei, command, source, now()),
    )
    return cur.lastrowid


def queued_commands(con, imei):
    rows = con.execute(
        "select command from commands where imei=? and status in (?,?)", (imei, QUEUED, SENT)
    ).fetchall()
    return {row["command"] for row in rows}


def next_queued(con, imei):
    return con.execute(
        "select id, command from commands where imei=? and status=? order by id limit 1", (imei, QUEUED)
    ).fetchone()


def mark_sent(con, cid):
    con.execute(
        "update commands set status=?, sent_at=?, command=redact(command) where id=? and status=?",
        (SENT, now(), cid, QUEUED),
    )


def mark_answered(con, cid, response):
    con.execute(
        "update commands set status=?, answered_at=?, response=? where id=? and status=?",
        (ANSWERED, now(), redact(response), cid, SENT),
    )


def mark_timeout(con, cid):
    con.execute("update commands set status=? where id=? and status=?", (TIMEOUT, cid, SENT))


def expire_queued(con, older_than_iso):
    con.execute(
        "update commands set status=?, command=redact(command) where status=? and created_at<?",
        (EXPIRED, QUEUED, older_than_iso),
    )


def cancel(con, cid):
    return con.execute(
        "update commands set status=?, command=redact(command) where id=? and status=?", (CANCELLED, cid, QUEUED)
    ).rowcount


def scrub_history(con):
    """Mask secrets in rows written before redaction existed. Queued rows keep theirs until sent."""
    return con.execute(
        "update commands set command=case when status=? then command else redact(command) end, "
        "response=redact(response) "
        "where (status!=? and command!=redact(command)) or response!=redact(response)",
        (QUEUED, QUEUED),
    ).rowcount


def get(con, cid):
    return con.execute("select * from commands where id=?", (cid,)).fetchone()


def luhn_ok(imei):
    if len(imei) != 15 or not imei.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(imei)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def allow(con, imei, plate=None):
    if not luhn_ok(imei):
        raise ValueError(f"{imei} is not a valid 15-digit IMEI (check digit wrong); re-read the label")
    con.execute(
        "insert into allowed(imei, plate, added_at) values(?,?,?) "
        "on conflict(imei) do update set plate=coalesce(excluded.plate, allowed.plate)",
        (imei, plate, now()),
    )
    con.execute("delete from rejected where imei=?", (imei,))


def is_allowed(con, imei):
    return con.execute("select 1 from allowed where imei=?", (imei,)).fetchone() is not None


def note_rejected(con, imei, peer):
    t = now()
    con.execute(
        "insert into rejected(imei, attempts, first_seen, last_seen, peer) values(?,1,?,?,?) "
        "on conflict(imei) do update set attempts=attempts+1, last_seen=excluded.last_seen, peer=excluded.peer",
        (imei, t, t, peer),
    )


def save_records(con, imei, records):
    if not records:
        return
    received = now()
    row = con.execute("select ignition from latest where imei=?", (imei,)).fetchone()
    ignition = row["ignition"] if row else None
    for rec in sorted(records, key=lambda r: r["time"]):
        value = rec["io"].get("239")
        if value is not None and value != ignition:
            con.execute(
                "insert into events(imei, time, kind, value, received) values(?,?,?,?,?)",
                (imei, rec["time"], "ignition", value, received),
            )
            ignition = value
    last = max(records, key=lambda r: r["time"])
    con.execute(
        "insert into latest(imei, time, lat, lon, sats, speed, ignition, io, received) values(?,?,?,?,?,?,?,?,?) "
        "on conflict(imei) do update set time=excluded.time, lat=excluded.lat, lon=excluded.lon, "
        "sats=excluded.sats, speed=excluded.speed, ignition=excluded.ignition, io=excluded.io, "
        "received=excluded.received where excluded.time >= latest.time",
        (imei, last["time"], last["lat"], last["lon"], last["sats"], last["speed"], ignition,
         json.dumps(last["io"]), received),
    )


def mark_commissioned(con, imei):
    con.execute("update allowed set commissioned_at=? where imei=?", (now(), imei))
