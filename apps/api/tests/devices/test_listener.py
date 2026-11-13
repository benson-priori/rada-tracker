import asyncio
import logging
import secrets
import struct
import time
from datetime import timedelta

import pytest

from rada.devices import codec
from rada.devices.listener import Limits, Listener
from rada.devices.memory_store import ANSWERED, EXPIRED, QUEUED, SENT, TIMEOUT, MemoryDeviceStore
from tests.devices.test_codec import CODEC8, CODEC8E, GETINFO, GETINFO_REPLY, codec12_reply

IMEI = "354002395635202"
OTHER = "354002395635999"


def imei_packet(imei):
    return struct.pack(">H", len(imei)) + imei.encode()


async def wait_for(predicate, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return False


class Harness:
    def __init__(self, store, listener):
        self.store = store
        self.listener = listener
        self.conns = []

    async def connect(self, imei=IMEI):
        r, w = await asyncio.open_connection("127.0.0.1", self.listener.bound_port)
        self.conns.append(w)
        w.write(imei_packet(imei))
        return r, w, await r.readexactly(1)

    async def close(self):
        for w in self.conns:
            w.close()
        await self.listener.close()


@pytest.fixture
async def h():
    store = MemoryDeviceStore(allowed={IMEI, OTHER})
    listener = Listener(store, Limits(poll_seconds=0.05, max_conn_per_ip=50), "127.0.0.1", 0)
    await listener.start()
    harness = Harness(store, listener)
    try:
        yield harness
    finally:
        await harness.close()


async def test_known_imei_gets_record_ack_and_record_is_saved(h):
    r, w, ok = await h.connect()
    assert ok == b"\x01"
    w.write(CODEC8)
    assert await r.readexactly(4) == b"\x00\x00\x00\x01"
    imei, rec = h.store.positions[-1]
    assert imei == IMEI and rec["time"] == "2019-06-10T10:04:46+00:00"
    assert h.store.raw[-1][2] == CODEC8[8:-4]
    assert IMEI in h.store.online
    assert h.listener.stats["records"] == 1


async def test_unknown_imei_rejected_and_logged(h):
    r, w, ok = await h.connect("111111111111111")
    assert ok == b"\x00"
    assert await r.read() == b""
    assert h.store.rejected["111111111111111"]["attempts"] == 1
    assert h.listener.stats["rejected_imei"] == 1


async def test_non_digit_imei_rejected_without_store_call(h):
    r, w, ok = await h.connect("35400239563520x")
    assert ok == b"\x00"
    assert h.store.rejected == {}


async def test_bad_crc_gets_no_ack_and_drops(h):
    r, w, ok = await h.connect()
    w.write(CODEC8[:-1] + b"\x00")
    assert await r.read() == b""
    assert h.store.positions == []
    assert h.listener.stats["dropped_bad_packet"] == 1


async def test_replayed_packet_is_acked_but_not_stored_twice(h):
    r, w, ok = await h.connect()
    w.write(CODEC8)
    await r.readexactly(4)
    w.write(CODEC8)
    assert await r.readexactly(4) == b"\x00\x00\x00\x01"
    assert len(h.store.positions) == 1
    assert h.listener.stats["duplicates"] == 1


async def test_codec8e_is_acked(h):
    r, w, ok = await h.connect()
    w.write(CODEC8E)
    assert await r.readexactly(4) == b"\x00\x00\x00\x01"


async def test_store_failure_means_no_ack_and_connection_dropped(h):
    r, w, ok = await h.connect()
    h.store.fail_ingest = True
    w.write(CODEC8)
    assert await r.read() == b""
    assert h.store.positions == []
    assert h.listener.stats["dropped_error"] == 1
    assert IMEI not in h.store.online


async def test_queued_command_is_sent_and_answer_stored(h):
    r, w, ok = await h.connect()
    assert await wait_for(lambda: IMEI in h.listener.sessions)
    cid = h.store.enqueue(IMEI, "getinfo")
    await h.listener.dispatch_once()
    assert await r.readexactly(len(GETINFO)) == GETINFO
    assert h.store.status(cid) == SENT
    w.write(GETINFO_REPLY)
    assert await wait_for(lambda: h.store.status(cid) == ANSWERED)
    assert h.store.commands[cid]["response"].startswith("INI:2019/7/22")


async def test_a_tracker_secret_is_sent_and_stored_as_written_but_never_logged(h, caplog):
    secret = secrets.token_hex(4)
    text = f"setparam 3003:{secret};3004:{secret}"
    r, w, ok = await h.connect()
    assert await wait_for(lambda: IMEI in h.listener.sessions)
    cid = h.store.enqueue(IMEI, text)
    with caplog.at_level(logging.INFO, logger="rada.listener"):
        await h.listener.dispatch_once()
        sent = codec.codec12_command(text)
        assert await r.readexactly(len(sent)) == sent
        session = h.listener.sessions[IMEI]
        await session.answer(h.store, f"Param ID:3004 Value:{secret}")
        await session.answer(h.store, f"Param ID:802 Value:{secret}")
    assert h.store.commands[cid]["response"] == f"Param ID:3004 Value:{secret}"
    assert secret not in caplog.text
    assert "setparam 3003:***;3004:***" in caplog.text and "Param ID:802 Value:***" in caplog.text


async def test_one_command_in_flight_at_a_time(h):
    r, w, ok = await h.connect()
    assert await wait_for(lambda: IMEI in h.listener.sessions)
    first = h.store.enqueue(IMEI, "getinfo")
    second = h.store.enqueue(IMEI, "getgps")
    await h.listener.dispatch_once()
    await h.listener.dispatch_once()
    await r.readexactly(len(GETINFO))
    assert h.store.status(second) == QUEUED
    w.write(GETINFO_REPLY)
    assert await wait_for(lambda: h.store.status(first) == ANSWERED)
    await h.listener.dispatch_once()
    expected = codec.codec12_command("getgps")
    assert await r.readexactly(len(expected)) == expected


async def test_command_for_offline_tracker_waits_in_queue(h):
    cid = h.store.enqueue(OTHER, "getgps")
    await h.listener.dispatch_once()
    assert h.store.status(cid) == QUEUED


async def test_old_queued_command_expires(h):
    cid = h.store.enqueue(OTHER, "getgps")
    h.store.commands[cid]["created_at"] -= timedelta(hours=25)
    await h.listener.dispatch_once()
    assert h.store.status(cid) == EXPIRED


async def test_unanswered_command_times_out(h):
    r, w, ok = await h.connect()
    assert await wait_for(lambda: IMEI in h.listener.sessions)
    cid = h.store.enqueue(IMEI, "getver")
    await h.listener.dispatch_once()
    h.listener.sessions[IMEI].sent_at -= h.listener.limits.command_timeout + 1
    await h.listener.dispatch_once()
    assert h.store.status(cid) == TIMEOUT


async def test_disconnect_marks_offline_and_inflight_timeout(h):
    r, w, ok = await h.connect()
    assert await wait_for(lambda: IMEI in h.listener.sessions)
    cid = h.store.enqueue(IMEI, "getver")
    await h.listener.dispatch_once()
    w.close()
    assert await wait_for(lambda: IMEI not in h.listener.sessions)
    assert h.store.status(cid) == TIMEOUT
    assert IMEI not in h.store.online


async def test_second_session_for_same_imei_replaces_the_first(h):
    r1, w1, ok1 = await h.connect()
    assert await wait_for(lambda: IMEI in h.listener.sessions)
    r2, w2, ok2 = await h.connect()
    assert ok2 == b"\x01"
    assert await r1.read() == b""
    local = w2.get_extra_info("sockname")
    peer2 = f"{local[0]}:{local[1]}"
    assert await wait_for(lambda: h.listener.sessions[IMEI].peer == peer2)
    assert h.listener.stats["duplicate_session"] == 1
    w2.write(CODEC8)
    assert await r2.readexactly(4) == b"\x00\x00\x00\x01"
    assert IMEI in h.store.online


async def test_unsolicited_response_is_ignored(h):
    r, w, ok = await h.connect()
    w.write(GETINFO_REPLY)
    w.write(CODEC8)
    assert await r.readexactly(4) == b"\x00\x00\x00\x01"


async def test_per_ip_connection_cap():
    store = MemoryDeviceStore(allowed={IMEI})
    listener = Listener(store, Limits(max_conn_per_ip=2, poll_seconds=0.05), "127.0.0.1", 0)
    await listener.start()
    conns = []
    try:
        for _ in range(2):
            r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
            conns.append(w)
        assert await wait_for(lambda: listener.active == 2)
        r3, w3 = await asyncio.open_connection("127.0.0.1", listener.bound_port)
        conns.append(w3)
        assert await r3.read() == b""
        assert listener.stats["refused_limit"] == 1
    finally:
        for w in conns:
            w.close()
        await listener.close()


async def test_slow_handshake_is_dropped():
    store = MemoryDeviceStore(allowed={IMEI})
    listener = Listener(store, Limits(handshake_seconds=0.2, poll_seconds=0.05), "127.0.0.1", 0)
    await listener.start()
    try:
        r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
        assert await asyncio.wait_for(r.read(), 3) == b""
        w.close()
    finally:
        await listener.close()


async def test_boot_reset_times_out_commands_left_in_flight():
    store = MemoryDeviceStore(allowed={IMEI})
    cid = store.enqueue(IMEI, "getgps")
    await store.mark_command_sent(cid)
    store.online[IMEI] = "1.2.3.4:5"
    listener = Listener(store, Limits(poll_seconds=0.05), "127.0.0.1", 0)
    await listener.start()
    try:
        assert store.status(cid) == TIMEOUT
        assert store.online == {}
    finally:
        await listener.close()


async def test_ignition_edges_are_derived_once(h):
    on = {"time": "2026-01-01T05:00:00+00:00", "lat": 1.0, "lon": 36.0, "sats": 8, "speed": 0, "io": {"239": 1}}
    still_on = {**on, "time": "2026-01-01T05:01:00+00:00", "lat": 1.001}
    off = {**on, "time": "2026-01-01T05:02:00+00:00", "lat": 1.002, "io": {"239": 0}}
    await h.store.ingest_batch(IMEI, "p", b"", [still_on, on, off])
    assert [(e["time"], e["value"]) for e in h.store.events] == [(on["time"], 1), (off["time"], 0)]
    assert h.store.latest[IMEI]["ignition"] == 0


async def test_records_older_than_one_already_received_are_counted_across_packets_and_reconnects(h):
    from datetime import UTC, datetime

    from tests.devices.test_listener_pg import avl_body

    def at(minute: int) -> dict:
        return {"time": datetime(2026, 10, 23, 5, minute, tzinfo=UTC), "lat": -1.28, "lon": 36.82}

    async def send(w, r, *minutes: int) -> None:
        w.write(codec.frame(avl_body([at(m) for m in minutes])))
        await r.readexactly(4)

    r, w, _ = await h.connect()
    await send(w, r, 12, 10, 11)
    assert h.listener.stats["records_out_of_order"] == 0
    await send(w, r, 13, 9)
    assert h.listener.stats["records_out_of_order"] == 1
    w.close()

    r, w, _ = await h.connect()
    await send(w, r, 5, 6, 14)
    assert h.listener.stats["records_out_of_order"] == 3
    assert await wait_for(lambda: h.listener.stats["records"] == 8)


STOCKED = "89254021000000000112"
SWAPPED = "89254021000000000999"
PROBE = codec.codec12_command(codec.SIM_PROBE)


@pytest.fixture
async def probing():
    store = MemoryDeviceStore(allowed={IMEI, OTHER}, sims={IMEI: STOCKED})
    listener = Listener(store, Limits(poll_seconds=3600, max_conn_per_ip=50, probe_sim=True), "127.0.0.1", 0)
    await listener.start()
    harness = Harness(store, listener)
    try:
        yield harness
    finally:
        await harness.close()


async def probed(h, imei=IMEI):
    r, w, ok = await h.connect(imei)
    assert ok == b"\x01"
    assert await wait_for(lambda: imei in h.listener.sessions)
    await h.listener.dispatch_once()
    assert await r.readexactly(len(PROBE)) == PROBE
    return r, w


async def test_sim_probe_goes_before_queued_commands_and_a_matching_sim_is_attested(probing):
    h = probing
    cid = h.store.enqueue(IMEI, "getinfo")
    r, w = await probed(h)
    assert h.store.status(cid) == QUEUED
    w.write(codec12_reply(f"IMEI: {IMEI}, CCID: {STOCKED}"))
    assert await wait_for(lambda: h.listener.stats["sim_matched"] == 1)
    assert h.store.attested[IMEI] == STOCKED
    await h.listener.dispatch_once()
    assert await r.readexactly(len(GETINFO)) == GETINFO
    assert h.store.status(cid) == SENT


async def test_a_different_sim_is_flagged_and_the_tracker_keeps_reporting(probing):
    h = probing
    r, w = await probed(h)
    w.write(codec12_reply(f"IMEI: {IMEI}, CCID: {SWAPPED}"))
    assert await wait_for(lambda: h.listener.stats["sim_mismatch"] == 1)
    assert h.store.attested[IMEI] == SWAPPED and h.store.sims[IMEI] == STOCKED
    w.write(CODEC8)
    assert await r.readexactly(4) == b"\x00\x00\x00\x01"


async def test_a_tracker_with_no_sim_on_record_binds_the_one_it_reports(probing):
    h = probing
    r, w = await probed(h, OTHER)
    w.write(codec12_reply(f"IMEI: {OTHER}, CCID: {SWAPPED}"))
    assert await wait_for(lambda: h.listener.stats["sim_matched"] == 1)
    assert h.store.sims[OTHER] == SWAPPED


async def test_a_reply_naming_another_tracker_is_never_attested(probing):
    h = probing
    r, w = await probed(h)
    w.write(codec12_reply(f"IMEI: {OTHER}, CCID: {SWAPPED}"))
    assert await wait_for(lambda: h.listener.stats["sim_unreadable"] == 1)
    assert h.store.attested == {}
    assert not h.listener.sessions[IMEI].busy


async def test_an_unanswered_probe_times_out_and_the_queue_moves_on(probing):
    h = probing
    cid = h.store.enqueue(IMEI, "getinfo")
    r, w = await probed(h)
    h.listener.sessions[IMEI].sent_at -= h.listener.limits.command_timeout + 1
    await h.listener.dispatch_once()
    assert h.listener.stats["sim_probe_timeout"] == 1
    assert await r.readexactly(len(GETINFO)) == GETINFO
    assert h.store.status(cid) == SENT


async def test_the_probe_runs_once_per_session_and_again_after_a_reconnect(probing):
    h = probing
    r, w = await probed(h)
    w.write(codec12_reply(f"IMEI: {IMEI}, CCID: {STOCKED}"))
    assert await wait_for(lambda: h.listener.stats["sim_matched"] == 1)
    await h.listener.dispatch_once()
    assert not h.listener.sessions[IMEI].busy
    w.close()
    assert await wait_for(lambda: IMEI not in h.listener.sessions)
    await probed(h)


async def test_a_store_failure_on_attestation_keeps_the_session(probing):
    h = probing
    h.store.fail_attest = True
    r, w = await probed(h)
    w.write(codec12_reply(f"IMEI: {IMEI}, CCID: {STOCKED}"))
    assert await wait_for(lambda: h.listener.stats["sim_attest_failed"] == 1)
    w.write(CODEC8)
    assert await r.readexactly(4) == b"\x00\x00\x00\x01"


def test_the_production_listener_probes_the_sim():
    from types import SimpleNamespace

    from rada.devices.main import limits_from

    s = SimpleNamespace(
        listener_max_conn=1,
        listener_max_conn_per_ip=1,
        listener_handshake_seconds=1.0,
        listener_idle_seconds=1.0,
        listener_command_timeout=1.0,
        listener_command_ttl_hours=1.0,
    )
    assert limits_from(s).probe_sim is True
