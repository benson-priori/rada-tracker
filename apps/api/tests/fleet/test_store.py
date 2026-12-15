"""Fleet wrappers against the published SQL surface, offline: every call is checked by `tests.contract`."""

import json
import math
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from rada.adapters.geocoder.port import cell_for
from rada.fleet.jobs import FleetJobs
from rada.fleet.lookups import FleetLookups
from rada.fleet.models import (
    DeviceLink,
    EngineZones,
    LearnedPlace,
    LearnedPlaceFilter,
    LearningTenant,
    Observed,
    Paybill,
    PaymentTarget,
    RoutesPublished,
    StaffVehicleFilter,
    Till,
    Vehicle,
    VehicleFilter,
    VehiclePosition,
    VehicleRef,
    Zone,
    ZoneSet,
)
from rada.fleet.named_stages import (
    NamedStage,
    NamedStagesStore,
    StageCandidate,
    StageFilter,
    StageNameSettings,
    StageSuggestion,
    StageVersion,
    SuggestionFilter,
)
from rada.fleet.store import FleetStore
from rada.ops.legacy_pg import PgLegacy
from rada.trips.autozones import PgAutoZones, plan
from rada.trips.stages import Catalogue, PgCatalogues, StoredCatalogue
from tests.contract import RecordingDb, assert_matches_returns, assert_matches_type, grants
from tests.trips.test_autozones import NOW, day, evidence
from tests.trips.test_stages import doc

ACTOR, TENANT, VEHICLE, ZONE, PLACE, TRIP = uuid4(), uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
AT = datetime(2026, 10, 24, 6, tzinfo=UTC)
IMEI = "352093081452991"
ROUTE = {
    "origin": str(uuid4()),
    "destination": str(uuid4()),
    "confidence": 0.875,
    "trips_seen": 40,
    "days_seen": 6,
    "vehicles_seen": 2,
    "checkpoints": [{"lat": -1.25, "lon": 36.85}, {"lat": -1.22, "lon": 36.88}],
}


async def exercise_store(db: RecordingDb) -> None:
    s = FleetStore(db)
    await s.vehicle_create(ACTOR, TENANT, "KDA 001A", "Toyota Hiace")
    await s.vehicle_create(ACTOR, TENANT, "KDA 002A")
    await s.vehicle_get(ACTOR, TENANT, VEHICLE)
    await s.vehicles_list(ACTOR, TENANT)
    await s.vehicles_list(ACTOR, TENANT, VehicleFilter(q="kda", with_device=True, limit=25, offset=50))
    await s.vehicles_count(ACTOR, TENANT, VehicleFilter(q="kda", with_device=True))
    await s.vehicle_update(ACTOR, TENANT, VEHICLE, seats=14)
    await s.vehicle_set_status(ACTOR, TENANT, VEHICLE, "sold")
    await s.vehicle_set_payment_target(ACTOR, TENANT, VEHICLE, Till("5123456"))
    await s.vehicle_set_payment_target(ACTOR, TENANT, VEHICLE, Paybill("400200", "KDA 001A"), AT)
    await s.payment_target_current(ACTOR, TENANT, VEHICLE)
    await s.payment_targets_list(ACTOR, TENANT, VEHICLE)
    await s.vehicle_link_device(ACTOR, TENANT, VEHICLE, IMEI)
    await s.vehicle_link_device(ACTOR, TENANT, VEHICLE, IMEI, AT)
    await s.vehicle_unlink_device(ACTOR, TENANT, VEHICLE)
    await s.zone_set_create(ACTOR, TENANT)
    await s.zone_upsert(ACTOR, TENANT, None, "Kencom", -1.2864, 36.8251, 80, main=True)
    await s.zone_upsert(ACTOR, TENANT, ZONE, "Ngong", -1, 36, 120)
    await s.zone_delete(ACTOR, TENANT, ZONE)
    await s.zone_set_publish(ACTOR, TENANT)
    await s.zone_publish_one(ACTOR, TENANT, "Yard", -1, 36, 120, None)
    await s.zone_names_set(ACTOR, TENANT, ZONE, "Yard", ["Depot"])
    await s.zone_set_current(ACTOR, TENANT)
    await s.zone_set_current(ACTOR, TENANT, include_draft=True)
    await s.zones_list(ACTOR, TENANT)
    await s.zones_list(ACTOR, TENANT, uuid4())
    await s.latest_positions(ACTOR, TENANT)
    await s.vehicle_statuses(ACTOR, TENANT)
    await s.zone_routes_list(ACTOR, TENANT)
    await s.zone_routes_list(ACTOR, TENANT, uuid4())
    await s.learned_places_list(ACTOR, TENANT)
    await s.learned_places_list(ACTOR, TENANT, LearnedPlaceFilter(status="dismissed", kind="turn", min_visits=1))
    await s.learned_place_rename(ACTOR, TENANT, PLACE, "Githurai 45 stage")
    await s.learned_place_dismiss(ACTOR, TENANT, PLACE)
    await s.learned_place_promote(ACTOR, TENANT, PLACE)
    await s.learned_place_promote(ACTOR, TENANT, PLACE, 150)
    await s.staff_vehicles_list(ACTOR)
    await s.staff_vehicles_list(ACTOR, StaffVehicleFilter(status="active", q="kda", limit=50, offset=50))
    await s.staff_vehicles_count(ACTOR, StaffVehicleFilter(q="kda"))
    await s.vehicle_reassign(ACTOR, VEHICLE, TENANT, "enrolled under the wrong sacco")


