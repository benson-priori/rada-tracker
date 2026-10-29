import asyncio
import os
import struct
import tempfile
import threading
import time
import unittest

TMP = tempfile.mkdtemp()
os.environ.setdefault("FMB_IMEIS", "354002395635202")
os.environ.setdefault("FMB_OUT", os.path.join(TMP, "records.jsonl"))
os.environ.setdefault("FMB_DB", os.path.join(TMP, "fmb.db"))
os.environ.setdefault("FMB_SMS_CREDENTIALS", os.path.join(TMP, "sms.json"))

import contextlib
import io

import commission
import credentials
import fmbctl
import listener
import store

PROFILE = {"2004": "164.90.218.101", "2005": "5027", "2006": "0", "1000": "300"}


def with_check_digit(first14):
    for d in "0123456789":
        if store.luhn_ok(first14 + d):
            return first14 + d


def avl_packet(ignition, lat=-1.306952, lon=36.816833, sats=9):
    ts = int(time.time() * 1000)
    rec = struct.pack(">QBiihHBH", ts, 0, int(lon * 1e7), int(lat * 1e7), 1650, 0, sats, 0)
    rec += bytes([239, 1, 1, 239, ignition, 0, 0, 0])
    return listener.frame(bytes([0x08, 1]) + rec + bytes([1]))


def reply_packet(text):
    data = text.encode()
    return listener.frame(b"\x0c\x01\x06" + struct.pack(">I", len(data)) + data + b"\x01")


class FakeTracker:
    def __init__(self, loop, port, imei, params, gps="GPS:1 Sat:9 Lat:-1.306952 Long:36.816833 Alt:1651 Speed:0"):
        self.loop, self.port, self.imei, self.params, self.gps = loop, port, imei, dict(params), gps
        self.writer = None
        self.rejections = 0
        self.stop = False

    async def run(self):
        while not self.stop:
            r, w = await asyncio.open_connection("127.0.0.1", self.port)
            w.write(struct.pack(">H", len(self.imei)) + self.imei.encode())
            if await r.readexactly(1) == b"\x01":
                self.writer = w
                break
            self.rejections += 1
            w.close()
            await asyncio.sleep(0.05)
        w.write(avl_packet(0))
        while not self.stop:
            first = await r.readexactly(4)
            if first != b"\x00\x00\x00\x00":
                continue
            length = struct.unpack(">I", await r.readexactly(4))[0]
            body = await r.readexactly(length)
            await r.readexactly(4)
            kind, text = listener.parse_codec12(body)
            w.write(reply_packet(self.answer(text)))

    def answer(self, text):
        verb, _, arg = text.partition(" ")
        if verb == "getparam":
            return f"Param ID:{arg} Value:{self.params.get(arg, '')}"
        if verb == "setparam":
            for pair in arg.split(";"):
                k, _, v = pair.partition(":")
                self.params[k] = v
            return "New value " + arg
        if verb == "getgps":
            return self.gps
        return "unknown"

    def ignition(self, value):
        self.loop.call_soon_threadsafe(self.writer.write, avl_packet(value))


