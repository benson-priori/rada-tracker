"""Rules a fleet adopted: the worker builds them exactly as the nightly preview did, sees their termini beside the
published zones, and reads them with their termini from the database."""

import json
from datetime import UTC, datetime
from uuid import uuid4

from rada.trips.engine_store import EngineStore
from rada.trips.engines import V3, WithTermini
from rada.trips.evaluation.rules import Adoption, Proposal, configs
from rada.trips.outings import NoiseConfig
from rada.trips.zones import Zone
from tests.contract import RecordingDb
from tests.trips.test_compare_configs import thresholds
from tests.trips.tracks import Track, zones

TENANT = uuid4()
AT = datetime(2026, 12, 14, tzinfo=UTC)
P3 = {
    "arrive_min_stay_s": 60.0,
    "arrive_stay_m": 50.0,
    "checkpoint_line_s": 30.0,
    "detour_ratio": 2.0,
    "edge_m": 150.0,
    "last_checkpoint_on_arrival": 1.0,
    "late_arrival_m": 5000.0,
    "night_arrival": 1.0,
    "overnight_park_s": 14400.0,
    "overnight_start_m": 3000.0,
    "park_radius_m": 4000.0,
    "return_complete_m": 15000.0,
    "route_span_ratio": 3.0,
    "stage_hop_m": 3000.0,
    "stage_min_stay_s": 300.0,
    "stage_queue_ratio": 1.5,
    "stage_turn_m": 1500.0,
    "turn_reach_m": 700.0,
}


def a_run():
    return Track().dwell(300).drive(east_m=10000).dwell(300).positions


def ends(batch):
    return [(t["start_zone"], t["end_zone"]) for t in batch.trips if t["status"] == "done"]


def test_the_worker_runs_an_adopted_proposal_as_the_preview_built_it():
    row = thresholds(jump_min_m=250.0, loop_max_m=700.0, loop_merge_s=600, park_radius_m=0.0, edge_m=0.0)
    previewed = Proposal(3, 3, P3).engine(row)
    live = Adoption(Proposal(3, 3, P3), ()).engine(NoiseConfig.from_thresholds(row))
    assert live == previewed
    assert previewed.config == configs(row, **P3)[1]


def test_adopted_termini_count_beside_the_zones_in_force_and_nothing_is_wrapped_without_them():
    termini = tuple(z for z in zones().zones if z.main)
    bare = Adoption(Proposal(4, 3, {}), ()).engine(NoiseConfig())
    wrapped = Adoption(Proposal(4, 3, {}), termini).engine(NoiseConfig())
    assert isinstance(bare, V3)
    assert isinstance(wrapped, WithTermini) and wrapped.version == 3
    published = zones(main=False)
    assert ends(bare.run(None, a_run(), published)) == [("Alpha Stage", "Mid"), ("Mid", "Bravo Terminus")]
    assert ends(wrapped.run(None, a_run(), published)) == [("Alpha Stage", "Bravo Terminus")]
    assert wrapped.cut(None) == bare.cut(None)


async def test_the_worker_reads_no_rules_for_a_fleet_that_adopted_none():
    db = RecordingDb("rada_worker", {"trips.rules_in_force_for": []})
    assert await EngineStore(db).rules_in_force(TENANT, AT) is None
    assert [fn for fn, _ in db.calls] == ["trips.rules_in_force_for"]


async def test_the_worker_reads_the_adopted_proposal_with_the_termini_it_adds():
    row = {
        "proposal_version": 3,
        "engine_version": 3,
        "overrides": json.dumps({"park_radius_m": 4000}),
        "live_from": AT,
        "termini": json.dumps(
            [{"name": "Far Terminus", "lat": -1.4, "lon": 36.7, "radius_m": 150, "kind": "terminus"}]
        ),
    }
    db = RecordingDb("rada_worker", {"trips.rules_in_force_for": [row]})
    adopted = await EngineStore(db).rules_in_force(TENANT, AT)
    assert adopted == Adoption(
        Proposal(3, 3, {"park_radius_m": 4000.0}), (Zone("Far Terminus", -1.4, 36.7, 150, True, "terminus"),)
    )
    assert [fn for fn, _ in db.calls] == ["trips.rules_in_force_for"]
    assert db.args_of("trips.rules_in_force_for") == (TENANT, AT)
