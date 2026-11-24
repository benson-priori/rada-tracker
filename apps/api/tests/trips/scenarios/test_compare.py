"""`radactl trips compare`: the replay the user reads before engine 3 is switched on. It must count a day the way the
owner would, say it in words they can check, and above all write nothing — the side below raises if the replay so much
as offers a trip to be applied."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from rada.trips.engines import V2, V3
from rada.trips.evaluation import MAX_DAYS, PgCompare, Window, compare, compare_new_zones
from rada.trips.evaluation.compare import OneVehicle
from rada.trips.evaluation.tally import Comparison, Counts, Differences, Pair
from rada.trips.history import HistoryPlan
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
from rada.trips.zones import ZoneKind, ZoneSet
from tests.trips.scenarios.cbd import loops, real_run, service_zones, stage_zones

TENANT = uuid4()
VEHICLE = uuid4()
PLATE = "KDA 123A"


class FakeSide:
    """One vehicle whose window holds the positions given, served in pages as the live side serves them."""

    def __init__(self, positions: list[Position], zones=None) -> None:
        self.all = positions
        self.zone_set = zones or stage_zones()
        self.reads = 0

    async def vehicles(self, tenant: UUID):
        assert tenant == TENANT
        return [(VEHICLE, PLATE, "350000000000001")]

    async def zones(self, tenant: UUID):
        return self.zone_set

    async def positions(self, vehicle: UUID, after: datetime, until: datetime, limit: int) -> list[Position]:
        self.reads += 1
        found = [p for p in self.all if after < p.time < until]
        return found[:limit]


def engines():
    return V2(MachineConfig()), V3(NoiseConfig())


async def comparison(positions: list[Position], zones=None, days: int = 28) -> tuple[Comparison, FakeSide]:
    side = FakeSide(positions, zones)
    at = max(p.time for p in positions) + timedelta(hours=1)
    out = await compare(side, TENANT, Window.ending(at, days), *engines())
    return out, side


@pytest.mark.asyncio
async def test_four_holding_loops_read_as_four_trips_today_and_one_noise_run_under_engine_3():
    out, _ = await comparison(loops(4).positions)

    [vehicle] = out.vehicles
    assert vehicle.plate == PLATE
    total = vehicle.total
    assert (total.before.trips, total.after.trips) == (4, 0)
    assert total.after.runs["loop"] == 1 and total.after.loops["loop"] == 4
    assert total.before.noise_runs == 0


@pytest.mark.asyncio
async def test_the_report_lists_each_trip_engine_3_no_longer_counts():
    out, _ = await comparison(loops(4).positions)

    [vehicle] = out.vehicles
    assert (vehicle.changes.same, len(vehicle.changes.gone), vehicle.changes.new) == (0, 4, [])
    report = out.report()
    assert "trip by trip: 0 the same, 4 no longer trips, 0 new, 0 changed" in report
    assert report.count("no longer a trip: ") == 4


@pytest.mark.asyncio
async def test_a_real_run_is_the_same_trip_under_both_engines_not_only_the_same_count():
    out, _ = await comparison(real_run().positions)

    changes = out.vehicles[0].changes
    assert (changes.same, changes.gone, changes.new, changes.moved) == (1, [], [], [])


def trip(start: str, end: str, metres: int = 5000) -> dict:
    return {
        "started_at": f"2026-11-03T{start}:00+00:00",
        "ended_at": f"2026-11-03T{end}:00+00:00",
        "distance_m": metres,
    }


def test_equal_totals_with_a_swapped_trip_show_as_one_gone_and_one_new():
    changes = Differences.between([trip("05:00", "05:40")], [trip("07:00", "07:40")])

    assert (changes.same, len(changes.gone), len(changes.new), changes.moved) == (0, 1, 1, [])


def test_a_trip_whose_end_moved_is_one_change_and_a_small_shift_is_the_same_trip():
    moved = Differences.between([trip("05:00", "05:40")], [trip("05:00", "06:10")])
    small = Differences.between([trip("05:00", "05:40")], [trip("05:02", "05:40")])

    assert (moved.same, len(moved.moved), moved.gone, moved.new) == (0, 1, [], [])
    assert (small.same, small.moved) == (1, [])


def test_one_long_trip_split_in_two_keeps_the_better_match_and_shows_the_rest_as_new():
    changes = Differences.between([trip("05:00", "06:00")], [trip("05:00", "05:45"), trip("05:50", "06:00")])

    assert (len(changes.moved), len(changes.new), changes.gone) == (1, 1, [])


def test_a_trip_prints_in_nairobi_time():
    changes = Differences.between([trip("05:00", "05:40", 12300)], [])

    assert list(changes.lines()) == ["no longer a trip: Tue 03 Nov 08:00 to 08:40, 12.3 km, ended at no zone"]


@pytest.mark.asyncio
async def test_a_real_run_counts_as_one_trip_under_both_engines():
    out, _ = await comparison(real_run().positions)

    total = out.vehicles[0].total
    assert (total.before.trips, total.after.trips) == (1, 1)
    assert total.after.noise_runs == 0


@pytest.mark.asyncio
async def test_the_report_names_the_vehicle_the_day_and_the_noise_in_words_the_user_can_check():
    out, _ = await comparison(loops(3).positions)
    report = out.report()

    assert "Nothing was written" in report
    assert "engine 2, the one in force, against engine 3" in report
    assert PLATE in report
    assert "trips 3 -> 0, 3 fewer" in report
    assert "noise runs: stage loops 1 (3 loops)" in report
    assert "all 28 days" in report


@pytest.mark.asyncio
async def test_a_service_visit_is_named_by_its_kind_in_the_report():
    from tests.trips.scenarios.cbd import CAR_WASH_AT, service_visit

    out, _ = await comparison(service_visit(CAR_WASH_AT, 40 * 60).positions, service_zones())

    assert "noise runs: car wash 1" in out.report()
    assert "trips 1 -> 0, 1 fewer" in out.report()


@pytest.mark.asyncio
async def test_each_engine_makes_its_own_pass_so_neither_can_move_the_others_cursor():
    _, side = await comparison(loops(2).positions)

    assert side.reads >= 4, "two engines, each reading until a page comes back empty"


@pytest.mark.asyncio
async def test_the_replay_side_refuses_to_apply_anything():
    side = OneVehicle(FakeSide([]), HistoryPlan("1", datetime.now(UTC), datetime.now(UTC), stage_zones()), None)

    with pytest.raises(AssertionError, match="never writes"):
        await side.apply(VEHICLE, [{"started_at": "2026-11-01T06:00:00+00:00"}], 3)


def test_a_window_longer_than_the_most_days_allowed_is_refused():
    with pytest.raises(ValueError, match="days_invalid"):
        Window.ending(datetime.now(UTC), MAX_DAYS + 1)
    with pytest.raises(ValueError, match="days_invalid"):
        Window.ending(datetime.now(UTC), 0)


def a_terminus_taken_for_a_petrol_station() -> ZoneSet:
    """What a provider can do to a terminus beside some pumps when the place is not on the stage catalogue."""
    base = stage_zones()
    taken = tuple(
        replace(z, main=False, kind=ZoneKind.FUEL) if z.name == "Dagoretti Terminus" else z for z in base.zones
    )
    return replace(base, version=base.version + 1, zones=taken)


async def new_zones_replay(positions: list[Position], proposed: ZoneSet) -> tuple[list[Comparison], FakeSide]:
    side = FakeSide(positions)
    at = max(p.time for p in positions) + timedelta(hours=1)
    return await compare_new_zones(side, TENANT, Window.ending(at, 28), *engines(), proposed), side


@pytest.mark.asyncio
async def test_new_zones_show_what_publishing_them_alone_would_do_to_the_engine_in_force():
    (zones_alone, with_engine_3), _ = await new_zones_replay(
        real_run().positions, a_terminus_taken_for_a_petrol_station()
    )

    assert (zones_alone.total.before.trips, zones_alone.total.after.trips) == (1, 1)
    [(was, now)] = zones_alone.changes.moved
    assert (was.status, was.end_zone) == ("done", "Dagoretti Terminus")
    assert (now.status, now.end_zone) == ("short", None)
    assert "short, ended at no zone" in zones_alone.report()
    assert with_engine_3.total.before.trips == zones_alone.total.before.trips
    assert with_engine_3.total.after.runs["fuel"] == 1


@pytest.mark.asyncio
async def test_new_zones_the_same_as_todays_change_nothing_under_the_engine_in_force():
    (zones_alone, _), _ = await new_zones_replay(real_run().positions, stage_zones())

    assert zones_alone.changes.same == 1
    assert (zones_alone.changes.gone, zones_alone.changes.new, zones_alone.changes.moved) == ([], [], [])


@pytest.mark.asyncio
async def test_the_report_names_each_of_the_three_setups_and_says_nothing_was_written():
    (zones_alone, with_engine_3), _ = await new_zones_replay(real_run().positions, stage_zones())

    first, second = zones_alone.report(), with_engine_3.report()
    assert first.startswith(
        "Trips under engine 2 on the published zones, as it runs today, against engine 2 on the new zones, which is "
        "what publishing them alone would do, over the last 28 days."
    )
    assert second.startswith(
        "Trips under engine 2 on the published zones, as it runs today, against engine 3 on the new zones, over the "
        "last 28 days."
    )
    assert "Nothing was written" in first and "Nothing was written" in second


@pytest.mark.asyncio
async def test_today_is_replayed_once_per_vehicle_however_many_setups_stand_beside_it():
    _, three = await new_zones_replay(real_run().positions, stage_zones())
    _, two = await comparison(real_run().positions)

    assert three.reads == two.reads * 3 // 2


def ended(status: str, end_zone: str | None) -> dict:
    return {
        "started_at": "2026-11-02T06:00:00+00:00",
        "ended_at": "2026-11-02T07:00:00+00:00",
        "distance_m": 12000,
        "status": status,
        "end_zone": end_zone,
    }


def test_a_trip_at_the_same_times_with_another_status_is_told_differently():
    changes = Differences.between([ended("done", "Kencom")], [ended("short", None)])

    assert (changes.same, len(changes.moved)) == (0, 1)


def test_a_new_name_for_the_same_end_place_is_not_a_different_trip():
    changes = Differences.between([ended("done", "Place 12")], [ended("done", "Kencom Bus Station")])

    assert (changes.same, changes.moved) == (1, [])


def test_a_day_with_no_change_says_so_rather_than_printing_a_difference():
    pair = Pair(Counts(trips=5), Counts(trips=5))

    assert "trips 5 -> 5, the same" in pair.in_words("Mon 02 Nov", 11)


def test_a_tenant_with_no_vehicle_in_the_window_says_so():
    assert "No vehicle of this tenant" in Comparison(28, "engine 2", "engine 3").report()


def test_the_live_side_reads_only_and_holds_no_write_call():
    calls = [n for n in dir(PgCompare) if not n.startswith("_")]

    assert sorted(calls) == ["positions", "vehicles", "zones"]
