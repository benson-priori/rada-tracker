"""The data path end to end on this run's own database: the office stocks a tracker and assigns it to a fleet, whose
owner publishes its zones and links the tracker, all through the API; the tracker's records go over TCP into the
listener, the worker's engine loop turns them into a trip, and the routes the screens read show the vehicle in its
zone and the trip between zones.

The first two tests drive made-up tracks. The last, opt-in, replays a drive from a real tracker log
(`RADA_REPLAY_RECORDS`, a copy of the prototype's `records.jsonl`, as `tests/trips/test_replay.py` reads it). The drive
is picked when the test runs and its zones are placed where it dwells, so real positions never enter the repository.
Each shifts the records so the last one is a minute old, as a tracker sending now would, and the tracker is linked an
hour before them, as an install leaves it. A trip is `done` when it arrives at a main zone (a terminus) and a
`short_turn` anywhere else. A fleet may mark several (the user, 2026-10-30), so with both ends of a route main the run
out and the run back are both `done`."""

import asyncio
import json
import os
import struct
from collections.abc import Iterator
from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path

import pytest

from rada.core.geo import distance_m
from rada.devices import codec
from rada.devices.listener import Limits, Listener
from rada.devices.pg_store import PgDeviceStore
from rada.ops.canary import encode_avl
from rada.trips.positions import Position
from rada.trips.zones import Zone
from tests.api.test_devices_routes import assigned
from tests.api.test_fleet_routes import added
from tests.api.world import fleet, member
from tests.devices.test_listener import imei_packet
from tests.trips.tracks import ALPHA, BRAVO, MID, Track
from tests.worker.test_failures_pg import Provider, part, until, worker

RECORDS = os.environ.get("RADA_REPLAY_RECORDS")
DRAFT = "/fleet/zones/draft"
PACKET = 50
DWELL_S, DWELL_M, ZONE_M = 180, 100, 150
DRIVE_M = (2000, 10000)
MAX_GAP_S, MAX_RECORDS = 120, 600


async def fitted(world, zones: list[Zone]) -> tuple[dict, str]:
    """An owner's vehicle with a tracker on it, and the fleet's zones published. The office stocks the tracker and
    assigns it to the fleet first, so the owner links it as the goal's journey does."""
    owner, tenant = await fleet(world)
    imei = await assigned(world, tenant)
    world.act_as(member(owner, tenant, "owner"))
    for z in zones:
        body = {"name": z.name, "lat": z.lat, "lon": z.lon, "radius_m": z.radius_m, "main": z.main}
        r = await world.client.post(f"{DRAFT}/zones", json=body)
        assert r.status_code == 201, r.text
    tag = (await world.client.get(DRAFT)).json()["zone_set"]["tag"]
    r = await world.client.post(f"{DRAFT}/publish", json={"tag": tag})
    assert r.status_code == 200, r.text
    vehicle = await added(world)
    r = await world.client.put(f"/fleet/vehicles/{vehicle['id']}/tracker", json={"imei": imei})
    assert r.status_code == 200, r.text
    return vehicle, imei


async def sent(listener_db, imei: str, records: list[dict]) -> Listener:
    """Every record over one tracker connection, `PACKET` to a packet, each packet acknowledged in full."""
    listener = Listener(PgDeviceStore(listener_db), Limits(poll_seconds=0.05), "127.0.0.1", 0)
    await listener.start()
    try:
        r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
        w.write(imei_packet(imei))
        assert await r.readexactly(1) == b"\x01"
        for i in range(0, len(records), PACKET):
            packet = records[i : i + PACKET]
            w.write(codec.frame(encode_avl(packet)))
            assert struct.unpack(">I", await r.readexactly(4))[0] == len(packet)
        w.close()
    finally:
        await listener.close()
    return listener


