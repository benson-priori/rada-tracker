import asyncio
import json
import os
import struct
import tempfile
import time
import unittest

TMP = tempfile.mkdtemp()
os.environ["FMB_IMEIS"] = "354002395635202"
os.environ["FMB_OUT"] = os.path.join(TMP, "records.jsonl")
os.environ["FMB_DB"] = os.path.join(TMP, "fmb.db")
os.environ["FMB_SMS_CREDENTIALS"] = os.path.join(TMP, "sms.json")

import fmbctl
import listener
import store

IMEI = "354002395635202"
CODEC8 = bytes.fromhex(
    "000000000000003608010000016B40D8EA30010000000000000000000000000000000105021503010101425E0F01F10000601A014E0000000000000000010000C7CF"
)
CODEC8E = bytes.fromhex(
    "000000000000004A8E010000016B412CEE000100000000000000000000000000000000010005000100010100010011001D00010010015E2C880002000B000000003544C87A000E000000001DD7E06A00000100002994"
)
GETINFO = bytes.fromhex("000000000000000F0C010500000007676574696E666F0100004312")
GETINFO_REPLY = bytes.fromhex(
    "00000000000000900C010600000088494E493A323031392F372F323220373A3232205254433A323031392F372F323220373A3533205253543A32204552523A312053523A302042523A302043463A302046473A3020464C3A302054553A302F302055543A3020534D533A30204E4F4750533A303A3330204750533A31205341543A302052533A332052463A36352053463A31204D443A30010000C78F"
)


def imei_packet(imei):
    return struct.pack(">H", len(imei)) + imei.encode()


def reply_packet(text):
    data = text.encode()
    return listener.frame(b"\x0c\x01\x06" + struct.pack(">I", len(data)) + data + b"\x01")


class RedactTests(unittest.TestCase):
    def test_setparam_and_answers_are_masked(self):
        cases = {
            "setparam 3003:abcde;3004:fghij;800:0": "setparam 3003:***;3004:***;800:0",
            "New value 3003:abcde;3004:fghij;": "New value 3003:***;3004:***;",
            "Param ID:3003 Value:XZYBH;3004:eCLjZ": "Param ID:3003 Value:***;3004:***",
            "Param ID:800 Value:2;802:5555;803:0": "Param ID:800 Value:2;802:***;803:0",
            "Param ID:802 Value:1234": "Param ID:802 Value:***",
        }
        for raw, masked in cases.items():
            self.assertEqual(store.redact(raw), masked)

    def test_empty_values_and_other_params_untouched(self):
        for text in ("Param ID:3003 Value:;3004:", "setparam 13003:x;2005:3003", "getparam 3003;3004", "", None):
            self.assertEqual(store.redact(text), text)

    def test_queued_secret_masked_once_it_leaves_the_queue(self):
        con = store.connect(os.path.join(tempfile.mkdtemp(), "fmb.db"))
        self.addCleanup(con.close)
        expired = store.enqueue(con, IMEI, "setparam 3004:aaaaa")
        cancelled = store.enqueue(con, IMEI, "setparam 3004:bbbbb")
        self.assertEqual(store.get(con, expired)["command"], "setparam 3004:aaaaa")
        store.cancel(con, cancelled)
        store.expire_queued(con, "9999")
        self.assertEqual(store.get(con, expired)["command"], "setparam 3004:***")
        self.assertEqual(store.get(con, cancelled)["command"], "setparam 3004:***")

    def test_scrub_history_masks_old_rows_but_not_the_queue(self):
        con = store.connect(os.path.join(tempfile.mkdtemp(), "fmb.db"))
        self.addCleanup(con.close)
        old = con.execute(
            "insert into commands(imei, command, status, created_at, response) values(?,?,?,?,?)",
            (IMEI, "setparam 3003:XZYBH;3004:eCLjZ", store.ANSWERED, store.now(), "New value 3003:XZYBH;3004:eCLjZ;"),
        ).lastrowid
        waiting = store.enqueue(con, "354002395630000", "setparam 3004:ccccc")
        self.assertGreaterEqual(store.scrub_history(con), 1)
        self.assertEqual(store.get(con, old)["command"], "setparam 3003:***;3004:***")
        self.assertEqual(store.get(con, old)["response"], "New value 3003:***;3004:***;")
        self.assertEqual(store.get(con, waiting)["command"], "setparam 3004:ccccc")
        self.assertEqual(store.scrub_history(con), 0)


