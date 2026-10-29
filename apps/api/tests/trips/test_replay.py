"""The engine over a real tracker log (the prototype's `records.jsonl`), opt-in: set `RADA_REPLAY_RECORDS` to a copy
of the file. Real positions never enter the repository. Zones are inferred from where each vehicle dwells in the
first half of its log and the tests replay the second half, so the zones are not fitted to the data they score. The
tests check the engine's mechanics on real noise (batch splits, state round trips, retransmits, late uploads, resets,
payload shape), not route semantics."""

import itertools
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import NamedTuple

import pytest

from rada.core.geo import distance_m
from rada.trips.engine import run
from rada.trips.events import CloseReason
from rada.trips.positions import Position
from rada.trips.zones import Zone, ZoneSet

RECORDS = os.environ.get("RADA_REPLAY_RECORDS")
pytestmark = pytest.mark.skipif(not RECORDS or not Path(RECORDS).is_file(), reason="RADA_REPLAY_RECORDS not set")
SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def route_key_ok(key: str) -> bool:
    sides = key.split("--")
    return len(sides) == 2 and all(len(s) <= 29 and SLUG.fullmatch(s) for s in sides)


@cache
def raw_vehicles() -> dict[str, list[tuple[datetime, Position]]]:
    """Every record as the prototype stored it, retransmits included."""
    out = defaultdict(list)
    with open(RECORDS, encoding="utf-8") as f:
        for n, line in enumerate(f):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            ign = r.get("io", {}).get("239")
            p = Position(
                n,
                datetime.fromisoformat(r["time"]),
                float(r["lat"] or 0),
                float(r["lon"] or 0),
                int(r["speed"] or 0),
                int(r["sats"] or 0),
                None if ign is None else bool(ign),
            )
            out[r["imei"]].append((datetime.fromisoformat(r["received"]), p))
    return dict(out)


@cache
def vehicles() -> dict[str, list[tuple[datetime, Position]]]:
    """One record per (time, place), as `telemetry.ingest_batch` stores them."""
    out = {}
    for imei, recs in raw_vehicles().items():
        seen, kept = set(), []
        for received, p in recs:
            if (p.time, p.lat, p.lon) not in seen:
                seen.add((p.time, p.lat, p.lon))
                kept.append((received, p))
        out[imei] = kept
    return out


def by_time(recs: list[tuple[datetime, Position]]) -> list[Position]:
    return sorted((p for _, p in recs), key=lambda p: (p.time, p.seq))


