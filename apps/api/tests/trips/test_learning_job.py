import asyncio
import logging
import threading
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from rada.adapters.clock.fake import FakeClock
from rada.core.errors import Conflict, DbUnavailable, Invalid
from rada.core.geo import distance_m
from rada.fleet.models import EngineZones, LearningTenant, RoutesPublished
from rada.trips import learning_job
from rada.trips.learning_job import LearningRun, RouteLearningJob
from rada.trips.machine import MachineConfig
from rada.trips.models import LearningTrip
from rada.trips.norms import NormConfig, NormTrip
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
from rada.trips.route_learning import WINDOW, plan
from tests.trips.tracks import ALPHA, BRAVO, T0, Track

A, B = str(uuid4()), str(uuid4())
NOW = T0 + timedelta(days=5)
ZONES = [
    {"id": A, "name": "Alpha Stage", "lat": ALPHA[0], "lon": ALPHA[1], "radius_m": 100, "main": True},
    {"id": B, "name": "Bravo Terminus", "lat": BRAVO[0], "lon": BRAVO[1], "radius_m": 100, "main": True},
]
LOGGER = "rada.trips.learning"
BUDGET = timedelta(minutes=1)
NORM_KEYS = {
    "route_key",
    "band",
    "trips",
    "duration_p25_s",
    "duration_p50_s",
    "duration_p75_s",
    "distance_p25_m",
    "distance_p50_m",
    "distance_p75_m",
    "distance_source",
}


def along(c: dict) -> float:
    """How far a published checkpoint lies from the Alpha Stage terminus, the origin of every learned run."""
    return distance_m(ALPHA[0], ALPHA[1], c["lat"], c["lon"])


def three_days() -> list[tuple[LearningTrip, list[Position]]]:
    vehicle, out = uuid4(), []
    for day in range(3):
        track = Track(at=T0 + timedelta(days=day), here=ALPHA)
        track.drive(east_m=10000)
        p = track.positions
        out.append((LearningTrip(uuid4(), vehicle, p[0].time, p[-1].time, "Alpha Stage", "Bravo Terminus", 3), p))
    return out