class CommissionTests(unittest.TestCase):
    def setUp(self):
        listener.POLL_SECONDS = 0.02
        self.loop = asyncio.new_event_loop()
        ready = threading.Event()

        async def boot():
            listener.db = store.connect()
            listener.sessions.clear()
            self.server = await asyncio.start_server(listener.handle, "127.0.0.1", 0)
            self.port = self.server.sockets[0].getsockname()[1]
            self.dispatcher = asyncio.ensure_future(listener.dispatcher())
            ready.set()

        self.thread = threading.Thread(target=lambda: (self.loop.run_until_complete(boot()), self.loop.run_forever()))
        self.thread.daemon = True
        self.thread.start()
        ready.wait(5)
        self.con = store.connect()
        self.lines = []

    def tearDown(self):
        async def shutdown():
            self.server.close()
            for s in list(listener.sessions.values()):
                s.writer.close()
            tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        asyncio.run_coroutine_threadsafe(shutdown(), self.loop).result(5)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)
        self.loop.close()

    def start_tracker(self, imei, params, **kw):
        tracker = FakeTracker(self.loop, self.port, imei, params, **kw)
        asyncio.run_coroutine_threadsafe(tracker.run(), self.loop)
        return tracker

    def job(self, imei, tracker=None, **kw):
        def out(line):
            self.lines.append(line)
            if tracker and ">>>" in line:
                tracker.ignition(1 if " ON " in line else 0)
        opts = dict(out=out, connect_timeout=5, step_timeout=5, command_timeout=5, poll=0.02)
        opts.update(kw)
        return commission.Commission(self.con, imei, "KDA 482Q", PROFILE, **opts)

    def test_new_tracker_is_allowed_configured_and_commissioned(self):
        imei = with_check_digit("35400239563111")
        tracker = self.start_tracker(imei, {**PROFILE, "1000": "60"})
        end = time.time() + 5
        while not self.con.execute("select 1 from rejected where imei=?", (imei,)).fetchone() and time.time() < end:
            time.sleep(0.02)
        self.assertIsNotNone(self.con.execute("select 1 from rejected where imei=?", (imei,)).fetchone())

        self.assertTrue(self.job(imei, tracker).run(), "\n".join(self.lines))

        text = "\n".join(self.lines)
        self.assertIn("1000: tracker has '60', standard is '300'", text)
        self.assertIn("Configuration corrected (3 of 6 settings changed)", text)
        self.assertIn("SMS commands locked with a random login and password", text)
        self.assertIn("GPS fix with 9 satellites", text)
        self.assertIn("Ignition test passed", text)
        self.assertEqual(tracker.params["1000"], "300")
        self.assertEqual((tracker.params["800"], tracker.params["2010"]), ("0", "0"))
        entry = credentials.load()[imei]
        self.assertEqual((tracker.params["3003"], tracker.params["3004"]), (entry["login"], entry["password"]))
        self.assertEqual(credentials.state(self.con, entry), "applied")
        self.assertNotIn(entry["password"], text)
        row = self.con.execute("select plate, commissioned_at from allowed where imei=?", (imei,)).fetchone()
        self.assertEqual(row["plate"], "KDA 482Q")
        self.assertIsNotNone(row["commissioned_at"])
        self.assertIsNone(self.con.execute("select 1 from rejected where imei=?", (imei,)).fetchone())
        tracker.stop = True

    def test_matching_profile_is_left_alone(self):
        imei = with_check_digit("35400239563222")
        tracker = self.start_tracker(imei, commission.standard(PROFILE))
        self.assertTrue(self.job(imei, tracker).run(skip_ignition=True), "\n".join(self.lines))
        self.assertIn("Configuration matches the standard profile (6 settings)", "\n".join(self.lines))
        sent = [r["command"] for r in self.con.execute("select command from commands where imei=?", (imei,))]
        self.assertEqual([c for c in sent if c.startswith("setparam")], ["setparam 3003:***;3004:***"])
        tracker.stop = True

    def test_no_gps_fix_fails_commissioning(self):
        imei = with_check_digit("35400239563333")
        tracker = self.start_tracker(imei, PROFILE, gps="GPS:0 Sat:1 Lat:0 Long:0")
        self.assertFalse(self.job(imei, tracker, step_timeout=0.5).run(skip_ignition=True))
        self.assertIn("FAILED: no GPS fix", "\n".join(self.lines))
        self.assertIsNone(self.con.execute("select commissioned_at from allowed where imei=?", (imei,)).fetchone()[0])
        tracker.stop = True

    def test_tracker_that_never_connects_fails_with_hints(self):
        imei = with_check_digit("35400239563444")
        self.assertFalse(self.job(imei, connect_timeout=0.3).run())
        self.assertIn("SIM has an active data bundle", "\n".join(self.lines))

    def test_mistyped_imei_refused(self):
        bad = with_check_digit("35400239563555")
        bad = bad[:-1] + str((int(bad[-1]) + 1) % 10)
        with self.assertRaises(ValueError):
            self.job(bad).run()