async def exercise_named_stages(db: RecordingDb) -> None:
    n, stage, suggestion = NamedStagesStore(db), uuid4(), uuid4()
    await n.stage_candidates(ACTOR, TENANT, ZONE)
    await n.stage_suggest(ACTOR, TENANT, ZONE, "Koja", None)
    await n.stage_suggestion_withdraw(ACTOR, TENANT, suggestion)
    await n.stage_suggestions_list(ACTOR, TENANT, SuggestionFilter(status="open", limit=25, offset=25))
    await n.stage_suggestions_count(ACTOR, TENANT)
    await n.staff_stage_suggestions_list(ACTOR)
    await n.staff_stage_suggestions_count(ACTOR, SuggestionFilter(status="approved"))
    await n.stage_suggestion_approve(ACTOR, suggestion, None, None, "Koja", ["Konja"], None, "drivers agree")
    await n.stage_suggestion_approve(ACTOR, suggestion, stage, 3, "Kencom", ["Koja"], 90, None)
    await n.stage_suggestion_reject(ACTOR, suggestion, "a misspelling")
    await n.named_stage_create(ACTOR, "Archives", [], -1.2849, 36.8259, None, "customer", None, None, "conductors")
    await n.named_stage_create(ACTOR, "Kencom", [], -1.2858, 36.8253, 80, "catalogue", "nairobi", "0001KNC", "seen")
    await n.named_stage_update(ACTOR, stage, 1, "Archives", ["Archives Stage"], -1.2849, 36.8259, 120, "wider")
    await n.named_stage_set_status(ACTOR, stage, 2, "retired", "moved")
    await n.named_stages_list(ACTOR, StageFilter(status="active", q="arch", near=(-1.28, 36.82), within_m=300))
    await n.named_stages_count(ACTOR)
    await n.named_stage_get(ACTOR, stage)
    await n.named_stage_history(ACTOR, stage, 20)
    await n.staff_stage_candidates(ACTOR, -1.28, 36.82)
    await n.stage_name_settings_get(ACTOR)
    await n.stage_name_settings_set(ACTOR, 400, 100)


async def exercise_lookups(db: RecordingDb) -> None:
    w = FleetLookups(db)
    await w.vehicle_for_imei(IMEI)
    await w.vehicle_for_imei(IMEI, AT)
    await w.vehicle_by_payment_target("5123456")
    await w.vehicle_by_payment_target("400200", "KDA 001A", AT)
    await w.zone_set_for_engine(TENANT)
    j = FleetJobs(db)
    await j.observe_place(
        tenant=TENANT, vehicle=VEHICLE, trip=TRIP, kind="turn", cell=cell_for(-1.2, 36.9), lat=-1.2, lon=36.9, at=AT
    )
    await j.observe_place(
        tenant=TENANT,
        vehicle=VEHICLE,
        trip=TRIP,
        kind="stop",
        cell=cell_for(-1, 37),
        lat=-1,
        lon=37,
        at=AT,
        name="Ruiru",
    )
    await j.prune_learned_visits(keep=timedelta(days=180))
    await j.prune_learned_visits(keep=timedelta(days=30), limit=500)
    await j.route_learning_tenants()
    await j.route_learning_tenants(TENANT, 50)
    await j.zone_routes_auto_publish(TENANT, 3, [ROUTE])
    await j.zone_routes_auto_publish(TENANT, 3, [])