class Store:
    """The learning's reads and publish over tenants whose sets are published as version 3. A publish of the routes
    in force publishes nothing, as the procedure does; one that changes them publishes the next version. A tenant in
    `gone` has no published set by the time it is learned, one in `fail` raises at its publish, and the zones read of
    one in `hang` never returns."""

    def __init__(self, tenants: list[UUID], config: MachineConfig | None = None):
        runs = {t: three_days() for t in tenants}
        self.rows = {t: sorted((trip for trip, _ in r), key=lambda t: (t.started_at, t.id)) for t, r in runs.items()}
        self.by_vehicle = {trip.vehicle_id: p for r in runs.values() for trip, p in r}
        self.version = dict.fromkeys(tenants, 3)
        self.engines = dict.fromkeys(tenants, 2)
        """Which engine builds each tenant's trips, as `trips.engine_version_for` answers: 2 until one is switched."""
        self.routes: dict[UUID, list] = {t: [] for t in tenants}
        self.config = config or MachineConfig()
        self.gone: set[UUID] = set()
        self.fail: dict[UUID, Exception] = {}
        self.hang: set[UUID] = set()
        self.listings: list[UUID | None] = []
        self.reads: list[tuple] = []
        self.published: list[tuple] = []
        self.thresholds_read = 0
        self.norm_settings: NormConfig | Exception = NormConfig((5, 10, 16, 20), 2, 180)
        self.norm_settings_read = 0
        self.norm_rows: dict[UUID, list[NormTrip]] = {t: [] for t in tenants}
        self.norm_reads: list[tuple] = []
        self.norms: dict[UUID, list] = {}
        self.norms_fail: dict[UUID, Exception] = {}

    async def tenants(self, after, limit):
        self.listings.append(after)
        ids = sorted(t for t in self.rows if after is None or t > after)[:limit]
        return [LearningTenant(t, self.version[t]) for t in ids]

    async def zones(self, tenant):
        if tenant in self.hang:
            await asyncio.Event().wait()
        return None if tenant in self.gone else EngineZones(uuid4(), self.version[tenant], ZONES, self.routes[tenant])

    async def thresholds(self):
        self.thresholds_read += 1
        return self.config

    async def engine_version(self, tenant):
        return self.engines[tenant]

    async def trips(self, tenant, from_, to, after_started, after_id, limit):
        self.reads.append((tenant, from_, to))
        rows = [t for t in self.rows[tenant] if from_ <= t.started_at < to]
        if after_started is not None:
            rows = [t for t in rows if (t.started_at, t.id) > (after_started, after_id)]
        return rows[:limit]

    async def positions(self, vehicle, after, until, limit):
        return [p for p in self.by_vehicle[vehicle] if after < p.time < until][:limit]

    async def publish(self, tenant, version, routes):
        if tenant in self.fail:
            raise self.fail[tenant]
        if routes == self.routes[tenant]:
            return RoutesPublished(uuid4(), version, False, len(routes), 0)
        self.routes[tenant] = routes
        self.version[tenant] = version + 1
        self.published.append((tenant, version, [(r["origin"], r["destination"]) for r in routes]))
        return RoutesPublished(uuid4(), version + 1, True, len(routes), 4)

    async def norm_config(self):
        self.norm_settings_read += 1
        if isinstance(self.norm_settings, Exception):
            raise self.norm_settings
        return self.norm_settings

    async def norm_trips(self, tenant, from_, to, after_started, after_id, limit):
        """`trips.route_norm_trips`: the closed trips with a route key started in the window, by (start, id)."""
        self.norm_reads.append((tenant, from_, to, after_started, limit))
        rows = sorted(
            (t for t in self.norm_rows[tenant] if from_ <= t.started_at < to), key=lambda t: (t.started_at, t.id)
        )
        if after_started is not None:
            rows = [t for t in rows if (t.started_at, t.id) > (after_started, after_id)]
        return rows[:limit]

    async def norms_apply(self, tenant, rows):
        """`trips.route_norms_apply`: replaces the tenant's rows whole, refusing a row not shaped as it takes them."""
        if tenant in self.norms_fail:
            raise self.norms_fail[tenant]
        if len(rows) > 5000 or any(set(r) != NORM_KEYS or r["trips"] < 1 for r in rows):
            raise Invalid(code="norms_invalid")
        self.norms[tenant] = list(rows)
        return len(rows)


def job(store: Store, limit: int = 10, budget: timedelta = BUDGET) -> RouteLearningJob:
    return RouteLearningJob(store, FakeClock(NOW), limit=limit, budget=budget)


def tenants(n: int) -> list[UUID]:
    return sorted(uuid4() for _ in range(n))