async def driven(
    world, admin, listener_db, worker_db, zones: list[Zone], records: list[dict], trips: int = 1
) -> tuple[dict, list[dict]]:
    """The vehicle as `/live/positions` shows it, and its `trips` closed trips as `/trips` lists them, oldest first."""
    vehicle, imei = await fitted(world, zones)
    now = await admin.fetchval("select now()")
    shift = now - timedelta(minutes=1) - datetime.fromisoformat(records[-1]["time"])
    records = [r | {"time": (datetime.fromisoformat(r["time"]) + shift).isoformat()} for r in records]
    await admin.execute(
        "update fleet.vehicle_devices set effective_from = $2 where imei = $1", imei, now - timedelta(hours=1)
    )

    listener = await sent(listener_db, imei, records)
    assert (listener.stats["records"], listener.stats["rejected_records"]) == (len(records), 0)
    assert await admin.fetchval("select count(*) from telemetry.positions where imei = $1", imei) == len(records)

    sup, closed = worker(worker_db, Provider()), []

    async def engine_pass() -> None:
        await part(sup, "engine").run_once(asyncio.Event())
        closed[:] = await admin.fetch(
            "select id, operating_day from trips.trips where vehicle_id = $1 and status <> 'live'", vehicle["id"]
        )

    await until(lambda: len(closed) >= trips, engine_pass)
    assert len(closed) == trips

    r = await world.client.get("/live/positions")
    assert r.status_code == 200, r.text
    [here] = [p for p in r.json()["items"] if p["vehicle_id"] == vehicle["id"]]
    assert "imei" not in here
    last_fix = datetime.fromisoformat(records[-1]["time"])
    assert abs(datetime.fromisoformat(here["time"]) - last_fix) < timedelta(seconds=1)
    listed = []
    for day in sorted({t["operating_day"] for t in closed}):
        r = await world.client.get("/trips", params={"day": day.isoformat(), "vehicle_id": vehicle["id"]})
        assert r.status_code == 200, r.text
        listed += r.json()["items"]
    assert sorted(t["id"] for t in listed) == sorted(str(t["id"]) for t in closed)
    return here, sorted(listed, key=lambda t: t["started_at"])


def tracked(p: Position) -> dict:
    return {
        "time": p.time.isoformat(),
        "lat": p.lat,
        "lon": p.lon,
        "speed": p.speed,
        "sats": p.sats,
        "io": {"239": int(bool(p.ignition)), "240": int(p.speed > 0)},
    }


async def test_a_tracker_drive_reaches_the_live_map_and_the_trips_list(world, admin, listener_db, worker_db):
    zones = [
        Zone("Alpha Stage", *ALPHA, 100, True),
        Zone("Mid", *MID, 100, False),
        Zone("Bravo Terminus", *BRAVO, 100, True),
    ]
    track = Track(here=BRAVO).dwell(300).drive(east_m=-10000).dwell(300)

    here, [trip] = await driven(world, admin, listener_db, worker_db, zones, [tracked(p) for p in track.positions])

    assert here["zone_name"] == "Alpha Stage"
    assert (round(here["lat"], 5), round(here["lon"], 5)) == (round(ALPHA[0], 5), round(ALPHA[1], 5))
    assert (trip["start_zone"], trip["end_zone"], trip["via"], trip["status"], trip["close_reason"]) == (
        "Bravo Terminus",
        "Alpha Stage",
        ["Bravo Terminus", "Mid", "Alpha Stage"],
        "done",
        "arrived",
    )
    assert 9500 <= trip["distance_m"] <= 10500


async def test_with_two_termini_the_run_out_and_the_run_back_are_both_done(world, admin, listener_db, worker_db):
    zones = [
        Zone("Alpha Stage", *ALPHA, 100, True),
        Zone("Mid", *MID, 100, False),
        Zone("Bravo Terminus", *BRAVO, 100, True),
    ]
    track = Track().dwell(300).drive(east_m=10000).dwell(300).drive(east_m=-10000).dwell(300)

    here, trips = await driven(
        world, admin, listener_db, worker_db, zones, [tracked(p) for p in track.positions], trips=2
    )

    r = await world.client.get("/fleet/zones")
    assert sorted(z["name"] for z in r.json()["items"] if z["main"]) == ["Alpha Stage", "Bravo Terminus"]
    assert here["zone_name"] == "Alpha Stage"
    assert [(t["start_zone"], t["end_zone"], t["via"], t["status"], t["close_reason"]) for t in trips] == [
        ("Alpha Stage", "Bravo Terminus", ["Alpha Stage", "Mid", "Bravo Terminus"], "done", "arrived"),
        ("Bravo Terminus", "Alpha Stage", ["Bravo Terminus", "Mid", "Alpha Stage"], "done", "arrived"),
    ]


