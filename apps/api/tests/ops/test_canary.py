import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from rada.core.settings import Settings
from rada.devices import codec
from rada.devices.listener import Limits, Listener
from rada.devices.memory_store import MemoryDeviceStore
from rada.ops import canary as c

IMEI = "354002395635202"


def test_encode_avl_round_trips_through_the_parser():
    at = datetime(2026, 10, 16, 8, 4, 46, tzinfo=UTC)
    recs = [c.synthetic_record(i, at=at + timedelta(seconds=10 * i)) for i in range(3)]
    body = c.encode_avl(recs)
    kind, parsed = codec.parse_avl(body)
    assert kind == codec.CODEC8 and len(parsed) == 3
    for want, got in zip(recs, parsed, strict=True):
        assert got["time"] == want["time"]
        assert abs(got["lat"] - want["lat"]) < 1e-6 and abs(got["lon"] - want["lon"]) < 1e-6
        assert got["io"] == want["io"]
        assert got["speed"] == want["speed"] and got["sats"] == want["sats"] and got["event_io"] == 239
    framed = codec.frame(body)
    assert framed[8:-4] == body and codec.crc16(body) == int.from_bytes(framed[-4:], "big")


def test_encode_avl_packs_values_in_the_smallest_io_width():
    rec = c.synthetic_record(0, at=datetime(2026, 1, 1, tzinfo=UTC))
    rec["io"] = {"1": 1, "2": 300, "3": 70000, "4": 5_000_000_000}
    _, parsed = codec.parse_avl(c.encode_avl([rec]))
    assert parsed[0]["io"] == {"1": 1, "2": 300, "3": 70000, "4": 5_000_000_000}


def test_encode_avl_rejects_bad_input():
    with pytest.raises(ValueError):
        c.encode_avl([])
    naive = c.synthetic_record(0)
    naive["time"] = "2026-01-01T00:00:00"
    with pytest.raises(ValueError):
        c.encode_avl([naive])
    wide = c.synthetic_record(0, at=datetime(2026, 1, 1, tzinfo=UTC))
    wide["io"] = {"300": 1}
    with pytest.raises(ValueError):
        c.encode_avl([wide])


@pytest.fixture
async def listener():
    store = MemoryDeviceStore(allowed={IMEI})
    lst = Listener(store, Limits(poll_seconds=0.05), "127.0.0.1", 0)
    await lst.start()
    try:
        yield lst, store
    finally:
        await lst.close()


async def test_canary_passes_against_a_listener_and_skips_unbuilt_steps(listener):
    lst, store = listener
    s = Settings(healthchecks_ping_key=None, canary_imei=IMEI)
    result = await c.Canary(s, host="127.0.0.1", port=lst.bound_port, budget=10).run()
    assert result.ok
    assert {st.name: st.status for st in result.steps} == {
        "connect": "ok",
        "positions": "ok",
        "trip_closed": "skipped",
        "payment_matched": "skipped",
    }
    assert len(store.positions) == 3 and store.positions[0][0] == IMEI
    for _ in range(100):
        if IMEI not in lst.sessions:
            break
        await asyncio.sleep(0.02)
    assert IMEI not in lst.sessions, "the canary closes its connection"
    assert result.summary().startswith("canary ok")


async def test_canary_fails_when_the_imei_is_not_in_stock(listener):
    lst, _ = listener
    s = Settings(healthchecks_ping_key=None)
    with pytest.raises(RuntimeError) as e:
        await c.Canary(s, imei="111111111111111", host="127.0.0.1", port=lst.bound_port, budget=5).run()
    assert "handshake refused" in str(e.value) and "canary FAILED" in str(e.value)


async def test_canary_fails_when_nothing_listens():
    s = Settings(healthchecks_ping_key=None, canary_imei=IMEI)
    with pytest.raises(RuntimeError) as e:
        await c.Canary(s, host="127.0.0.1", port=1, budget=5).run()
    assert "connect=fail" in str(e.value)


async def test_canary_refuses_to_run_without_an_imei():
    with pytest.raises(RuntimeError):
        await c.Canary(Settings(canary_imei=None, healthchecks_ping_key=None)).run()


async def test_extra_steps_run_between_positions_and_the_product_steps(listener):
    lst, _ = listener
    seen = []

    async def extra():
        seen.append("extra")
        return "did it"

    can = c.Canary(
        Settings(healthchecks_ping_key=None, canary_imei=IMEI), host="127.0.0.1", port=lst.bound_port, budget=10
    )
    can.add_step("extra", extra)
    result = await can.run()
    names = [st.name for st in result.steps]
    assert names.index("positions") < names.index("extra") < names.index("trip_closed") and seen == ["extra"]