async def test_a_tenant_learns_over_the_window_from_the_engines_zones_and_a_second_pass_publishes_nothing(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    [tenant] = tenants(1)
    store = Store([tenant])
    learning = job(store)

    first = await learning.run_once(asyncio.Event())
    second = await learning.run_once(asyncio.Event())

    assert first == LearningRun(1, published=1, requeued=4)
    assert second == LearningRun(1, unchanged=1)
    assert store.published == [(tenant, 3, [(A, B)])]
    assert store.reads == [(tenant, NOW - WINDOW, NOW)] * 2
    logged = [r for r in caplog.records if r.name == LOGGER]
    routes = [(r.levelname, r.event, r.version, r.routes) for r in logged if r.event.startswith("trips.routes_")]
    assert routes == [("INFO", "trips.routes_published", 3, 1), ("INFO", "trips.routes_unchanged", 4, 1)]
    assert [r.event for r in logged] == [
        "trips.routes_published",
        "trips.norms_published",
        "trips.routes_unchanged",
        "trips.norms_published",
    ]


async def test_the_thresholds_in_force_decide_which_fixes_shape_a_track():
    [tenant] = tenants(1)
    store = Store([tenant], MachineConfig(min_sats=10))

    got = await job(store).run_once(asyncio.Event())

    assert got == LearningRun(1, unchanged=1)
    assert store.published == []


async def test_a_pass_takes_a_page_of_tenants_at_a_time_by_id_and_starts_over_after_a_short_page():
    ids = tenants(3)
    store = Store(ids)
    learning = job(store, limit=2)

    runs = [await learning.run_once(asyncio.Event()) for _ in range(3)]

    assert [(r.listed, r.published, r.unchanged, r.more) for r in runs] == [
        (2, 2, 0, True),
        (1, 1, 0, False),
        (2, 0, 2, True),
    ]
    assert store.listings == [None, ids[1], None]
    assert store.thresholds_read == 3


async def test_an_empty_page_ends_a_pass_that_ended_on_a_full_one_without_reading_the_thresholds():
    ids = tenants(2)
    store = Store(ids)
    learning = job(store, limit=2)

    runs = [await learning.run_once(asyncio.Event()) for _ in range(3)]

    assert [(r.listed, r.more) for r in runs] == [(2, True), (0, False), (2, True)]
    assert store.listings == [None, ids[1], None]
    assert store.thresholds_read == 2


async def test_a_race_is_stale_a_refused_plan_is_an_error_and_any_other_failure_a_warning(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    ok, raced, gone, refused, broken = ids = tenants(5)
    store = Store(ids)
    store.gone = {gone}
    store.fail = {
        raced: Conflict(code="routes_stale"),
        refused: Conflict(code="zone_routes_invalid"),
        broken: RuntimeError("boom"),
    }

    got = await job(store).run_once(asyncio.Event())

    assert got == LearningRun(5, published=1, stale=2, failed=2, requeued=4)
    logged = [
        (r.levelname, r.event, r.tenant_id, getattr(r, "error", None), bool(r.exc_info))
        for r in caplog.records
        if r.name == LOGGER
    ]
    assert logged == [
        ("INFO", "trips.routes_published", str(ok), None, False),
        ("INFO", "trips.norms_published", str(ok), None, False),
        ("INFO", "trips.routes_stale", str(raced), "routes_stale", False),
        ("INFO", "trips.routes_stale", str(gone), "zones_unpublished", False),
        ("ERROR", "trips.routes_invalid", str(refused), "zone_routes_invalid", False),
        ("WARNING", "trips.routes_failed", str(broken), "runtime_error", True),
    ]


async def test_a_tenant_over_its_budget_times_out_not_fails_and_the_next_is_learned_in_the_same_call(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    slow, timed, ok = ids = tenants(3)
    store = Store(ids)
    store.hang = {slow}
    store.fail = {timed: TimeoutError()}

    async with asyncio.timeout(10):
        got = await job(store, budget=timedelta(seconds=0.5)).run_once(asyncio.Event())

    assert got == LearningRun(3, published=1, failed=1, timed_out=1, requeued=4)
    assert [p[0] for p in store.published] == [ok]
    logged = [
        (r.levelname, r.event, r.tenant_id, r.error, getattr(r, "budget_s", None), bool(r.exc_info))
        for r in caplog.records
        if r.name == LOGGER and r.levelno >= logging.WARNING
    ]
    assert logged == [
        ("WARNING", "trips.routes_failed", str(slow), "learning_timeout", 0.5, False),
        ("WARNING", "trips.routes_failed", str(timed), "timeout_error", None, True),
    ]


def test_a_runs_outcomes_are_keyed_by_the_names_the_worker_counts_them_under():
    run = LearningRun(15, published=1, unchanged=2, stale=3, failed=4, timed_out=5, requeued=6, more=True)

    assert run.outcomes == {"published": 1, "unchanged": 2, "stale": 3, "failed": 4, "timeout": 5}
    assert tuple(run.outcomes) == learning_job.OUTCOMES


async def test_the_callers_cancel_is_not_taken_for_a_tenant_over_its_budget(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    [slow] = tenants(1)
    store = Store([slow])
    store.hang = {slow}

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.5):
            await job(store).run_once(asyncio.Event())

    assert [r.event for r in caplog.records if r.name == LOGGER] == []


async def test_plans_run_one_at_a_time_on_the_jobs_thread_and_one_that_waits_out_its_budget_never_starts(monkeypatch):
    release, started = threading.Event(), []

    def held(*args):
        started.append(threading.current_thread().name)
        release.wait(10)
        return plan(*args)

    monkeypatch.setattr(learning_job, "plan", held)
    first, second = ids = tenants(2)
    store = Store(ids)
    learning = job(store, budget=timedelta(seconds=0.5))

    async with asyncio.timeout(10):
        held_back = await learning.run_once(asyncio.Event())
        release.set()
        again = await learning.run_once(asyncio.Event())

    assert (held_back, again) == (LearningRun(2, timed_out=2), LearningRun(2, published=2, requeued=8))
    assert [p[0] for p in store.published] == [first, second]
    assert len(started) == 3
    assert all(name.startswith("route-learning") for name in started)


async def test_an_outage_is_raised_and_the_next_call_carries_on_from_the_last_tenant_done():
    first, second = ids = tenants(2)
    store = Store(ids)
    store.fail = {second: DbUnavailable()}
    learning = job(store)

    with pytest.raises(DbUnavailable):
        await learning.run_once(asyncio.Event())
    store.fail = {}
    got = await learning.run_once(asyncio.Event())

    assert got == LearningRun(1, published=1, requeued=4)
    assert store.listings == [None, first]
    assert [p[0] for p in store.published] == [first, second]


async def test_the_job_stops_between_tenants_and_the_next_call_carries_on_from_there():
    stop = asyncio.Event()
    first, second = ids = tenants(2)
    store = Store(ids)
    publish = store.publish

    async def publish_then_stop(*args):
        stop.set()
        return await publish(*args)

    store.publish = publish_then_stop
    learning = job(store)

    got = await learning.run_once(stop)
    stop.clear()
    rest = await learning.run_once(stop)

    assert (got, rest) == (LearningRun(2, published=1, requeued=4), LearningRun(1, published=1, requeued=4))
    assert store.listings == [None, first]
    assert [p[0] for p in store.published] == [first, second]


async def test_a_version_3_tenant_learns_clear_of_its_loops_while_a_version_2_tenant_in_the_same_page_does_not():
    two, three = tenants(2)
    store = Store([two, three])
    store.engines[three] = 3

    run = await job(store).run_once(asyncio.Event())

    assert run.published == 2
    learned = {t: routes for t, _, routes in store.published}
    assert set(learned) == {two, three}
    near = {t: min(along(c) for c in store.routes[t][0]["checkpoints"]) for t in (two, three)}
    assert near[two] <= NoiseConfig().loop_max_m < near[three]


async def test_a_tenant_switched_to_version_3_relearns_the_routes_it_published_under_version_2():
    [tenant] = tenants(1)
    store = Store([tenant])

    await job(store).run_once(asyncio.Event())
    under_v2 = store.routes[tenant]
    store.engines[tenant] = 3
    await job(store).run_once(asyncio.Event())

    assert store.routes[tenant] != under_v2
    assert all(along(c) > NoiseConfig().loop_max_m for c in store.routes[tenant][0]["checkpoints"])


def norm_trips(n: int, *, hour: int = 7) -> list[NormTrip]:
    """`n` arrived trips on Alpha to Bravo, a minute apart from `hour` UTC four days before `NOW`, 30 minutes each."""
    start = (NOW - timedelta(days=4)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return [
        NormTrip(uuid4(), "alpha-bravo", at, at + timedelta(minutes=30), "done", "arrived", False, 12000, None, None)
        for at in (start + timedelta(minutes=m) for m in range(n))
    ]


async def test_a_tenants_norms_are_replaced_after_the_publish_and_after_an_unchanged_pass(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    [tenant] = tenants(1)
    store = Store([tenant])
    store.norm_rows[tenant] = norm_trips(3) + norm_trips(1, hour=14)
    learning = job(store)

    runs = [await learning.run_once(asyncio.Event()) for _ in range(2)]

    assert runs == [LearningRun(1, published=1, requeued=4), LearningRun(1, unchanged=1)]
    assert [(r["route_key"], r["band"], r["trips"]) for r in store.norms[tenant]] == [("alpha-bravo", 10, 3)]
    assert [
        (r.norms, r.trips, r.thin) for r in caplog.records if getattr(r, "event", None) == "trips.norms_published"
    ] == [(1, 4, 1)] * 2
    assert {(r[1], r[2]) for r in store.norm_reads} == {(NOW - WINDOW, NOW)}


async def test_a_tenant_whose_routes_are_not_learned_keeps_its_norms():
    ok, gone, raced = ids = tenants(3)
    store = Store(ids)
    store.gone = {gone}
    store.fail = {raced: Conflict(code="routes_stale")}
    for t in ids:
        store.norm_rows[t] = norm_trips(2)

    await job(store).run_once(asyncio.Event())

    assert set(store.norms) == {ok}
    assert {r[0] for r in store.norm_reads} == {ok}


async def test_a_norms_fault_is_a_warning_and_leaves_the_routes_outcome(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    broken, refused, ok = ids = tenants(3)
    store = Store(ids)
    store.norms_fail = {broken: RuntimeError("boom"), refused: Invalid(code="norms_invalid")}

    got = await job(store).run_once(asyncio.Event())

    assert got == LearningRun(3, published=3, requeued=12)
    logged = [
        (r.levelname, r.event, r.tenant_id, getattr(r, "error", None), bool(r.exc_info))
        for r in caplog.records
        if r.name == LOGGER and r.event.startswith("trips.norms_")
    ]
    assert logged == [
        ("WARNING", "trips.norms_failed", str(broken), "runtime_error", True),
        ("WARNING", "trips.norms_failed", str(refused), "norms_invalid", False),
        ("INFO", "trips.norms_published", str(ok), None, False),
    ]


async def test_settings_that_cannot_be_read_skip_the_norms_once_per_page_and_the_routes_are_still_learned(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    ids = tenants(2)
    store = Store(ids)
    store.norm_settings = KeyError("norm_band_hours")

    got = await job(store).run_once(asyncio.Event())

    assert got == LearningRun(2, published=2, requeued=8)
    assert (store.norm_settings_read, store.norm_reads, store.norms) == (1, [], {})
    failed = [(r.levelname, r.error) for r in caplog.records if r.name == LOGGER and r.event == "trips.norms_failed"]
    assert failed == [("WARNING", "key_error")]


async def test_the_norm_settings_are_read_once_per_page():
    store = Store(tenants(3))

    await job(store).run_once(asyncio.Event())

    assert (store.thresholds_read, store.norm_settings_read, len(store.norms)) == (1, 1, 3)


@pytest.mark.parametrize("where", ["settings", "apply"])
async def test_an_outage_in_the_norms_is_raised(where):
    [tenant] = tenants(1)
    store = Store([tenant])
    if where == "settings":
        store.norm_settings = DbUnavailable()
    else:
        store.norms_fail = {tenant: DbUnavailable()}

    with pytest.raises(DbUnavailable):
        await job(store).run_once(asyncio.Event())


async def test_the_windows_trips_are_read_a_page_at_a_time_by_start_and_id(monkeypatch):
    monkeypatch.setattr(learning_job, "NORM_PAGE", 2)
    [tenant] = tenants(1)
    store = Store([tenant])
    rows = norm_trips(5)
    store.norm_rows[tenant] = rows

    await job(store).run_once(asyncio.Event())

    assert [(r[3], r[4]) for r in store.norm_reads] == [(None, 2), (rows[1].started_at, 2), (rows[3].started_at, 2)]
    assert store.norms[tenant][0]["trips"] == 5
