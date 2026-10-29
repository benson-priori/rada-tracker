import re
import time

import credentials
import store

PARAM = re.compile(r"Param ID:\s*(\d+)\s+Value:\s*(.*)")
GPS = re.compile(r"GPS:(\d)\s+Sat:(\d+)\s+Lat:([-\d.]+)\s+Long:([-\d.]+)")
SETPARAM_MAX = 120
MIN_SATS = 4
LOCK_PARAMS = {"800": "0", "2010": "0"}


def standard(profile):
    """The profile plus the access lockdown every tracker gets: Bluetooth off, no second server."""
    return {**profile, **LOCK_PARAMS}


def load_profile(path):
    params = {}
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            key, sep, value = line.partition(":")
            if not sep or not key.strip().isdigit():
                raise ValueError(f"bad profile line: {raw.strip()}")
            params[key.strip()] = value.strip()
    return params


def setparam_commands(params):
    commands, chunk = [], []
    for key, value in params.items():
        item = f"{key}:{value}"
        if chunk and len("setparam " + ";".join(chunk + [item])) > SETPARAM_MAX:
            commands.append("setparam " + ";".join(chunk))
            chunk = []
        chunk.append(item)
    if chunk:
        commands.append("setparam " + ";".join(chunk))
    return commands


class Commission:
    def __init__(self, con, imei, plate, profile, out=print, sleep=time.sleep, clock=time.monotonic,
                 connect_timeout=600, step_timeout=300, command_timeout=90, poll=1.0, credentials_path=None):
        self.con = con
        self.imei = imei
        self.plate = plate
        self.profile = standard(profile)
        self.credentials_path = credentials_path
        self.out = out
        self.sleep = sleep
        self.clock = clock
        self.connect_timeout = connect_timeout
        self.step_timeout = step_timeout
        self.command_timeout = command_timeout
        self.poll = poll

    def say(self, step, text):
        self.out(f"[{step}/5] {text}")

    def command(self, text):
        return self.wait(store.enqueue(self.con, self.imei, text, source="commission"))

    def wait(self, cid):
        end = self.clock() + self.command_timeout
        while self.clock() < end:
            row = store.get(self.con, cid)
            if row["status"] == store.ANSWERED:
                return row["response"]
            if row["status"] in (store.TIMEOUT, store.EXPIRED, store.CANCELLED):
                return None
            self.sleep(self.poll)
        store.cancel(self.con, cid)
        return None

    def online(self):
        row = self.con.execute("select online, peer from devices where imei=?", (self.imei,)).fetchone()
        return row["peer"] if row and row["online"] else None

    def wait_online(self):
        start = self.clock()
        next_note = start + 60
        while self.clock() - start < self.connect_timeout:
            peer = self.online()
            if peer:
                self.say(2, f"Tracker connected from {peer} after {int(self.clock() - start)} s")
                return True
            if self.clock() >= next_note:
                self.out(f"      still waiting ({int(self.clock() - start)} s)...")
                next_note += 60
            self.sleep(self.poll)
        self.say(2, "FAILED: the tracker did not connect. Ask the installer to check:")
        self.out("      - the SIM has an active data bundle (try it in a phone)")
        self.out("      - the tracker has power (LEDs blinking) and is outside or near a window")
        self.out("      - in FOTA WEB, the configuration task for this IMEI has completed")
        return False

    def read_params(self, keys):
        values = {}
        for key in keys:
            answer = self.command(f"getparam {key}")
            m = PARAM.search(answer or "")
            values[key] = m.group(2).strip() if m and m.group(1) == key else None
        return values

    def check_profile(self):
        current = self.read_params(self.profile)
        wrong = {k: v for k, v in self.profile.items() if current.get(k) != v}
        if not wrong:
            self.say(3, f"Configuration matches the standard profile ({len(self.profile)} settings)")
            return True
        for key, value in wrong.items():
            self.out(f"      {key}: tracker has {current.get(key)!r}, standard is {value!r}")
        for cmd in setparam_commands(wrong):
            self.command(cmd)
        after = self.read_params(wrong)
        still = [k for k in wrong if after.get(k) != wrong[k]]
        if still:
            self.say(3, f"FAILED: could not set {', '.join(still)}")
            return False
        self.say(3, f"Configuration corrected ({len(wrong)} of {len(self.profile)} settings changed)")
        return True

    def lock_sms(self):
        cid = credentials.lock(self.con, self.imei, "commission", self.credentials_path)
        if not (self.wait(cid) or "").startswith("New value"):
            self.say(3, "FAILED: the tracker did not accept its SMS login and password")
            return False
        self.say(3, f"SMS commands locked with a random login and password (fmbctl credentials {self.imei})")
        return True

    def check_gps(self):
        start = self.clock()
        hinted = False
        while self.clock() - start < self.step_timeout:
            m = GPS.search(self.command("getgps") or "")
            if m and m.group(1) == "1" and int(m.group(2)) >= MIN_SATS:
                lat, lon = m.group(3), m.group(4)
                self.say(4, f"GPS fix with {m.group(2)} satellites at {lat}, {lon}")
                self.out(f"      https://maps.google.com/?q={lat},{lon}")
                return True
            if not hinted:
                sats = m.group(2) if m else "?"
                self.out(f"      no fix yet ({sats} satellites); the vehicle needs open sky, not a garage")
                hinted = True
            self.sleep(15 * self.poll)
        self.say(4, "FAILED: no GPS fix. Move the vehicle into open sky and run commission again")
        return False

    def last_event_id(self):
        row = self.con.execute("select max(id) m from events where imei=?", (self.imei,)).fetchone()
        return row["m"] or 0

    def wait_ignition(self, value, after_id):
        start = self.clock()
        while self.clock() - start < self.step_timeout:
            row = self.con.execute(
                "select id from events where imei=? and kind='ignition' and value=? and id>? order by id limit 1",
                (self.imei, value, after_id),
            ).fetchone()
            if row:
                return row["id"]
            self.sleep(self.poll)
        return None

    def check_ignition(self):
        row = self.con.execute("select ignition from latest where imei=?", (self.imei,)).fetchone()
        steps = [(0, "OFF"), (1, "ON"), (0, "OFF")] if row and row["ignition"] == 1 else [(1, "ON"), (0, "OFF")]
        mark = self.last_event_id()
        for value, word in steps:
            self.out(f"      >>> Ask the installer to switch the ignition {word} now <<<")
            mark = self.wait_ignition(value, mark)
            if mark is None:
                self.say(5, f"FAILED: ignition {word} was not seen. Check the ignition wire, then run again")
                return False
            self.out(f"      ignition {word} seen")
        self.say(5, "Ignition test passed")
        return True

    def run(self, skip_ignition=False):
        label = f"{self.imei} ({self.plate})" if self.plate else self.imei
        self.out(f"Commissioning {label}")
        store.allow(self.con, self.imei, self.plate)
        self.say(1, "IMEI allowed on the listener")
        if not self.wait_online() or not self.check_profile() or not self.lock_sms() or not self.check_gps():
            return False
        if skip_ignition:
            self.say(5, "Ignition test skipped")
        elif not self.check_ignition():
            return False
        store.mark_commissioned(self.con, self.imei)
        self.out(f"COMMISSIONED: {label} is live.")
        return True