PLACE_CACHE = {
    "fleet.place_cache_get",
    "fleet.place_cache_put",
    "fleet.place_cache_purge",
    "fleet.job_prune_place_cache",
}


def granted(role: str, schema: str) -> set[str]:
    """The schema's procedures for the role, less the place cache, which adapters' `PgPlaceStore` wraps."""
    fns = {fn for (fn, _), roles in grants().items() if fn.startswith(f"{schema}.") and role in roles}
    return fns - PLACE_CACHE


async def test_every_api_call_is_on_the_contract_and_every_api_procedure_is_wrapped():
    db = RecordingDb("rada_api")
    await exercise_store(db)
    await exercise_named_stages(db)
    await PgLegacy(db, ACTOR).backdate_link(VEHICLE, IMEI, AT, AT + timedelta(days=4), None)
    await PgCatalogues(db, ACTOR).load(Catalogue.parse(doc(), "test"))
    await PgCatalogues(db, ACTOR).catalogues()
    assert {fn for fn, _ in db.calls} == granted("rada_api", "fleet")


async def test_every_worker_call_is_on_the_contract_and_every_worker_procedure_is_wrapped():
    preview = {"version": 9, "zones": [], "routes": [], "changed": True, "demoted": 0}
    db = RecordingDb(
        "rada_worker",
        {"fleet.stage_catalogues_list": [{"key": "test", "active": True}], "fleet.zone_set_auto_preview": [preview]},
    )
    await exercise_lookups(db)
    side = PgAutoZones(db)
    await side.sources(TENANT)
    await side.catalogue()
    await side.known(TENANT)
    await side.passenger_names()
    await side.publish(TENANT, plan([evidence(day(0))], None, [], NOW))
    assert (await side.preview(TENANT, plan([evidence(day(0))], None, [], NOW))).changed is True
    assert {fn for fn, _ in db.calls} == granted("rada_worker", "fleet")


def test_models_match_the_composite_types():
    assert_matches_type(Vehicle, "fleet.vehicle_t")
    assert_matches_type(PaymentTarget, "fleet.payment_target_t")
    assert_matches_type(DeviceLink, "fleet.vehicle_device_t")
    assert_matches_type(ZoneSet, "fleet.zone_set_t")
    assert_matches_type(Zone, "fleet.zone_t")
    assert_matches_type(VehiclePosition, "fleet.vehicle_position_t")
    assert_matches_returns(VehicleRef, "fleet.vehicle_for_imei")
    assert_matches_returns(VehicleRef, "fleet.vehicle_by_payment_target")
    assert_matches_returns(EngineZones, "fleet.zone_set_for_engine")
    assert_matches_type(LearnedPlace, "fleet.learned_place_t")
    assert_matches_returns(Observed, "fleet.learned_place_observe")
    assert_matches_returns(StoredCatalogue, "fleet.stage_catalogues_list")
    assert_matches_returns(LearningTenant, "fleet.route_learning_tenants")
    assert_matches_returns(RoutesPublished, "fleet.zone_routes_auto_publish")
    assert_matches_type(NamedStage, "fleet.named_stage_t")
    assert_matches_type(StageSuggestion, "fleet.stage_suggestion_t")
    assert_matches_returns(StageVersion, "fleet.named_stage_history")
    assert_matches_returns(StageCandidate, "fleet.stage_candidates")
    assert_matches_returns(StageCandidate, "fleet.staff_stage_candidates")
    assert_matches_returns(StageNameSettings, "fleet.stage_name_settings_get")


async def test_learned_routes_are_sent_as_json_numbers_and_a_non_finite_one_never_leaves():
    db = RecordingDb("rada_worker")
    await FleetJobs(db).zone_routes_auto_publish(TENANT, 3, [ROUTE])
    assert db.args_of("fleet.zone_routes_auto_publish") == (TENANT, 3, json.dumps([ROUTE], separators=(",", ":")))
    with pytest.raises(ValueError, match="JSON"):
        await FleetJobs(db).zone_routes_auto_publish(TENANT, 3, [{**ROUTE, "confidence": math.nan}])


