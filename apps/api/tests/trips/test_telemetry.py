"""The engine's view of stored positions: rows map to `Position` with the ignition input, a segment ends where its
device left the vehicle, and `more` is true only when a full page may hide more of the same segment."""

import asyncio
import json
import struct
from datetime import UTC, datetime, timedelta

import pytest

from rada.devices import codec
from rada.devices.admin import DeviceAdmin
from rada.devices.listener import Limits, Listener
from rada.devices.pg_store import PgDeviceStore
from rada.trips.telemetry import PositionReader, to_position
from tests.contract import RecordingDb
from tests.core.test_db_errors import luhn_imei
from tests.devices.test_listener import imei_packet
from tests.devices.test_listener_pg import avl_body
from tests.fleet.test_fleet_pg import BOOTSTRAP, digits

T0 = datetime(2026, 10, 23, 5, 0, tzinfo=UTC)


def row(seq: int, minute: int, io=None, quarantined=False) -> dict:
    return {
        "seq": seq,
        "imei": "352093081452991",
        "time": T0 + timedelta(minutes=minute),
        "received_at": T0,
        "lat": -1.28,
        "lon": 36.82,
        "alt": 1650,
        "angle": 0,
        "sats": 9,
        "speed": 30,
        "priority": 0,
        "event_io": 0,
        "io": json.dumps(io if io is not None else {"239": 1}),
        "quarantined": quarantined,
    }


def test_a_row_maps_to_a_position_with_its_ignition_input():
    on, off, unknown = to_position(row(1, 0)), to_position(row(2, 1, {"239": 0})), to_position(row(3, 2, {}))
    assert (on.ignition, off.ignition, unknown.ignition) == (True, False, None)
    assert (on.seq, on.time, on.speed, on.sats, on.quarantined) == (1, T0, 30, 9, False)
    assert to_position(row(4, 3, quarantined=True)).quarantined is True


def test_hdop_movement_and_the_can_readings_decode_from_the_stored_inputs():
    p = to_position(row(1, 0, {"239": 1, "182": 12, "240": 1, "81": 47, "87": 123456789}))
    assert (p.hdop, p.moving, p.can_speed, p.can_odometer_m) == (1.2, True, 47, 123456789)
    still = to_position(row(2, 1, {"182": 0, "240": 0, "81": 0, "87": 0}))
    assert (still.hdop, still.moving, still.can_speed, still.can_odometer_m) == (0.0, False, 0, 0)


@pytest.mark.parametrize(
    "io",
    [{}, {"182": None, "240": None, "81": None, "87": None}, {"182": "zz", "240": [1], "81": -1, "87": 1.5}],
    ids=["absent", "null", "not-whole"],
)
def test_an_input_the_device_did_not_send_or_garbled_reads_as_none(io):
    p = to_position(row(1, 0, io))
    assert (p.ignition, p.hdop, p.moving, p.can_speed, p.can_odometer_m) == (None, None, None, None, None)


@pytest.mark.parametrize(
    ("until_minute", "limit", "kept", "more"),
    [(None, 3, 3, True), (None, 5, 3, False), (2, 3, 1, False), (10, 3, 3, True)],
    ids=["full-page", "short-page", "segment-ended", "segment-open"],
)
async def test_more_is_true_only_while_a_full_page_may_hide_more_of_the_segment(until_minute, limit, kept, more):
    db = RecordingDb("rada_worker", {"telemetry.positions_since": [row(i, i) for i in range(1, 4)]})
    until = None if until_minute is None else T0 + timedelta(minutes=until_minute)
    got, again = await PositionReader(db).since("352093081452991", T0, limit=limit, until=until)
    assert (len(got), again) == (kept, more)
    assert all(until is None or p.time < until for p in got)


async def test_positions_the_listener_stored_come_back_in_order_with_ignition(listener_db, api_db, worker_db):
    imei = luhn_imei(f"35209308{digits(6)}")
    await DeviceAdmin(api_db, BOOTSTRAP).add_to_stock(imei, "FMB140", None, None)
    listener = Listener(PgDeviceStore(listener_db), Limits(poll_seconds=0.05), "127.0.0.1", 0)
    await listener.start()
    try:
        r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
        w.write(imei_packet(imei))
        assert await r.readexactly(1) == b"\x01"
        base = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=5)
        records = [
            {"time": base, "lat": -1.3069, "lon": 36.8168, "speed": 0, "io": {"239": 0}},
            {"time": base + timedelta(seconds=30), "lat": -1.3075, "lon": 36.8180, "speed": 20, "io": {"239": 1}},
        ]
        w.write(codec.frame(avl_body(records)))
        assert struct.unpack(">I", await r.readexactly(4))[0] == 2
        w.close()
    finally:
        await listener.close()

    got, more = await PositionReader(worker_db).since(imei, base - timedelta(seconds=1), limit=10)
    assert [(round(p.lat, 4), p.speed, p.ignition) for p in got] == [(-1.3069, 0, False), (-1.3075, 20, True)]
    assert more is False and got[0].time < got[1].time
    later, _ = await PositionReader(worker_db).since(imei, got[0].time, limit=10)
    assert [p.seq for p in later] == [got[1].seq]
