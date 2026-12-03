import asyncio
from uuid import uuid4

import pytest

from rada.trips import history, rerun
from rada.trips.engine import EngineConfig
from rada.trips.engine_store import EngineStore
from rada.trips.engines import V1, V2, V3, fixed, per_tenant
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig
from rada.trips.runner import TripRunner
from rada.trips.telemetry import PositionReader
from tests.trips.test_history import FakeHistory
from tests.trips.test_rerun import FakeSide, FakeStore, job
from tests.trips.test_runner import BUDGET, IMEI_1, IMEI_2, TENANT_A, TENANT_B, Fake, rows_of, work
from tests.trips.tracks import T0, Track, zones

VEHICLE = uuid4()
ENGINES = [(None, 1), (V1(), 1), (V2(), 2)]


def a_run():
    return Track().dwell(300).drive(east_m=10000).dwell(300).positions


@pytest.mark.parametrize("engine", [V1(), V2()])
def test_each_engine_names_its_version_on_the_batch_it_makes(engine):
    batch = engine.run(None, a_run(), zones())
    assert batch.engine_version == engine.version
    assert [(t["status"], t["end_zone"]) for t in batch.trips] == [("done", "Bravo Terminus")]


def test_each_engine_runs_with_the_config_it_was_given():
    for engine in (V1(EngineConfig(min_sats=99)), V2(MachineConfig(min_sats=99))):
        assert engine.run(None, a_run(), zones()).trips == []


def test_only_version_2_records_excursions_and_its_cut_ends_an_open_one():
    positions = Track().dwell(300).drive(east_m=300).positions
    v1, v2 = V1(), V2()
    assert v1.cut(v1.run(None, positions, zones()).state) == ([], [])
    trips, excursions = v2.cut(v2.run(None, positions, zones()).state)
    assert trips == [] and [x["returned_at"] for x in excursions] == [None]


@pytest.mark.parametrize(("engine", "version"), ENGINES)
async def test_the_runner_writes_each_batch_under_its_engines_version(engine, version):
    fake = Fake([work(VEHICLE, TENANT_A, IMEI_1)], {IMEI_1: rows_of(IMEI_1, a_run())})
    engines = None if engine is None else fixed(engine)
    runner = TripRunner(EngineStore(fake.db), PositionReader(fake.db), fake.zones, budget=BUDGET, engines=engines)
    await runner.run_once(limit=10, concurrency=1, stop=asyncio.Event())
    assert fake.db.args_of("trips.engine_apply")[4] == version


class Counted:
    """An engine choice that counts how often it is asked."""

    def __init__(self, *engines):
        self.engines = iter(engines)
        self.asked = 0

    async def __call__(self, tenant=None):
        self.asked += 1
        return next(self.engines)


async def test_the_runner_chooses_an_engine_once_per_tenant_per_pass_and_not_at_all_for_an_empty_one():
    listed = [work(VEHICLE, TENANT_A, IMEI_1), work(uuid4(), TENANT_A, IMEI_2)]
    fake = Fake(listed, {imei: rows_of(imei, a_run()) for imei in (IMEI_1, IMEI_2)})
    choice = Counted(V1(), V1())
    runner = TripRunner(EngineStore(fake.db), PositionReader(fake.db), fake.zones, budget=BUDGET, engines=choice)
    ran = await runner.run_once(limit=10, concurrency=2, stop=asyncio.Event())
    assert choice.asked == 1 and ran.outcomes == {"applied": 2}
    idle = TripRunner(EngineStore(Fake([], {}).db), PositionReader(fake.db), fake.zones, budget=BUDGET, engines=choice)
    await idle.run_once(limit=10, concurrency=2, stop=asyncio.Event())
    assert choice.asked == 1


async def test_two_tenants_of_one_pass_are_written_under_their_own_engines():
    listed = [work(VEHICLE, TENANT_A, IMEI_1), work(uuid4(), TENANT_B, IMEI_2)]
    fake = Fake(listed, {imei: rows_of(imei, a_run()) for imei in (IMEI_1, IMEI_2)})
    switched = {TENANT_A: 3, TENANT_B: 2}

    async def version(tenant):
        return switched[tenant]

    async def thresholds():
        return MachineConfig()

    engines = per_tenant(version, thresholds)
    runner = TripRunner(EngineStore(fake.db), PositionReader(fake.db), fake.zones, budget=BUDGET, engines=engines)
    await runner.run_once(limit=10, concurrency=1, stop=asyncio.Event())
    assert sorted(args[4] for fn, args in fake.db.calls if fn == "trips.engine_apply") == [2, 3]