class ParseTests(unittest.TestCase):
    def test_codec8_sample(self):
        self.assertEqual(listener.crc16(CODEC8[8:-4]), 0xC7CF)
        codec, recs = listener.parse_avl(CODEC8[8:-4])
        self.assertEqual(codec, 0x08)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["time"], "2019-06-10T10:04:46+00:00")
        self.assertEqual(recs[0]["io"]["21"], 3)
        self.assertEqual(recs[0]["io"]["78"], 0)

    def test_codec8e_sample(self):
        self.assertEqual(listener.crc16(CODEC8E[8:-4]), 0x2994)
        codec, recs = listener.parse_avl(CODEC8E[8:-4])
        self.assertEqual(codec, 0x8E)
        self.assertEqual(recs[0]["io"]["17"], 0x1D)
        self.assertEqual(recs[0]["io"]["14"], 0x1DD7E06A)

    def test_slim_keeps_ignition_odometer_and_event_signal(self):
        rec = {"time": "t", "priority": 0, "lon": 1.0, "lat": 2.0, "alt": 9, "angle": 3, "sats": 7,
               "speed": 4, "event_io": 252, "io": {"239": 1, "16": 500, "252": 1, "66": 12000, "21": 4}}
        self.assertEqual(listener.slim(rec), {
            "time": "t", "lat": 2.0, "lon": 1.0, "speed": 4, "angle": 3, "sats": 7, "event_io": 252,
            "io": {"239": 1, "16": 500, "252": 1},
        })

    def test_truncated_body_rejected(self):
        with self.assertRaises(ValueError):
            listener.parse_avl(CODEC8[8:-6])

    def test_codec12_command_matches_teltonika_sample(self):
        self.assertEqual(listener.codec12_command("getinfo"), GETINFO)

    def test_codec12_reply_sample(self):
        kind, text = listener.parse_codec12(GETINFO_REPLY[8:-4])
        self.assertEqual(kind, 0x06)
        self.assertTrue(text.startswith("INI:2019/7/22 7:22 RTC:"))
        self.assertTrue(text.endswith("MD:0"))

    def test_non_ascii_command_refused(self):
        con = store.connect()
        with self.assertRaises(ValueError):
            store.enqueue(con, IMEI, "getgpsé")
        with self.assertRaises(ValueError):
            store.enqueue(con, IMEI, "  ")


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        listener.db = store.connect()
        listener.sessions.clear()
        self.server = await asyncio.start_server(listener.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.conns = []

    async def asyncTearDown(self):
        for w in self.conns:
            w.close()
        self.server.close()
        await self.server.wait_closed()

    async def connect(self, imei=IMEI):
        r, w = await asyncio.open_connection("127.0.0.1", self.port)
        self.conns.append(w)
        w.write(imei_packet(imei))
        return r, w, await r.readexactly(1)

    async def wait_for(self, predicate, seconds=3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return True
            await asyncio.sleep(0.02)
        return False

    async def test_known_imei_gets_record_ack_and_record_is_saved(self):
        r, w, ok = await self.connect()
        self.assertEqual(ok, b"\x01")
        w.write(CODEC8)
        self.assertEqual(await r.readexactly(4), b"\x00\x00\x00\x01")
        with open(listener.OUT, encoding="utf-8") as f:
            last = json.loads(f.readlines()[-1])
        self.assertEqual(last["imei"], IMEI)
        self.assertEqual(last["time"], "2019-06-10T10:04:46+00:00")
        self.assertEqual(
            set(last), {"imei", "received", "time", "lat", "lon", "speed", "angle", "sats", "event_io", "io"}
        )
        self.assertEqual(last["io"], {"1": 1})
        row = listener.db.execute("select online from devices where imei=?", (IMEI,)).fetchone()
        self.assertEqual(row["online"], 1)
        latest = listener.db.execute("select io from latest where imei=?", (IMEI,)).fetchone()
        self.assertEqual(json.loads(latest["io"])["21"], 3)

    async def test_unknown_imei_rejected(self):
        r, w, ok = await self.connect("111111111111111")
        self.assertEqual(ok, b"\x00")
        self.assertEqual(await r.read(), b"")

    async def test_bad_crc_gets_no_ack(self):
        r, w, ok = await self.connect()
        w.write(CODEC8[:-1] + b"\x00")
        self.assertEqual(await r.read(), b"")

    async def test_queued_command_is_sent_and_answer_stored(self):
        r, w, ok = await self.connect()
        self.assertTrue(await self.wait_for(lambda: IMEI in listener.sessions))
        cid = store.enqueue(listener.db, IMEI, "getinfo")
        await listener.dispatch_once()
        self.assertEqual(await r.readexactly(len(GETINFO)), GETINFO)
        self.assertEqual(store.get(listener.db, cid)["status"], store.SENT)
        w.write(GETINFO_REPLY)
        self.assertTrue(await self.wait_for(lambda: store.get(listener.db, cid)["status"] == store.ANSWERED))
        self.assertTrue(store.get(listener.db, cid)["response"].startswith("INI:2019/7/22"))

    async def test_one_command_in_flight_at_a_time(self):
        r, w, ok = await self.connect()
        self.assertTrue(await self.wait_for(lambda: IMEI in listener.sessions))
        first = store.enqueue(listener.db, IMEI, "getinfo")
        second = store.enqueue(listener.db, IMEI, "getgps")
        await listener.dispatch_once()
        await listener.dispatch_once()
        await r.readexactly(len(GETINFO))
        self.assertEqual(store.get(listener.db, second)["status"], store.QUEUED)
        w.write(GETINFO_REPLY)
        self.assertTrue(await self.wait_for(lambda: store.get(listener.db, first)["status"] == store.ANSWERED))
        await listener.dispatch_once()
        self.assertEqual(await r.readexactly(len(listener.codec12_command("getgps"))), listener.codec12_command("getgps"))

    async def test_secret_reaches_tracker_but_not_log_or_history(self):
        r, w, ok = await self.connect()
        self.assertTrue(await self.wait_for(lambda: IMEI in listener.sessions))
        text = "setparam 3003:abcde;3004:fghij"
        cid = store.enqueue(listener.db, IMEI, text)
        with self.assertLogs("fmb", level="INFO") as logs:
            await listener.dispatch_once()
            self.assertEqual(await r.readexactly(len(listener.codec12_command(text))), listener.codec12_command(text))
            w.write(reply_packet("New value 3003:abcde;3004:fghij;"))
            self.assertTrue(await self.wait_for(lambda: store.get(listener.db, cid)["status"] == store.ANSWERED))
        row = store.get(listener.db, cid)
        self.assertEqual(row["command"], "setparam 3003:***;3004:***")
        self.assertEqual(row["response"], "New value 3003:***;3004:***;")
        self.assertFalse(any("abcde" in line or "fghij" in line for line in logs.output), logs.output)

    async def test_command_for_offline_tracker_waits_in_queue(self):
        cid = store.enqueue(listener.db, "354002395635999", "getgps")
        await listener.dispatch_once()
        self.assertEqual(store.get(listener.db, cid)["status"], store.QUEUED)

    async def test_unanswered_command_times_out(self):
        r, w, ok = await self.connect()
        self.assertTrue(await self.wait_for(lambda: IMEI in listener.sessions))
        cid = store.enqueue(listener.db, IMEI, "getver")
        await listener.dispatch_once()
        listener.sessions[IMEI].sent_at -= listener.COMMAND_TIMEOUT + 1
        await listener.dispatch_once()
        self.assertEqual(store.get(listener.db, cid)["status"], store.TIMEOUT)

    async def test_disconnect_marks_offline_and_inflight_timeout(self):
        r, w, ok = await self.connect()
        self.assertTrue(await self.wait_for(lambda: IMEI in listener.sessions))
        cid = store.enqueue(listener.db, IMEI, "getver")
        await listener.dispatch_once()
        w.close()
        self.assertTrue(await self.wait_for(lambda: IMEI not in listener.sessions))
        self.assertEqual(store.get(listener.db, cid)["status"], store.TIMEOUT)
        row = listener.db.execute("select online from devices where imei=?", (IMEI,)).fetchone()
        self.assertEqual(row["online"], 0)


class CliTests(unittest.TestCase):
    def test_cancel_only_queued(self):
        con = store.connect()
        cid = store.enqueue(con, "354002395635111", "getgps")
        self.assertEqual(fmbctl.main(["cancel", str(cid)]), 0)
        self.assertEqual(store.get(con, cid)["status"], store.CANCELLED)
        self.assertEqual(fmbctl.main(["cancel", str(cid)]), 1)

    def test_send_without_wait_queues(self):
        self.assertEqual(fmbctl.main(["send", "354002395635222", "getgps", "--wait", "0"]), 0)
        con = store.connect()
        row = con.execute("select * from commands where imei='354002395635222'").fetchone()
        self.assertEqual((row["command"], row["status"]), ("getgps", store.QUEUED))


if __name__ == "__main__":
    unittest.main()
