import asyncio
import struct
from datetime import UTC, datetime, timedelta

import pytest

from rada.devices import codec
from rada.devices.admin import DeviceAdmin
from rada.devices.listener import Limits, Listener
from rada.devices.pg_store import PgDeviceStore
from tests.devices.test_listener import imei_packet, wait_for
from tests.fleet.test_fleet_pg import BOOTSTRAP

IMEI = "352093081452251"
UNKNOWN = "352093081452269"


def avl_body(records: list[dict]) -> bytes:
    out = bytearray([codec.CODEC8, len(records)])
    for r in records:
        ts = int(r["time"].timestamp() * 1000)
        out += struct.pack(
            ">QBiihHBHB",
            ts,
            1,
            int(r["lon"] * 1e7),
            int(r["lat"] * 1e7),
            r.get("alt", 1650),
            r.get("angle", 0),
            r.get("sats", 9),
            r.get("speed", 0),
            r.get("event_io", 0),
        )
        io = r.get("io", {})
        out += struct.pack(">BB", len(io), len(io))
        for k, v in io.items():
            out += struct.pack(">BB", int(k), v)
        out += b"\x00\x00\x00"
    out.append(len(records))
    return bytes(out)


def record(lat, lon, seconds_ago=0, ignition=1, speed=0):
    at = datetime.now(UTC).replace(microsecond=0) - timedelta(seconds=seconds_ago)
    return {"time": at, "lat": lat, "lon": lon, "speed": speed, "io": {"239": ignition, "240": 1}}


@pytest.fixture
async def pg_listener(listener_db, api_db):
    adm = DeviceAdmin(api_db, BOOTSTRAP)
    await adm.add_to_stock(IMEI, "FMB140", None, "KDA 123A")
    listener = Listener(PgDeviceStore(listener_db), Limits(poll_seconds=0.05, command_timeout=2), "127.0.0.1", 0)
    await listener.start()
    try:
        yield listener, adm
    finally:
        await listener.close()


async def connect(listener, imei=IMEI):
    r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
    w.write(imei_packet(imei))
    return r, w, await r.readexactly(1)


async def test_tracker_in_stock_is_accepted_positions_stored_and_replay_deduped(pg_listener, worker_db):
    listener, adm = pg_listener
    r, w, ack = await connect(listener)
    assert ack == b"\x01"
    assert (await adm.list_devices(imei=IMEI))[0].online is True
    body = avl_body(
        [record(-1.3069, 36.8168, seconds_ago=5, ignition=1), record(-1.3075, 36.8180, ignition=1, speed=20)]
    )
    w.write(codec.frame(body))
    assert struct.unpack(">I", await r.readexactly(4))[0] == 2
    rows = await worker_db.call("telemetry.positions_since", IMEI, datetime(2026, 1, 1, tzinfo=UTC), 10)
    assert [round(x["lat"], 4) for x in rows] == [-1.3069, -1.3075]
    w.write(codec.frame(body))
    assert struct.unpack(">I", await r.readexactly(4))[0] == 2
    rows = await worker_db.call("telemetry.positions_since", IMEI, datetime(2026, 1, 1, tzinfo=UTC), 10)
    assert len(rows) == 2
    seen = await adm.positions(IMEI, datetime(2026, 1, 1, tzinfo=UTC))
    assert [(round(p.lat, 4), p.ignition, p.quarantined) for p in seen] == [
        (-1.3069, "1", False),
        (-1.3075, "1", False),
    ]
    assert seen[-1].speed == 20 and seen[0].time < seen[1].time
    assert listener.stats["duplicates"] == 2
    w.close()
    assert await wait_for(lambda: IMEI not in listener.sessions)
    await asyncio.sleep(0.1)
    assert (await adm.list_devices(imei=IMEI))[0].online is False


async def test_unknown_tracker_is_rejected_and_listed(pg_listener):
    listener, adm = pg_listener
    r, w, ack = await connect(listener, UNKNOWN)
    assert ack == b"\x00"
    w.close()
    rejected = await adm.list_rejected()
    assert UNKNOWN in [x.imei for x in rejected]


async def test_command_round_trip_through_postgres(pg_listener):
    listener, adm = pg_listener
    r, w, ack = await connect(listener)
    assert ack == b"\x01"
    cid = await adm.enqueue_command(IMEI, "getinfo")
    head = await r.readexactly(8)
    length = struct.unpack(">I", head[4:])[0]
    body = await r.readexactly(length)
    await r.readexactly(4)
    kind, text = codec.parse_codec12(body)
    assert (kind, text) == (codec.CODEC12_COMMAND, "getinfo")
    assert (await adm.get_command(cid)).status == "sent"
    reply = "RTC:2026/10/16 12:00 Init:2026/10/16 11:00 UpTime:60s"
    rb = bytes([codec.CODEC12, 1, codec.CODEC12_RESPONSE]) + struct.pack(">I", len(reply)) + reply.encode() + b"\x01"
    w.write(codec.frame(rb))
    assert await wait_for(lambda: listener.sessions[IMEI].inflight is None)
    c = await adm.get_command(cid)
    assert c.status == "answered" and c.response == reply
    w.close()


async def test_unanswered_command_times_out_and_next_one_is_sent(pg_listener):
    listener, adm = pg_listener
    r, w, ack = await connect(listener)
    first = await adm.enqueue_command(IMEI, "getver")
    second = await adm.enqueue_command(IMEI, "getgps")
    await r.readexactly(8)
    assert await wait_for(lambda: listener.stats["command_timeout"] >= 1, seconds=5)
    assert (await adm.get_command(first)).status == "timeout"
    assert await wait_for(lambda: listener.sessions[IMEI].inflight == second, seconds=3)
    w.close()