async def test_the_filter_sends_only_what_was_set():
    db = RecordingDb("rada_api")
    await FleetStore(db).vehicles_list(ACTOR, TENANT, VehicleFilter(q="kda", with_device=False))
    assert json.loads(db.args_of("fleet.vehicles_list")[2]) == {"q": "kda", "with_device": False}
    await FleetStore(db).vehicles_list(ACTOR, TENANT)
    assert db.args_of("fleet.vehicles_list")[2] == "{}"


async def test_an_update_names_the_fields_it_empties_and_sends_none_for_the_ones_it_keeps():
    db = RecordingDb("rada_api")
    await FleetStore(db).vehicle_update(ACTOR, TENANT, VEHICLE, seats=14, clear=("model",))
    assert db.args_of("fleet.vehicle_update")[3:] == (None, 14, ["model"])
    await FleetStore(db).vehicle_update(ACTOR, TENANT, VEHICLE, model="Hiace")
    assert db.args_of("fleet.vehicle_update")[3:] == ("Hiace", None, [])


async def test_a_till_and_a_paybill_fill_their_own_columns():
    db = RecordingDb("rada_api")
    s = FleetStore(db)
    await s.vehicle_set_payment_target(ACTOR, TENANT, VEHICLE, Till("5123456"))
    assert db.args_of("fleet.vehicle_set_payment_target")[3:] == ("till", "5123456", None, None, None)
    await s.vehicle_set_payment_target(ACTOR, TENANT, VEHICLE, Paybill("400200", "KDA 001A"), AT)
    assert db.args_of("fleet.vehicle_set_payment_target")[3:] == ("paybill", None, "400200", "KDA 001A", AT)


async def test_no_target_in_force_reads_as_none():
    empty = dict.fromkeys(PaymentTarget.__dataclass_fields__)
    db = RecordingDb("rada_api", {"fleet.payment_target_current": empty})
    assert await FleetStore(db).payment_target_current(ACTOR, TENANT, VEHICLE) is None


async def test_engine_zones_decode_and_absence():
    zones = [{"id": str(ZONE), "name": "Kencom", "lat": -1.28, "lon": 36.82, "radius_m": 80, "main": True}]
    row = {"zone_set_id": uuid4(), "version": 3, "zones": json.dumps(zones), "routes": "[]"}
    found = await FleetLookups(RecordingDb("rada_worker", {"fleet.zone_set_for_engine": [row]})).zone_set_for_engine(
        TENANT
    )
    assert found.version == 3 and found.zones == zones
    none = RecordingDb("rada_worker", {"fleet.zone_set_for_engine": [], "fleet.vehicle_for_imei": []})
    assert await FleetLookups(none).zone_set_for_engine(TENANT) is None
    assert await FleetLookups(none).vehicle_for_imei(IMEI) is None


async def test_the_learned_places_filter_sends_only_what_was_set():
    db = RecordingDb("rada_api")
    await FleetStore(db).learned_places_list(ACTOR, TENANT, LearnedPlaceFilter(kind="stop", min_visits=2))
    assert json.loads(db.args_of("fleet.learned_places_list")[2]) == {"kind": "stop", "min_visits": 2}
    await FleetStore(db).learned_places_list(ACTOR, TENANT)
    assert db.args_of("fleet.learned_places_list")[2] == "{}"


async def test_an_observation_sends_the_cell_it_was_given_and_its_point_as_double_precision():
    db = RecordingDb("rada_worker")
    cell = cell_for(-1, 37)
    await FleetJobs(db).observe_place(
        tenant=TENANT, vehicle=VEHICLE, trip=TRIP, kind="turn", cell=cell, lat=-1, lon=37, at=AT
    )
    args = db.args_of("fleet.learned_place_observe")
    assert args[4:7] == (cell.size, cell.lat, cell.lon)
    assert all(isinstance(v, float) for v in args[7:9]) and args[10] is None


async def test_zone_coordinates_bind_as_double_precision():
    db = RecordingDb("rada_api")
    await FleetStore(db).zone_upsert(ACTOR, TENANT, None, "Ngong", -1, 36, 120)
    lat, lon = db.args_of("fleet.zone_upsert")[4:6]
    assert isinstance(lat, float) and isinstance(lon, float)