def apart(a: dict, b: dict) -> float:
    return distance_m(a["lat"], a["lon"], b["lat"], b["lon"])


def seconds(a: dict, b: dict) -> float:
    return (datetime.fromisoformat(b["time"]) - datetime.fromisoformat(a["time"])).total_seconds()


def dwells(fixes: list[dict]) -> Iterator[tuple[int, int]]:
    """Each run of fixes below 5 km/h within `DWELL_M` of its first one that lasts `DWELL_S`, as (first, last)."""
    i = 0
    while i < len(fixes):
        j = i
        while (
            fixes[i]["speed"] < 5
            and j + 1 < len(fixes)
            and fixes[j + 1]["speed"] < 5
            and apart(fixes[i], fixes[j + 1]) < DWELL_M
        ):
            j += 1
        if j > i and seconds(fixes[i], fixes[j]) >= DWELL_S:
            yield i, j
        i = j + 1


def as_sent(r: dict) -> dict:
    """The record as the tracker framed it; IO the one-byte codec 8 ids cannot carry is left out."""
    io = {k: v for k, v in r.get("io", {}).items() if int(k) <= 255 and isinstance(v, int) and 0 <= v < 1 << 64}
    return {
        "time": r["time"],
        "priority": r.get("priority") or 0,
        "lat": r["lat"],
        "lon": r["lon"],
        "alt": r.get("alt") or 0,
        "angle": r.get("angle") or 0,
        "sats": r["sats"],
        "speed": r["speed"],
        "event_io": r.get("event_io") or 0,
        "io": io,
    }


def logged_drive(path: Path) -> tuple[list[dict], dict, dict]:
    """The first drive in the log between two dwells `DRIVE_M` apart with no gap over `MAX_GAP_S`: its records, one per
    time (retransmits dropped), and the first fix of each dwell."""
    logs: dict[str, dict[str, dict]] = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r.get("lat") is not None and r.get("time"):
                logs.setdefault(r["imei"], {})[r["time"]] = r
    for log in logs.values():
        fixes = sorted(log.values(), key=lambda r: datetime.fromisoformat(r["time"]))
        for (a, _), (b, b_last) in pairwise(dwells(fixes)):
            span = fixes[a : b_last + 1]
            far = DRIVE_M[0] <= apart(fixes[a], fixes[b]) <= DRIVE_M[1]
            if far and len(span) <= MAX_RECORDS and max(seconds(x, y) for x, y in pairwise(span)) <= MAX_GAP_S:
                return [as_sent(r) for r in span], fixes[a], fixes[b]
    pytest.skip("the log has no drive between two dwells")


@pytest.mark.skipif(not RECORDS or not Path(RECORDS).is_file(), reason="RADA_REPLAY_RECORDS not set")
async def test_a_drive_from_a_real_tracker_log_reaches_the_live_map_and_the_trips_list(
    world, admin, listener_db, worker_db
):
    records, start, end = logged_drive(Path(RECORDS))
    zones = [
        Zone("Replay Start", start["lat"], start["lon"], ZONE_M, False),
        Zone("Replay End", end["lat"], end["lon"], ZONE_M, True),
    ]

    here, [trip] = await driven(world, admin, listener_db, worker_db, zones, records)

    assert here["zone_name"] == "Replay End"
    assert (trip["start_zone"], trip["end_zone"], trip["via"], trip["status"], trip["close_reason"]) == (
        "Replay Start",
        "Replay End",
        ["Replay Start", "Replay End"],
        "done",
        "arrived",
    )
