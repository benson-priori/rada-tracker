import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from rada.core.settings import Settings
from rada.devices import codec
from rada.devices.listener import Limits, Listener
from rada.devices.memory_store import MemoryDeviceStore
from rada.ops import canary as c, canary_trip as ct
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
from rada.trips.telemetry import to_position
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


NOW = datetime(2026, 12, 3, 9, 0, 0, 250_000, tzinfo=UTC)


class MemoryTrips:
    """`PgTripSource`'s reads over what the listener stored in a `MemoryDeviceStore`."""

    def __init__(self, store: MemoryDeviceStore, config: NoiseConfig | None = None):
        self.store = store
        self.config = config or NoiseConfig()
        self.hang = False
        self.closed = False

    async def thresholds(self) -> NoiseConfig:
        return self.config

    async def positions(self, imei: str, first: datetime, last: datetime) -> list[Position]:
        if self.hang:
            await asyncio.Event().wait()
        rows = [
            to_position({**r, "seq": seq, "time": datetime.fromisoformat(r["time"]), "quarantined": False})
            for seq, (who, r) in enumerate(self.store.positions, 1)
            if who == imei
        ]
        return sorted((p for p in rows if first <= p.time <= last), key=lambda p: (p.time, p.seq))

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
async def listener():
    store = MemoryDeviceStore(allowed={IMEI, REAL_TRACKER_IMEI})
    lst = Listener(store, Limits(poll_seconds=0.05), "127.0.0.1", 0)
    await lst.start()
    try:
        yield lst, store
    finally:
        await lst.close()


def canary(lst: Listener, trips: MemoryTrips, budget: float = 10, **settings) -> c.Canary:
    s = Settings(**{"healthchecks_ping_key": None, "canary_imei": IMEI, **settings})
    return c.Canary(s, host="127.0.0.1", port=lst.bound_port, budget=budget, trips=trips, clock=lambda: NOW)


async def test_canary_closes_a_trip_on_what_the_listener_stored_and_skips_the_payment(listener):
    lst, store = listener
    trips = MemoryTrips(store)
    result = await canary(lst, trips).run()
    assert result.ok
    assert {st.name: st.status for st in result.steps} == {
        "connect": "ok",
        "positions": "ok",
        "trip_closed": "ok",
        "payment_matched": "skipped",
    }
    drive = ct.plan(NoiseConfig(), c.NAIROBI, NOW.replace(microsecond=0) - timedelta(seconds=1))
    trip = next(st for st in result.steps if st.name == "trip_closed")
    assert trip.detail == (
        f"engines v2 and v3 closed a synthetic CANARY-A to CANARY-B trip on the active thresholds from "
        f"{len(drive.records)} stored positions; the worker loop is covered by worker-heartbeat and "
        "trips.job_engine_behind"
    )
    assert len(store.positions) == 3 + len(drive.records) and {imei for imei, _ in store.positions} == {IMEI}
    for _ in range(100):
        if IMEI not in lst.sessions:
            break
        await asyncio.sleep(0.02)
    assert IMEI not in lst.sessions, "the canary closes its connection"
    assert not trips.closed, "a source the caller gave is the caller's to close"
    assert result.summary().startswith("canary ok") and f"trip_closed=ok({trip.detail})" in result.summary()


async def test_trip_closed_fails_when_the_drive_cannot_be_read_back(listener):
    lst, store = listener
    trips = MemoryTrips(MemoryDeviceStore(allowed={IMEI}))
    with pytest.raises(RuntimeError) as e:
        await canary(lst, trips).run()
    assert "trip_closed=fail(RuntimeError: " in str(e.value) and "drive positions not readable" in str(e.value)


async def test_trip_closed_fails_when_the_engines_no_longer_close_the_drive(listener, monkeypatch):
    lst, store = listener

    class Stuck:
        version = 2

        def run(self, state, positions, zones, cursor=None):
            return ct.V2(NoiseConfig()).run(state, list(positions)[:4], zones, cursor)

    monkeypatch.setattr(ct, "engines", lambda config: (Stuck(),))
    with pytest.raises(RuntimeError) as e:
        await canary(lst, MemoryTrips(store)).run()
    assert "trip_closed=fail(RuntimeError: engine v2 made no trip (excursions: 0), not one done trip" in str(e.value)


async def test_trip_closed_fails_when_the_read_back_outlasts_the_budget(listener):
    lst, store = listener
    trips = MemoryTrips(store)
    trips.hang = True
    with pytest.raises(RuntimeError) as e:
        await canary(lst, trips, budget=1).run()
    assert "trip_closed=fail(no answer in the" in str(e.value) and "canary FAILED" in str(e.value)


async def test_the_canary_opens_the_worker_database_itself_and_closes_it(listener, monkeypatch):
    lst, store = listener
    trips = MemoryTrips(store)
    seen = []

    async def connect(s):
        seen.append(s.db_worker_dsn)
        return trips

    monkeypatch.setattr(c.PgTripSource, "connect", connect)
    result = await canary(lst, None).run()
    assert result.ok and seen == [Settings().db_worker_dsn] and trips.closed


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
    lst, store = listener
    result = await canary(
        lst, MemoryTrips(store), environment="production", payment_sources=["none"], sms_gateway="africastalking"
    ).run()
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
    lst, store = listener
    seen = []

    async def extra():
        seen.append("extra")
        return "did it"

    can = canary(lst, MemoryTrips(store))
    can.add_step("extra", extra)
    result = await can.run()
    names = [st.name for st in result.steps]
    assert names.index("positions") < names.index("extra") < names.index("trip_closed") and seen == ["extra"]
