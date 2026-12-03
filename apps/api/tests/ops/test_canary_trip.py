from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from rada.devices import codec
from rada.ops import canary as c, canary_trip as ct
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
from rada.trips.telemetry import to_position

HOME = c.NAIROBI
END = datetime(2026, 12, 3, 9, 0, 0, tzinfo=UTC)


def stored(records, first_seq: int = 1) -> list[Position]:
    """The records as the listener stores them and the worker reads them: through the codec and `to_position`."""
    _, parsed = codec.parse_avl(c.encode_avl(list(records)))
    return [
        to_position(
            {
                "seq": first_seq + i,
                "time": datetime.fromisoformat(r["time"]),
                "lat": r["lat"],
                "lon": r["lon"],
                "speed": r["speed"],
                "sats": r["sats"],
                "io": r["io"],
                "quarantined": False,
            }
        )
        for i, r in enumerate(parsed)
    ]


def test_on_the_seeded_thresholds_both_engines_close_the_drive_as_one_done_trip():
    config = NoiseConfig()
    drive = ct.plan(config, HOME, END)
    assert drive.last == END and drive.first < END and len(drive.records) <= ct.MAX_FIXES
    assert all(datetime.fromisoformat(r["time"]).microsecond == 0 for r in drive.records)
    assert ct.judge(drive, stored(drive.records), config) == (
        f"engines v2 and v3 closed a synthetic CANARY-A to CANARY-B trip on the active thresholds from "
        f"{len(drive.records)} stored positions; the worker loop is covered by worker-heartbeat and "
        "trips.job_engine_behind"
    )


PRODUCTION_V1_OFF = {"arrive_min_stay_s": 0, "park_radius_m": 0.0, "edge_m": 0.0}
"""Production's active thresholds row, version 1, on 2026-12-03: every rule added since (the arrival stay of 0078, the
yard move and terminus edge of 0080) is 0, which is off. `test_canary_trip_pg` reads the migrated row itself."""


def test_on_productions_thresholds_with_every_new_rule_off_both_engines_close_the_drive():
    config = replace(NoiseConfig(), **PRODUCTION_V1_OFF)
    drive = ct.plan(config, HOME, END)
    assert ct.judge(drive, stored(drive.records), config).startswith("engines v2 and v3 closed a synthetic")


@pytest.mark.parametrize("pings", [1, 2, 10])
@pytest.mark.parametrize("stay", [0, 120, 300])
@pytest.mark.parametrize(("confirm", "window"), [(100, 60), (1000, 600), (3000, 600), (20000, 7200)])
@pytest.mark.parametrize("jump", [60, 400])
def test_the_drive_follows_the_thresholds_staff_can_set(pings, stay, confirm, window, jump):
    config = replace(
        NoiseConfig(),
        zone_debounce_pings=pings,
        arrive_min_stay_s=stay,
        confirm_travel_m=confirm,
        first_checkpoint_window_s=window,
        jump_kmh=jump,
        min_sats=12,
        arrive_stay_m=10,
    )
    drive = ct.plan(config, HOME, END)
    assert len(drive.records) <= ct.MAX_FIXES and drive.last == END
    assert ct.judge(drive, stored(drive.records), config).startswith("engines v2 and v3 closed a synthetic")


def test_a_drive_that_cannot_be_planned_says_so():
    with pytest.raises(ValueError, match="drive_end_invalid"):
        ct.plan(NoiseConfig(), HOME, datetime(2026, 12, 3, 9, 0, 0))
    with pytest.raises(ValueError, match="drive_end_invalid"):
        ct.plan(NoiseConfig(), HOME, END.replace(microsecond=500_000))
    impossible = replace(NoiseConfig(), zone_debounce_pings=10, first_checkpoint_window_s=60, jump_kmh=60)
    with pytest.raises(ValueError, match="drive_too_long"):
        ct.plan(replace(impossible, confirm_travel_m=20000.0), HOME, END)


def test_other_positions_of_the_tracker_in_the_same_span_are_not_the_drives():
    config = NoiseConfig()
    drive = ct.plan(config, HOME, END)
    earlier = ct.plan(config, HOME, END - timedelta(seconds=45))
    steps = [c.synthetic_record(i, at=END - timedelta(seconds=10 * (3 - i))) for i in range(3)]
    mixed = sorted(
        stored(drive.records, 1) + stored(earlier.records, 100) + stored(steps, 200), key=lambda p: (p.time, p.seq)
    )
    assert len(drive.mine(mixed)) == len(drive.records)
    assert ct.judge(drive, mixed, config).startswith("engines v2 and v3 closed a synthetic")


def test_a_drive_the_store_lost_part_of_fails_naming_how_much():
    config = NoiseConfig()
    drive = ct.plan(config, HOME, END)
    with pytest.raises(RuntimeError, match=rf"^2 of {len(drive.records)} drive positions not readable"):
        ct.judge(drive, stored(drive.records)[:-2], config)
    with pytest.raises(RuntimeError, match="quarantined"):
        ct.judge(drive, [], config)


def test_an_engine_that_no_longer_closes_the_drive_fails_naming_what_it_made():
    planned = replace(NoiseConfig(), arrive_min_stay_s=0)
    drive = ct.plan(planned, HOME, END)
    stricter = replace(planned, arrive_min_stay_s=300)
    with pytest.raises(RuntimeError) as e:
        ct.judge(drive, stored(drive.records), stricter)
    assert str(e.value) == "engine v2 made a live trip CANARY-A to nowhere yet, not one done trip CANARY-A to CANARY-B"
    farther = replace(planned, confirm_travel_m=planned.confirm_travel_m * 20)
    with pytest.raises(RuntimeError, match=r"^engine v2 made no trip \(excursions: 1\), not one done trip"):
        ct.judge(drive, stored(drive.records), farther)


class FakeDb:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    async def call(self, fn, imei, after, limit):
        self.calls.append((fn, imei, after, limit))
        later = [r for r in self.rows if r["time"] > after]
        return later[:limit]

    async def close(self):
        pass


async def test_the_pg_source_reads_every_page_of_the_span_through_the_workers_reader(monkeypatch):
    drive = ct.plan(NoiseConfig(), HOME, END)
    rows = [
        {
            "seq": i,
            "time": p.time,
            "lat": p.lat,
            "lon": p.lon,
            "speed": p.speed,
            "sats": p.sats,
            "io": {"239": 1},
            "quarantined": False,
        }
        for i, p in enumerate(stored(drive.records), 1)
    ]
    after_span = {**rows[-1], "seq": 999, "time": drive.last + timedelta(seconds=5)}
    db = FakeDb([*rows, after_span])
    monkeypatch.setattr(ct, "PAGE", 4)
    got = await ct.PgTripSource(db).positions("001000000000017", drive.first, drive.last)
    assert [p.seq for p in got] == [r["seq"] for r in rows]
    assert {call[0] for call in db.calls} == {"telemetry.positions_since"} and len(db.calls) > 1
    assert db.calls[0][2] == drive.first - timedelta(microseconds=1)
