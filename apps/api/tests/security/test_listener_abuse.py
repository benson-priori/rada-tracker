"""Tracker TCP abuse cases beyond the functional listener tests. Enforces threat-model boundary B1 controls."""

import asyncio
import struct
import time

import pytest

from rada.devices import codec
from rada.devices.listener import Limits, Listener
from rada.devices.memory_store import MemoryDeviceStore

IMEI = "354002395635202"


async def wait_for(predicate, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return False


def imei_packet(imei: str) -> bytes:
    return struct.pack(">H", len(imei)) + imei.encode()


@pytest.fixture
async def listener():
    store = MemoryDeviceStore(allowed={IMEI})
    lst = Listener(
        store, Limits(poll_seconds=0.05, handshake_seconds=0.3, idle_seconds=0.5, max_conn_per_ip=50), "127.0.0.1", 0
    )
    await lst.start()
    try:
        yield lst
    finally:
        await lst.close()


async def test_oversized_declared_length_is_dropped_without_buffering(listener):
    r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
    w.write(imei_packet(IMEI))
    assert await r.readexactly(1) == b"\x01"
    w.write(b"\x00\x00\x00\x00" + struct.pack(">I", codec.MAX_PACKET + 1))
    assert await asyncio.wait_for(r.read(), 2) == b""
    assert listener.stats["dropped_bad_packet"] == 1
    assert listener.store.positions == []
    w.close()


async def test_zero_and_oversized_imei_lengths_are_rejected_before_the_store(listener):
    for size in (0, 21, 65535):
        r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
        w.write(struct.pack(">H", size) + b"1" * min(size, 30))
        assert await asyncio.wait_for(r.read(), 2) == b""
        w.close()
    assert listener.store.rejected == {}
    assert listener.stats["dropped_bad_packet"] == 3


async def test_junk_after_accept_is_dropped(listener):
    r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
    w.write(imei_packet(IMEI))
    await r.readexactly(1)
    w.write(b"\x13\x37GARBAGE!")
    assert await asyncio.wait_for(r.read(), 2) == b""
    assert listener.stats["dropped_bad_packet"] == 1
    w.close()


async def test_slow_handshake_flood_is_bounded_by_the_timeout(listener):
    writers = []
    for _ in range(30):
        _, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
        writers.append(w)
    assert await wait_for(lambda: listener.active == 30, 2)
    assert await wait_for(lambda: listener.active == 0, 3), "handshake timeout did not free the slots"
    for w in writers:
        w.close()
    r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
    w.write(imei_packet(IMEI))
    assert await r.readexactly(1) == b"\x01"
    w.close()


async def test_per_ip_cap_does_not_block_other_addresses():
    store = MemoryDeviceStore(allowed={IMEI})
    lst = Listener(store, Limits(poll_seconds=0.05, max_conn_per_ip=2), "127.0.0.1", 0)
    await lst.start()
    writers = []
    try:
        for _ in range(2):
            _, w = await asyncio.open_connection("127.0.0.1", lst.bound_port)
            writers.append(w)
        assert await wait_for(lambda: lst.active == 2)
        r3, w3 = await asyncio.open_connection("127.0.0.1", lst.bound_port)
        writers.append(w3)
        assert await asyncio.wait_for(r3.read(), 2) == b""
        assert lst.stats["refused_limit"] == 1
        try:
            r4, w4 = await asyncio.open_connection("127.0.0.1", lst.bound_port, local_addr=("127.0.0.2", 0))
        except OSError:
            pytest.skip("127.0.0.2 is not bindable on this host")
        writers.append(w4)
        w4.write(imei_packet(IMEI))
        assert await asyncio.wait_for(r4.readexactly(1), 2) == b"\x01"
        assert lst.stats["refused_limit"] == 1
    finally:
        for w in writers:
            w.close()
        await lst.close()


async def test_idle_session_is_closed_and_slot_freed(listener):
    r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
    w.write(imei_packet(IMEI))
    await r.readexactly(1)
    assert await wait_for(lambda: listener.active == 1)
    assert await wait_for(lambda: listener.active == 0, 3)
    assert IMEI not in listener.store.online
    w.close()
