import asyncio
import struct
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest

from rada.core.settings import Settings
from rada.devices import codec
from rada.devices.listener import Limits, Listener
from rada.devices.memory_store import MemoryDeviceStore
from rada.ops import canary as c
from tests.ops.conftest import REPO

IMEI = "001000000000017"
OTHER_TEST_IMEI = "004400000000016"
REAL_TRACKER_IMEI = "354002395635202"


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
    store = MemoryDeviceStore(allowed={IMEI, REAL_TRACKER_IMEI})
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


@asynccontextmanager
async def answering(after_packet: bytes):
    """A listener that takes the handshake and one packet, then writes `after_packet`."""

    async def session(reader, writer):
        await reader.readexactly(int.from_bytes(await reader.readexactly(2), "big"))
        writer.write(b"\x01")
        head = await reader.readexactly(8)
        await reader.readexactly(int.from_bytes(head[4:], "big") + 4)
        writer.write(after_packet)
        await writer.drain()
        await reader.read()
        writer.close()

    server = await asyncio.start_server(session, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()


def ack(records: int) -> bytes:
    return struct.pack(">I", records)


@pytest.mark.parametrize("probes", [1, 2])
async def test_canary_passes_when_the_sim_probe_arrives_before_the_ack(probes):
    s = Settings(healthchecks_ping_key=None, canary_imei=IMEI)
    async with answering(codec.codec12_command(codec.SIM_PROBE) * probes + ack(3)) as port:
        result = await c.Canary(s, host="127.0.0.1", port=port, budget=10).run()
    step = next(st for st in result.steps if st.name == "positions")
    assert result.ok and step.detail == "3 records acked"


@pytest.mark.parametrize(
    ("after_packet", "failure"),
    [
        (ack(0), "ACK count 0 differs from 3 records sent"),
        (ack(2), "ACK count 2 differs from 3 records sent"),
        (codec.codec12_command(codec.SIM_PROBE) + ack(0), "ACK count 0 differs from 3 records sent"),
        (codec.PREAMBLE + ack(codec.MAX_PACKET + 1), "over the 65536 allowed"),
    ],
)
async def test_canary_still_fails_on_a_wrong_ack(monkeypatch, after_packet, failure):
    monkeypatch.setattr(c, "FRAME_REST_SECONDS", 0.1)
    s = Settings(healthchecks_ping_key=None, canary_imei=IMEI)
    async with answering(after_packet) as port:
        with pytest.raises(RuntimeError) as e:
            await c.Canary(s, host="127.0.0.1", port=port, budget=10).run()
    assert "positions=fail" in str(e.value) and failure in str(e.value)


async def test_canary_fails_when_the_imei_is_not_in_stock(listener):
    lst, _ = listener
    s = Settings(healthchecks_ping_key=None)
    with pytest.raises(RuntimeError) as e:
        await c.Canary(s, imei=OTHER_TEST_IMEI, host="127.0.0.1", port=lst.bound_port, budget=5).run()
    assert "handshake refused" in str(e.value) and "canary FAILED" in str(e.value)


async def test_canary_fails_when_nothing_listens():
    s = Settings(healthchecks_ping_key=None, canary_imei=IMEI)
    with pytest.raises(RuntimeError) as e:
        await c.Canary(s, host="127.0.0.1", port=1, budget=5).run()
    assert "connect=fail" in str(e.value)


async def test_canary_without_an_imei_is_off_not_broken():
    with pytest.raises(c.CanaryOff):
        await c.Canary(Settings(canary_imei=None, healthchecks_ping_key=None)).run()


@pytest.mark.parametrize(
    ("imei", "problem"),
    [
        (IMEI, None),
        (OTHER_TEST_IMEI, None),
        (REAL_TRACKER_IMEI, "must be a test IMEI (GSMA reporting body 00), never a real tracker's"),
        ("001000000000018", "must be 15 digits with a valid check digit"),
        ("00100000000001", "must be 15 digits with a valid check digit"),
        ("00100000000001a", "must be 15 digits with a valid check digit"),
    ],
)
def test_only_a_test_imei_may_be_the_canarys_tracker(imei, problem):
    assert c.imei_problem(imei) == problem


async def test_canary_refuses_a_real_trackers_imei_before_it_connects(listener):
    lst, store = listener
    s = Settings(healthchecks_ping_key=None, canary_imei=REAL_TRACKER_IMEI)
    with pytest.raises(RuntimeError) as e:
        await c.Canary(s, host="127.0.0.1", port=lst.bound_port, budget=5).run()
    assert "test IMEI" in str(e.value) and not isinstance(e.value, c.CanaryOff)
    assert store.positions == [] and REAL_TRACKER_IMEI not in lst.sessions


@pytest.mark.parametrize(
    ("changes", "refusal"),
    [
        ({"environment": "production"}, "never in production: a synthetic payment would be booked as real money"),
        ({"payment_sources": ["daraja"]}, "runs only with RADA_PAYMENT_SOURCES=fake"),
        ({"payment_sources": ["fake", "sms_forwarder"]}, "runs only with RADA_PAYMENT_SOURCES=fake"),
        ({"payment_sources": ["none"]}, "runs only with RADA_PAYMENT_SOURCES=fake"),
        (
            {"sms_gateway": "africastalking"},
            "runs only with RADA_SMS_GATEWAY=fake: a matched payment can text the payer",
        ),
        ({}, None),
    ],
)
def test_the_synthetic_payment_runs_only_where_payments_and_sms_are_fakes(changes, refusal):
    base = {"environment": "staging", "payment_sources": ["fake"], "sms_gateway": "fake"}
    assert c.payment_refusal(Settings(**{**base, **changes})) == refusal


async def test_in_production_the_payment_step_is_skipped_with_its_reason(listener):
    lst, _ = listener
    s = Settings(
        healthchecks_ping_key=None,
        canary_imei=IMEI,
        environment="production",
        payment_sources=["none"],
        sms_gateway="africastalking",
    )
    result = await c.Canary(s, host="127.0.0.1", port=lst.bound_port, budget=10).run()
    step = next(st for st in result.steps if st.name == "payment_matched")
    assert result.ok and step.status == "skipped" and step.detail.startswith("never in production")


def test_the_unit_skips_the_canary_while_it_is_off_and_the_timer_starts_that_unit():
    unit = (REPO / "deploy/systemd/rada-canary.service").read_text("utf-8").splitlines()
    condition = [line for line in unit if line.startswith("ExecCondition=")]
    start = [line for line in unit if line.startswith("ExecStart=")]
    assert condition == ["ExecCondition=/opt/rada/current/.venv/bin/radactl canary check"]
    assert start == ["ExecStart=/opt/rada/current/.venv/bin/radactl canary run"]
    assert unit.index(condition[0]) < unit.index(start[0])
    timer = (REPO / "deploy/systemd/rada-canary.timer").read_text("utf-8").splitlines()
    assert "Unit=rada-canary.service" in timer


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
