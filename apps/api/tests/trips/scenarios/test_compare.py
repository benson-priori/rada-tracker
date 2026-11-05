"""`radactl trips compare`: the replay the user reads before engine 3 is switched on. It must count a day the way the
owner would, say it in words they can check, and above all write nothing — the side below raises if the replay so much
as offers a trip to be applied."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from rada.trips.engines import V2, V3
from rada.trips.evaluation import MAX_DAYS, PgCompare, Window, compare
from rada.trips.evaluation.compare import OneVehicle
from rada.trips.evaluation.tally import Comparison, Counts, Pair
from rada.trips.history import HistoryPlan
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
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


def test_a_day_with_no_change_says_so_rather_than_printing_a_difference():
    pair = Pair(Counts(trips=5), Counts(trips=5))

    assert "trips 5 -> 5, the same" in pair.in_words("Mon 02 Nov", 11)


def test_a_tenant_with_no_vehicle_in_the_window_says_so():
    assert "No vehicle of this tenant" in Comparison(28, 2, 3).report()


def test_the_live_side_reads_only_and_holds_no_write_call():
    calls = [n for n in dir(PgCompare) if not n.startswith("_")]

    assert sorted(calls) == ["positions", "vehicles", "zones"]
