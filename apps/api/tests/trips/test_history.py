import argparse
import asyncio
import io
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from rada.ops import legacy_cli
from rada.trips import engine, history
from rada.trips.engine import cut, run
from rada.trips.trip import iso
from tests.trips.tracks import Track, zones

VEHICLE = uuid4()
IMEI = "354002395635202"
OPEN_AT_END = (
    Track()
    .dwell(300)
    .drive(east_m=5000)
    .dwell(300)
    .drive(east_m=5000)
    .dwell(300)
    .drive(east_m=-4000)
    .drive(east_m=2500)
    .dwell(11 * 60, ignition=False)
    .drive(east_m=-8500)
    .dwell(300)
    .drive(east_m=3000)
)


def twinned(track: Track):
    return [replace(q, seq=2 * i + k) for i, p in enumerate(track.positions) for k, q in enumerate((p, p))]


class FakeHistory:
    """Serves the span as `trips.history_positions` does: after a time, at most `limit` rows, never splitting a time
    group, so a page can come back short with more to follow."""

    def __init__(self, positions):
        self.all = positions
        self.chunks: list[int] = []

    async def plan(self, vehicle):
        return history.HistoryPlan(IMEI, self.all[0].time, self.all[-1].time + timedelta(seconds=1), zones())

    async def positions(self, vehicle, after, limit):
        rest = [p for p in self.all if after is None or p.time > after]
        if len(rest) <= limit:
            return rest
        return [p for p in rest[:limit] if p.time != rest[limit].time]

    async def apply(self, vehicle, trips):
        assert all(t["status"] in ("done", "short") for t in trips)
        self.chunks.append(len(trips))
        return len(trips)


def expected(positions):
    whole = run(None, positions, zones())
    return [t for t in whole.trips if t["status"] != "live"] + cut(whole.state)


@pytest.mark.parametrize("page,closes", [(7, 1), (2, 1), (50, 2), (100_000, engine.MAX_CLOSES)])
def test_pages_and_early_stops_replay_the_same_trips_as_one_pass(monkeypatch, page, closes):
    positions = twinned(OPEN_AT_END)
    one_pass = expected(positions)
    monkeypatch.setattr(history, "PAGE", page)
    monkeypatch.setattr(engine, "MAX_CLOSES", closes)

    out = asyncio.run(history.replay(FakeHistory(positions), VEHICLE))

    assert out.trips == one_pass
    assert len(out.trips) == 5 and one_pass[-1]["reason"] == "gap"
    assert out.total().positions == len(positions), "every position is counted once, however often it was read"


def test_the_trip_open_at_the_end_of_the_span_is_cut_at_its_last_position():
    out = asyncio.run(history.replay(FakeHistory(OPEN_AT_END.positions), VEHICLE))

    last = out.trips[-1]
    assert (last["status"], last["reason"]) == ("short", "gap")
    assert last["ended_at"] == iso(OPEN_AT_END.positions[-1].time)
    assert all(t["status"] != "live" for t in out.trips)


def test_a_span_with_no_confirmed_trip_open_cuts_nothing():
    assert cut(None) == []
    assert cut(run(None, Track().dwell(600).positions, zones()).state) == []


def test_the_trips_are_written_in_chunks_the_procedure_takes(monkeypatch):
    monkeypatch.setattr(history, "APPLY_MAX", 2)
    side = FakeHistory(OPEN_AT_END.positions)
    out = asyncio.run(history.replay(side, VEHICLE))

    asyncio.run(history.write(side, VEHICLE, out))

    assert max(side.chunks) == 2 and sum(side.chunks) == len(out.trips) == out.written


@pytest.mark.parametrize("yes", [False, True])
def test_the_replay_prints_the_trips_per_day_and_writes_only_when_told(yes):
    side, out, err = FakeHistory(OPEN_AT_END.positions), io.StringIO(), io.StringIO()

    code = asyncio.run(legacy_cli.replay(argparse.Namespace(vehicle=VEHICLE, yes=yes), side, out, err))

    text, n = out.getvalue(), len(expected(OPEN_AT_END.positions))
    assert f"replays vehicle {VEHICLE} ({IMEI})" in text and "zone set version 1" in text
    assert f"{OPEN_AT_END.positions[0].time.date()!s:10} {len(OPEN_AT_END.positions):9} {n:5}" in text
    assert "read " in err.getvalue()
    if yes:
        assert code == 0 and side.chunks == [n] and f"wrote {n} history trips" in text
    else:
        assert code == 1 and side.chunks == [] and f"pass --yes to write these {n} trips" in text
