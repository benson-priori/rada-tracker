import asyncio
import json

import pytest

from rada.devices.listener import Limits, Listener
from rada.devices.memory_store import MemoryDeviceStore
from rada.ops.metrics import Metrics
from rada.ops.processes import listener_ops, serve_until
from tests.devices.test_codec import CODEC8
from tests.devices.test_listener import IMEI, imei_packet


class FakePool:
    def get_size(self) -> int:
        return 2

    def get_idle_size(self) -> int:
        return 1

    def get_max_size(self) -> int:
        return 8


class FakeDb:
    pool = FakePool()

    def __init__(self, up: bool = True):
        self.up = up

    async def call_value(self, *_):
        if not self.up:
            raise ConnectionError("database down")
        return "2026-10-16"


async def get(port: int, path: str) -> tuple[int, bytes]:
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    raw = await r.read()
    w.close()
    head, _, body = raw.partition(b"\r\n\r\n")
    return int(head.split()[1]), body


async def start(db: FakeDb):
    metrics = Metrics("rada-listener")
    listener = Listener(
        MemoryDeviceStore(allowed={IMEI}), Limits(poll_seconds=0.05), "127.0.0.1", 0, hooks=metrics.listener_hooks()
    )
    await listener.start()
    ops = await listener_ops(listener, db, metrics, "127.0.0.1", 0)
    return listener, ops


async def test_readyz_is_ok_while_serving_and_metrics_count_acked_packets():
    listener, ops = await start(FakeDb())
    try:
        status, body = await get(ops.bound_port, "/readyz")
        assert status == 200 and json.loads(body)["checks"].keys() == {"db", "tcp"}
        r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
        w.write(imei_packet(IMEI))
        assert await r.readexactly(1) == b"\x01"
        w.write(CODEC8)
        assert await r.readexactly(4) == b"\x00\x00\x00\x01"
        w.close()
        status, text = await get(ops.bound_port, "/metrics")
        assert status == 200
        assert b"rada_listener_packets_total 1.0" in text
        assert b"rada_listener_ack_seconds_count 1.0" in text
        assert b"rada_listener_records_total 1.0" in text
        assert b'rada_db_pool_connections{state="open"} 2.0' in text
    finally:
        await ops.close()
        await listener.close()


async def test_readyz_fails_when_the_database_is_down_or_the_port_is_closed():
    listener, ops = await start(FakeDb(up=False))
    try:
        status, body = await get(ops.bound_port, "/readyz")
        assert status == 503 and json.loads(body)["checks"]["db"]["ok"] is False
        listener.server.close()
        await listener.server.wait_closed()
        status, body = await get(ops.bound_port, "/readyz")
        assert json.loads(body)["checks"]["tcp"]["ok"] is False
    finally:
        await ops.close()
        await listener.close()


async def test_a_failing_hook_never_costs_the_tracker_its_ack():
    class Broken:
        def on_packet(self, *_):
            raise RuntimeError("metrics broke")

    listener = Listener(MemoryDeviceStore(allowed={IMEI}), Limits(poll_seconds=0.05), "127.0.0.1", 0, hooks=Broken())
    await listener.start()
    try:
        r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
        w.write(imei_packet(IMEI))
        await r.readexactly(1)
        for _ in range(2):
            w.write(CODEC8)
            assert await r.readexactly(4) == b"\x00\x00\x00\x01"
        w.close()
    finally:
        await listener.close()


async def test_a_stop_signal_closes_sessions_and_marks_the_tracker_offline():
    store = MemoryDeviceStore(allowed={IMEI})
    listener = Listener(store, Limits(poll_seconds=0.05), "127.0.0.1", 0)
    await listener.start()
    stop = asyncio.Event()
    serving = asyncio.create_task(serve_until(listener, stop))
    r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
    w.write(imei_packet(IMEI))
    assert await r.readexactly(1) == b"\x01"
    assert IMEI in store.online
    stop.set()
    await asyncio.wait_for(serving, 3)
    await asyncio.wait_for(listener.close(), 3)
    assert IMEI not in store.online and not listener.sessions
    w.close()


async def test_serve_until_propagates_a_server_failure():
    class Failing:
        async def serve_forever(self):
            raise OSError("socket died")

    with pytest.raises(OSError, match="socket died"):
        await asyncio.wait_for(serve_until(Failing(), asyncio.Event()), 3)