def dwell_zones(ps: list[Position], k: int = 6) -> ZoneSet:
    dwell, pts = Counter(), defaultdict(list)
    for a, b in itertools.pairwise(ps):
        if a.speed == 0 and a.sats >= 4 and a.has_fix:
            cell = (round(a.lat * 1e6) // 2000, round(a.lon * 1e6) // 2000)
            dwell[cell] += min((b.time - a.time).total_seconds(), 300)
            pts[cell].append((a.lat, a.lon))
    chosen: list[tuple[float, float]] = []
    for cell, _ in dwell.most_common():
        lat = sum(x for x, _ in pts[cell]) / len(pts[cell])
        lon = sum(y for _, y in pts[cell]) / len(pts[cell])
        if all(distance_m(lat, lon, a, b) > 1500 for a, b in chosen):
            chosen.append((lat, lon))
        if len(chosen) == k:
            break
    return ZoneSet(1, tuple(Zone(f"Z{i + 1}", lat, lon, 150, i == 0) for i, (lat, lon) in enumerate(chosen)))


def in_batches(ps: list[Position], zones: ZoneSet, size: int) -> tuple[list[dict], dict[str, dict]]:
    state, cursor, events, trips = None, None, [], {}
    for i in range(0, len(ps), size):
        b = run(state, ps[i : i + size], zones, cursor=cursor)
        state = json.loads(json.dumps(b.state))
        cursor = (b.cursor_time, b.cursor_seq) if b.cursor_time else None
        events += b.events
        trips.update({t["started_at"]: t for t in b.trips})
    return events, trips


def as_worker(recs: list[tuple[datetime, Position]], zones: ZoneSet, poll_s: float) -> tuple[list[dict], int]:
    """Polls every poll_s and reads `time > cursor`, as `telemetry.positions_since` does, so a record that arrives
    after the cursor has passed its device time is never read."""
    arrivals = sorted(recs, key=lambda x: (x[0], x[1].seq))
    state, cursor, events, missed, i = None, None, [], 0, 0
    tick, end = arrivals[0][0].timestamp(), arrivals[-1][0].timestamp() + poll_s
    while tick <= end:
        fresh = []
        while i < len(arrivals) and arrivals[i][0].timestamp() <= tick:
            p = arrivals[i][1]
            if cursor is not None and p.time <= cursor:
                missed += 1
            else:
                fresh.append(p)
            i += 1
        if fresh:
            b = run(state, sorted(fresh, key=lambda p: (p.time, p.seq)), zones, cursor=cursor and (cursor, 0))
            state, cursor = json.loads(json.dumps(b.state)), b.cursor_time
            events += b.events
        tick += poll_s
    return events, missed


class Log(NamedTuple):
    recs: list[tuple[datetime, Position]]
    ps: list[Position]
    zones: ZoneSet
    raw: list[Position]


@pytest.fixture(params=sorted(vehicles()) if RECORDS and Path(RECORDS).is_file() else [], ids=lambda i: i[-4:])
def vehicle(request) -> Log:
    everything = by_time(vehicles()[request.param])
    half = everything[len(everything) // 2].time
    zones = dwell_zones([p for p in everything if p.time < half])
    recs = [(r, p) for r, p in vehicles()[request.param] if p.time >= half]
    raw = [p for p in by_time(raw_vehicles()[request.param]) if p.time >= half]
    return Log(recs, by_time(recs), zones, raw)


def test_any_batch_split_with_state_through_json_gives_the_same_trips(vehicle):
    ps, zones = vehicle.ps, vehicle.zones
    whole = in_batches(ps, zones, len(ps))
    assert whole[0], "no trip closed; the inferred zones are useless for this log"
    for size in (1, 7, 500):
        assert in_batches(ps, zones, size) == whole


def test_every_closed_trip_has_the_published_payload_shape(vehicle):
    ps, zones = vehicle.ps, vehicle.zones
    events, _ = in_batches(ps, zones, 500)
    for e in events:
        p = e["payload"]
        assert e["type"] == "trips.trip_closed"
        assert p["reason"] in set(CloseReason) and p["status"] in {"done", "short"}
        assert p["started_at"] < p["ended_at"] and p["distance_m"] >= 0
        assert route_key_ok(p["route_key"]), p["route_key"]
    ends = [(e["payload"]["started_at"], e["payload"]["ended_at"]) for e in events]
    assert all(a[1] <= b[0] for a, b in itertools.pairwise(ends)), "closed trips overlap"


def test_an_engine_reset_mid_trip_costs_only_the_journey_in_flight(vehicle):
    """`trips.engine_apply` closes the abandoned trip as stale; here, the engine's side: after a reset at any
    batch boundary inside a trip, nothing is invented and every later trip is the one the uninterrupted run made.
    What is lost is the trip in flight and the legs that carry it on outside every zone (each starts `outside`),
    because a fresh engine starts a trip only from a zone it has seen the vehicle dwell at."""
    ps, zones = vehicle.ps, vehicle.zones
    size, state, cursor, before, cuts = 500, None, None, [], []
    for i in range(0, len(ps), size):
        b = run(state, ps[i : i + size], zones, cursor=cursor)
        state, cursor = json.loads(json.dumps(b.state)), (b.cursor_time, b.cursor_seq)
        before += [(i, e["payload"]) for e in b.events]
        if i + size < len(ps) and any(t["status"] == "live" for t in b.trips):
            cuts.append((i + size, cursor))
    assert cuts, "no batch ended inside a trip"

    def key(p):
        return p["started_at"], p["ended_at"], p["route_key"], p["reason"]

    for at, cursor in cuts:
        state, got, resets = {"schema": 999}, [], []
        for i in range(at, len(ps), size):
            b = run(state, ps[i : i + size], zones, cursor=cursor)
            state, cursor = json.loads(json.dumps(b.state)), (b.cursor_time, b.cursor_seq)
            got += [key(e["payload"]) for e in b.events]
            resets.append(b.reset)
        after = [key(p) for i, p in before if i >= at]
        lost = [k for k in after if k not in set(got)]
        assert resets[0] == "unknown_schema" and not any(resets[1:])
        assert got == [k for k in after if k not in lost], "a reset invented, reordered or changed a trip"
        assert lost == after[: len(lost)], "a reset lost a trip other than the one in flight"
        assert all(k[2].startswith("outside--") for k in lost[1:]), lost


def test_a_polling_worker_loses_almost_nothing_to_late_uploads(vehicle):
    events, missed = as_worker(vehicle.recs, vehicle.zones, 10)
    assert missed <= max(10, len(vehicle.recs) // 1000)
    assert events == in_batches(vehicle.ps, vehicle.zones, 500)[0]


def test_retransmitted_records_change_no_trip(vehicle):
    assert len(vehicle.raw) > len(vehicle.ps), "this log has no retransmits to test with"
    assert in_batches(vehicle.raw, vehicle.zones, 500) == in_batches(vehicle.ps, vehicle.zones, 500)