async def test_the_thresholds_and_the_switch_are_one_wait_so_the_worker_can_still_start():
    in_flight: list[str] = []
    both = asyncio.Event()

    async def arrive(read):
        in_flight.append(read)
        if len(in_flight) == 2:
            both.set()
        await both.wait()

    async def version(tenant):
        await arrive("switch")
        return 2

    async def thresholds():
        await arrive("thresholds")
        return MachineConfig()

    async with asyncio.timeout(1):
        await per_tenant(version, thresholds)(TENANT_A)


async def test_a_tenant_nobody_switched_is_on_version_2_and_keeps_the_thresholds_in_force():
    async def version(tenant):
        return 2

    async def thresholds():
        return MachineConfig(min_sats=7)

    chosen = await per_tenant(version, thresholds)(TENANT_A)
    assert chosen.version == 2 and chosen.config.min_sats == 7


async def test_a_switched_tenant_is_on_version_3_with_version_2s_thresholds_and_the_noise_seeds():
    async def version(tenant):
        return 3

    async def thresholds():
        return MachineConfig(min_sats=7)

    chosen = await per_tenant(version, thresholds)(TENANT_A)
    assert chosen.version == 3 and chosen.config.min_sats == 7 and chosen.config.loop_max_m == 1500


async def test_a_switched_tenant_runs_on_the_loop_and_park_settings_staff_set():
    async def version(tenant):
        return 3

    async def thresholds():
        return NoiseConfig(min_sats=7, loop_max_m=700, loop_merge_s=600, park_radius_m=4000)

    chosen = await per_tenant(version, thresholds)(TENANT_A)
    config = chosen.config
    assert (config.min_sats, config.loop_max_m, config.loop_merge_s, config.park_radius_m) == (7, 700, 600, 4000)


@pytest.mark.parametrize("switched_to", [2, 3])
async def test_either_engine_stamps_each_trip_with_the_thresholds_version_it_read(switched_to):
    async def version(tenant):
        return switched_to

    async def thresholds():
        return MachineConfig(version=5)

    chosen = await per_tenant(version, thresholds)(TENANT_A)
    assert chosen.version == switched_to
    assert [t["threshold_version"] for t in chosen.run(None, a_run(), zones()).trips] == [5]


@pytest.mark.parametrize(("engine", "version"), ENGINES)
async def test_a_replayed_history_is_written_under_its_engines_version(engine, version):
    side = FakeHistory(a_run())
    out = await history.replay(side, VEHICLE, engine)
    await history.write(side, VEHICLE, out)
    assert out.engine_version == version and out.written == 1
    assert side.versions == {version}


class VersionedSide(FakeSide):
    def __init__(self, positions):
        super().__init__(positions)
        self.versions: list[int] = []

    async def apply(self, vehicle, window, plan, engine_version):
        self.versions.append(engine_version)
        return await super().apply(vehicle, window, plan, engine_version)


@pytest.mark.parametrize(("engine", "version"), ENGINES)
async def test_a_rerun_is_written_under_its_engines_version(engine, version):
    side = VersionedSide(a_run())
    done = await rerun.rerun(side, VEHICLE, a_run()[0].time.date(), engine)
    assert done.trips == 1 and side.versions == [version]


class VersionedStore(FakeStore):
    def __init__(self, listed, tenants=None):
        super().__init__(listed, tenants=tenants)
        self.versions: list[int] = []
        self.written: dict = {}

    async def apply(self, vehicle, window, plan, engine_version):
        self.versions.append(engine_version)
        self.written[vehicle] = engine_version
        return await super().apply(vehicle, window, plan, engine_version)


async def test_the_rerun_job_chooses_its_engine_once_per_tenant_per_page_and_not_at_all_for_an_empty_one():
    store = VersionedStore([(uuid4(), T0.date()), (uuid4(), T0.date())])
    choice = Counted(V2())
    ran = await job(store, 10, engines=choice).run_once(asyncio.Event())
    assert choice.asked == 1 and ran.rebuilt == 2 and store.versions == [2, 2]
    await job(VersionedStore([]), 10, engines=choice).run_once(asyncio.Event())
    assert choice.asked == 1


async def test_the_rerun_job_rebuilds_each_tenants_days_under_the_engine_that_tenant_is_switched_to():
    on_3, on_2, also_on_3 = uuid4(), uuid4(), uuid4()
    tenants = {on_3: TENANT_A, on_2: TENANT_B, also_on_3: TENANT_A}
    store = VersionedStore([(v, T0.date()) for v in tenants], tenants)
    switched = {TENANT_A: 3, TENANT_B: 2}
    asked = []

    async def version(tenant):
        asked.append(tenant)
        return switched[tenant]

    async def thresholds():
        return MachineConfig()

    ran = await job(store, 10, engines=per_tenant(version, thresholds)).run_once(asyncio.Event())
    assert ran.rebuilt == 3 and store.written == {on_3: V3().version, on_2: V2().version, also_on_3: V3().version}
    assert sorted(asked) == sorted([TENANT_A, TENANT_B])
