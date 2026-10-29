"""Per-tracker SMS login and password.

The tracker accepts SMS commands from anyone who knows its SIM number while 3003/3004
are empty. Each tracker gets random values, queued as a setparam over GPRS. The plain
values live only in a 0600 file owned by the fmb user (an operator needs them to text the
tracker when GPRS is down) and in the queued command until it is sent; logs and history
are redacted.
"""

import json
import os
import secrets

import store

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
LENGTH = 5
PENDING = (store.QUEUED, store.SENT)


def default_path():
    return os.environ.get("FMB_SMS_CREDENTIALS", "/var/lib/fmb-listener/sms-credentials.json")


def generate():
    return tuple("".join(secrets.choice(ALPHABET) for _ in range(LENGTH)) for _ in range(2))


def load(path=None):
    try:
        with open(path or default_path(), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save(entries, path=None):
    path = path or default_path()
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def state(con, entry):
    row = store.get(con, entry["command"])
    if row is None:
        return "unknown"
    if row["status"] == store.ANSWERED and (row["response"] or "").startswith("New value"):
        return "applied"
    return "pending" if row["status"] in PENDING else "not applied"


def lock(con, imei, source, path=None, rotate=False):
    """Queue a new SMS login/password for `imei` and record it; returns the command id.

    A pending change is reused, and an applied one is kept unless `rotate`."""
    entries = load(path)
    entry = entries.get(imei)
    previous = None
    if entry is not None:
        current = state(con, entry)
        if current == "pending" or (current == "applied" and not rotate):
            return entry["command"]
        previous = {k: v for k, v in entry.items() if k != "previous"} if current == "applied" else entry.get("previous")
    login, password = generate()
    cid = store.enqueue(con, imei, f"setparam 3003:{login};3004:{password}", source=source)
    entries[imei] = {"login": login, "password": password, "command": cid, "created_at": store.now(),
                     "previous": previous}
    try:
        save(entries, path)
    except OSError:
        store.cancel(con, cid)
        raise
    return cid