class ProfileTests(unittest.TestCase):
    def test_setparam_commands_are_chunked(self):
        params = {str(3000 + i): "x" * 20 for i in range(10)}
        cmds = commission.setparam_commands(params)
        self.assertGreater(len(cmds), 1)
        self.assertTrue(all(len(c) <= commission.SETPARAM_MAX for c in cmds))
        joined = ";".join(c[len("setparam "):] for c in cmds)
        self.assertEqual(joined, ";".join(f"{k}:{v}" for k, v in params.items()))

    def test_profile_file_parsed(self):
        path = os.path.join(TMP, "profile.txt")
        with open(path, "w") as f:
            f.write("# comment\n2004:164.90.218.101\n\n1000:300  # keep-alive\n")
        self.assertEqual(commission.load_profile(path), {"2004": "164.90.218.101", "1000": "300"})

    def test_lockdown_overrides_any_profile(self):
        self.assertEqual(commission.standard({"800": "2", "1000": "300"}), {"800": "0", "1000": "300", "2010": "0"})


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "sms.json")
        self.con = store.connect(os.path.join(self.dir, "fmb.db"))
        self.addCleanup(self.con.close)
        self.imei = with_check_digit("35400239567777")

    def answer(self, cid, text="New value 3003:x;3004:y;"):
        store.mark_sent(self.con, cid)
        store.mark_answered(self.con, cid, text)

    def fmbctl(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch_env(FMB_SMS_CREDENTIALS=self.path):
            code = fmbctl.main(["--db", os.path.join(self.dir, "fmb.db"), *argv])
        return code, out.getvalue()

    def test_generated_values_fit_the_tracker(self):
        login, password = credentials.generate()
        self.assertEqual((len(login), len(password)), (5, 5))
        self.assertTrue(set(login + password) <= set(credentials.ALPHABET))

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_store_is_root_only(self):
        credentials.lock(self.con, self.imei, "test", self.path)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_pending_change_is_reused_and_applied_one_kept(self):
        first = credentials.lock(self.con, self.imei, "test", self.path)
        self.assertEqual(credentials.lock(self.con, self.imei, "test", self.path), first)
        self.answer(first)
        self.assertEqual(credentials.lock(self.con, self.imei, "test", self.path), first)
        rotated = credentials.lock(self.con, self.imei, "test", self.path, rotate=True)
        self.assertNotEqual(rotated, first)
        entry = credentials.load(self.path)[self.imei]
        self.assertEqual(entry["previous"]["command"], first)
        self.assertEqual(credentials.state(self.con, entry), "pending")

    def test_failed_change_keeps_last_working_credentials_as_fallback(self):
        first = credentials.lock(self.con, self.imei, "test", self.path)
        self.answer(first)
        second = credentials.lock(self.con, self.imei, "test", self.path, rotate=True)
        store.cancel(self.con, second)
        credentials.lock(self.con, self.imei, "test", self.path)
        self.assertEqual(credentials.load(self.path)[self.imei]["previous"]["command"], first)

    def test_enrol_queues_lockdown_without_printing_secrets(self):
        profile = os.path.join(self.dir, "profile.txt")
        with open(profile, "w") as f:
            f.write("2004:164.90.218.101\n2005:5027\n")
        code, out = self.fmbctl("enrol", self.imei, "--profile", profile)
        self.assertEqual(code, 0)
        entry = credentials.load(self.path)[self.imei]
        self.assertNotIn(entry["password"], out)
        commands = [r["command"] for r in self.con.execute("select command from commands where imei=?", (self.imei,))]
        self.assertIn("setparam 2004:164.90.218.101;2005:5027;800:0;2010:0", commands)
        self.assertIn(f"setparam 3003:{entry['login']};3004:{entry['password']}", commands)
        code, out = self.fmbctl("credentials", self.imei)
        self.assertIn(f"password {entry['password']}  pending", out)

    def test_lock_and_history_do_not_echo_secrets(self):
        code, out = self.fmbctl("lock", self.imei)
        self.assertEqual(code, 0)
        password = credentials.load(self.path)[self.imei]["password"]
        code, history = self.fmbctl("history", self.imei)
        self.assertIn("setparam 800:0;2010:0", history)
        self.assertNotIn(password, out + history)


@contextlib.contextmanager
def patch_env(**values):
    saved = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
