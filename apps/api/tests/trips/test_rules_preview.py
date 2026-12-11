"""The nightly rules preview: the window is the seven operating days before today's, the proposal is replayed for
real and saved with what was compared, a fleet that cannot be previewed is passed over until the next operating day,
and an outage stops the call."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from rada.adapters.clock.fake import FakeClock
from rada.core.errors import DbUnavailable, Invalid
from rada.trips.engines import V2, V3
from rada.trips.evaluation.rules import Proposal
from rada.trips.rules_preview import Preview, PreviewRun, RulesPreviewJob
from rada.trips.zones import Zone
from tests.trips.test_compare_configs import thresholds
from tests.trips.tracks import ALPHA, MID, T0, Track, zones

NOW = datetime(2026, 10, 23, 2, 10, tzinfo=UTC)
TODAY = datetime(2026, 10, 23, tzinfo=UTC)
PROPOSAL = Proposal(1, 3, {"arrive_min_stay_s": 60.0, "arrive_stay_m": 50.0, "park_radius_m": 4000.0, "edge_m": 150.0})


def there_and_back() -> list:
    track = Track(at=T0, here=ALPHA).dwell(600)
    track.drive(east_m=10000).dwell(300).drive(east_m=-10000).dwell(600)
    return track.positions


class Store:
    def __init__(self, *tenants: UUID, positions: list | None = None) -> None:
        self.order = list(tenants)
        self.fleet = {t: uuid4() for t in tenants}
        self.track = there_and_back() if positions is None else positions
        self.saved: dict[UUID, list[tuple[datetime, Preview]]] = {t: [] for t in tenants}
        self.clock: FakeClock | None = None
        self.listed: list[tuple[datetime, int]] = []
        self.no_zones: set[UUID] = set()
        self.fail: dict[UUID, Exception] = {}
        self.slow: set[UUID] = set()
        self.proposal_termini: dict[UUID, tuple[Zone, ...]] = {}

    async def tenants(self, since: datetime, limit: int) -> list[UUID]:
        self.listed.append((since, limit))
        return [t for t in self.order if not any(at >= since for at, _ in self.saved[t])][:limit]

    async def proposal(self) -> Proposal:
        return PROPOSAL

    async def termini(self, tenant: UUID, version: int) -> tuple[Zone, ...]:
        assert version == PROPOSAL.version
        return self.proposal_termini.get(tenant, ())

    async def thresholds(self) -> dict:
        return thresholds(version=1)

    async def engine_version(self, tenant: UUID) -> int:
        return 2

    async def zones(self, tenant: UUID):
        if tenant in self.no_zones:
            raise ValueError("zones_unpublished")
        return zones(version=18)

    async def vehicles(self, tenant: UUID) -> list[tuple[UUID, str, str]]:
        if tenant in self.fail:
            raise self.fail[tenant]
        if tenant in self.slow:
            await asyncio.sleep(5)
        return [(self.fleet[tenant], "KRP 001P", "354002396140017")]

    async def positions(self, vehicle: UUID, after: datetime, until: datetime, limit: int) -> list:
        return [p for p in self.track if after < p.time < until][:limit]

    async def save(self, tenant: UUID, preview: Preview) -> UUID:
        assert self.clock is not None
        self.saved[tenant].append((self.clock.now(), preview))
        return uuid4()


def job(store: Store, at: datetime = NOW, budget: timedelta = timedelta(minutes=1)) -> RulesPreviewJob:
    store.clock = FakeClock(at)
    return RulesPreviewJob(store, store.clock, limit=1, budget=budget)


async def test_a_fleet_is_previewed_over_the_seven_operating_days_before_todays_and_saved_with_what_was_compared():
    tenant = uuid4()
    store = Store(tenant)

    run = await job(store).run_once(asyncio.Event())

    assert run == PreviewRun(1, built=1)
    assert store.listed == [(TODAY, 2)]
    [(_, preview)] = store.saved[tenant]
    assert (preview.window.from_at, preview.window.until, preview.window.days) == (TODAY - timedelta(days=7), TODAY, 7)
    assert (preview.zone_set_version, preview.live_engine, preview.live_threshold_version) == (18, 2, 1)
    assert preview.proposal == PROPOSAL
    assert preview.vehicles == [store.fleet[tenant]]
    trips = json.loads(preview.payload())
    assert [(t["side"], t["start_zone"], t["end_zone"], t["status"], t["close_reason"]) for t in trips] == [
        ("current", "Alpha Stage", "Bravo Terminus", "done", "arrived"),
        ("current", "Bravo Terminus", "Alpha Stage", "done", "arrived"),
        ("proposed", "Alpha Stage", "Bravo Terminus", "done", "arrived"),
        ("proposed", "Bravo Terminus", "Alpha Stage", "done", "arrived"),
    ]
    assert {t["vehicle_id"] for t in trips} == {str(store.fleet[tenant])}
    assert set(trips[0]) == {
        "side",
        "vehicle_id",
        "started_at",
        "ended_at",
        "start_zone",
        "end_zone",
        "status",
        "close_reason",
        "distance_m",
    }
    assert 9500 <= trips[0]["distance_m"] <= 10500


async def test_the_proposals_own_termini_count_on_its_side_only_and_the_zones_in_force_stay_as_published():
    tenant = uuid4()
    track = Track(at=T0, here=ALPHA).dwell(600)
    track.drive(east_m=5000).dwell(360).drive(east_m=5000).dwell(600)
    store = Store(tenant, positions=track.positions)
    store.proposal_termini[tenant] = (Zone("Mid", MID[0], MID[1], 100, True, "stage"),)

    await job(store).run_once(asyncio.Event())

    [(_, preview)] = store.saved[tenant]
    assert preview.zone_set_version == 18
    assert [(t["side"], t["start_zone"], t["end_zone"]) for t in json.loads(preview.payload())] == [
        ("current", "Alpha Stage", "Bravo Terminus"),
        ("proposed", "Alpha Stage", "Mid"),
        ("proposed", "Mid", "Bravo Terminus"),
    ]


async def test_positions_outside_the_window_are_not_replayed():
    tenant = uuid4()
    store = Store(tenant)

    await job(store, NOW + timedelta(days=8)).run_once(asyncio.Event())

    [(_, preview)] = store.saved[tenant]
    assert json.loads(preview.payload()) == []


async def test_a_fleet_with_no_zone_set_is_passed_over_until_the_next_operating_day():
    bare, fitted = uuid4(), uuid4()
    store = Store(bare, fitted)
    store.no_zones.add(bare)
    preview = job(store)

    first = await preview.run_once(asyncio.Event())
    second = await preview.run_once(asyncio.Event())
    third = await preview.run_once(asyncio.Event())

    assert (first, second, third) == (PreviewRun(1, skipped=1, more=True), PreviewRun(1, built=1), PreviewRun(0))
    assert [len(store.saved[t]) for t in (bare, fitted)] == [0, 1]
    store.clock.advance(timedelta(days=1).total_seconds())
    assert await preview.run_once(asyncio.Event()) == PreviewRun(1, skipped=1, more=True)


async def test_a_failure_is_passed_over_and_the_next_fleet_is_built(caplog):
    broken, fine = uuid4(), uuid4()
    store = Store(broken, fine)
    store.fail[broken] = Invalid(code="preview_invalid")
    preview = job(store)

    assert await preview.run_once(asyncio.Event()) == PreviewRun(1, failed=1, more=True)
    assert await preview.run_once(asyncio.Event()) == PreviewRun(1, built=1)
    [failed] = [r for r in caplog.records if r.message == "trips.rules_preview_failed"]
    assert (failed.tenant_id, failed.error) == (str(broken), "preview_invalid")


async def test_a_fleet_over_its_budget_times_out_and_the_pass_moves_on():
    slow, fine = uuid4(), uuid4()
    store = Store(slow, fine)
    store.slow.add(slow)
    preview = job(store, budget=timedelta(milliseconds=20))

    assert await preview.run_once(asyncio.Event()) == PreviewRun(1, timed_out=1, more=True)
    assert await preview.run_once(asyncio.Event()) == PreviewRun(1, built=1)


async def test_an_outage_raises_so_the_loop_backs_off():
    tenant = uuid4()
    store = Store(tenant)
    store.fail[tenant] = DbUnavailable()

    with pytest.raises(DbUnavailable):
        await job(store).run_once(asyncio.Event())


async def test_a_stop_ends_the_call_before_the_next_fleet():
    tenant = uuid4()
    store = Store(tenant)
    stop = asyncio.Event()
    stop.set()

    assert await job(store).run_once(stop) == PreviewRun(1)
    assert store.saved[tenant] == []


def test_a_proposal_is_its_engine_on_the_thresholds_in_force_with_its_changes():
    row = {"version": 2, "engine_version": 3, "overrides": json.dumps({"edge_m": 150, "arrive_min_stay_s": 60})}
    proposal = Proposal.from_row(row)
    engine = proposal.engine(thresholds(jump_min_m=250.0))

    assert isinstance(engine, V3)
    assert (engine.config.edge_m, engine.config.arrive_min_stay_s, engine.config.jump_min_m) == (150.0, 60.0, 250.0)
    assert isinstance(Proposal(3, 2, {"arrive_min_stay_s": 45.0}).engine(thresholds()), V2)


def test_a_proposal_may_ask_its_own_stay_at_stages_and_merge_stage_hops():
    overrides = {"arrive_min_stay_s": 60, "stage_min_stay_s": 300, "stage_hop_m": 3000}
    engine = Proposal.from_row({"version": 3, "engine_version": 3, "overrides": overrides}).engine(thresholds())

    assert isinstance(engine, V3)
    c = engine.config
    assert (c.arrive_min_stay_s, c.stage_min_stay_s, c.stage_hop_m) == (60.0, 300.0, 3000.0)


def test_a_proposal_may_pass_checkpoints_on_the_line_between_fixes_and_on_arrival():
    overrides = {"checkpoint_line_s": 30, "last_checkpoint_on_arrival": 1}
    engine = Proposal.from_row({"version": 3, "engine_version": 3, "overrides": overrides}).engine(thresholds())

    assert isinstance(engine, V3)
    assert (engine.config.checkpoint_line_s, engine.config.last_checkpoint_on_arrival) == (30.0, True)
    live = Proposal(3, 3, {}).engine(thresholds()).config
    assert (live.checkpoint_line_s, live.last_checkpoint_on_arrival) == (0.0, False)


def test_a_proposal_may_count_a_long_return_as_done():
    overrides = {"return_complete_m": 15000}
    engine = Proposal.from_row({"version": 3, "engine_version": 3, "overrides": overrides}).engine(thresholds())

    assert engine.config.return_complete_m == 15000.0
    assert Proposal(3, 3, {}).engine(thresholds()).config.return_complete_m == 0.0


def test_a_proposal_may_count_a_run_by_another_road_as_done():
    overrides = {"detour_ratio": 2.0}
    engine = Proposal.from_row({"version": 3, "engine_version": 3, "overrides": overrides}).engine(thresholds())

    assert engine.config.detour_ratio == 2.0
    assert Proposal(3, 3, {}).engine(thresholds()).config.detour_ratio == 0.0


def test_a_proposal_may_end_a_run_at_a_turn_near_a_terminus():
    overrides = {"turn_reach_m": 700.0}
    engine = Proposal.from_row({"version": 3, "engine_version": 3, "overrides": overrides}).engine(thresholds())

    assert engine.config.turn_reach_m == 700.0
    assert Proposal(3, 3, {}).engine(thresholds()).config.turn_reach_m == 0.0


def test_a_proposal_may_confirm_a_late_arrival_and_start_and_end_trips_at_the_overnight_park():
    overrides = {"late_arrival_m": 5000, "overnight_park_s": 14400, "overnight_start_m": 3000, "night_arrival": 1}
    tried = Proposal.from_row({"version": 3, "engine_version": 3, "overrides": overrides}).engine(thresholds()).config
    live = Proposal(3, 3, {}).engine(thresholds()).config

    def rules(c):
        return c.late_arrival_m, c.overnight_park_s, c.overnight_start_m, c.night_arrival

    assert rules(tried) == (5000.0, 14400.0, 3000.0, True)
    assert rules(live) == (0, 0, 0, False)


def test_a_proposal_may_stop_a_route_that_winds_from_judging():
    overrides = {"route_span_ratio": 3}
    tried = Proposal.from_row({"version": 3, "engine_version": 3, "overrides": overrides}).engine(thresholds()).config
    assert tried.route_span_ratio == 3.0
    assert Proposal(3, 3, {}).engine(thresholds()).config.route_span_ratio == 0.0


def test_a_proposal_naming_a_threshold_the_replay_does_not_know_is_refused():
    with pytest.raises(ValueError, match="proposal_invalid"):
        Proposal.from_row({"version": 2, "engine_version": 3, "overrides": {"min_sats": 5}})
