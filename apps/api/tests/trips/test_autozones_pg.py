"""The automatic zones' adapters against the real procedures on the throwaway test database: the catalogue a staff
load stores is the one the worker reads back, a vehicle's history becomes a published set, and refusals map. The rules
themselves are pgTAP's (`db/tests/fleet/auto_zones.sql`). Every tenant shares the catalogue tables, so each test loads
its own key and the worker reads the newest."""

import random
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from rada.adapters.geocoder.port import cell_for
from rada.core.errors import Conflict, Forbidden, Invalid, NotFound
from rada.devices.admin import DeviceAdmin
from rada.fleet.store import FleetStore
from rada.ops.legacy_pg import PgLegacy
from rada.trips import autozones as az
from rada.trips.evaluation import PgCompare
from rada.trips.stages import BUNDLED, BUNDLED_KEY, Catalogue, Loaded, PgCatalogues, Route
from tests.core.test_db_errors import luhn_imei
from tests.fleet.test_fleet_pg import BOOTSTRAP, digits, owner_and_tenant
from tests.ops.test_legacy_pg import imported, out_and_back
from tests.trips.test_stages import doc, stage
from tests.trips.tracks import ALPHA


def key() -> str:
    return f"test-{digits(8)}"


def catalogue(k: str, without_bravo: bool = False) -> Catalogue:
    stages = [stage("A", 0, name="Alpha Stage"), stage("M", 5000, name="Midway"), stage("B", 10000, name="Bravo End")]
    routes = [
        {"id": "r1", "name": "Alpha to Bravo", "stages": ["A", "M", "B"]},
        {"id": "r2", "name": "Alpha to Midway", "stages": ["A", "M"]},
    ]
    if without_bravo:
        stages, routes = stages[:2], routes[1:]
    return Catalogue.parse(doc(stages=stages, routes=routes), k)


async def newest(worker_db) -> Catalogue | None:
    return await az.PgAutoZones(worker_db).catalogue()


async def support_user(api_db) -> UUID:
    return await api_db.call_value(
        "identity.user_create", BOOTSTRAP, "staff", None, f"support-{digits(8)}@rada.invalid", "Support", "support"
    )


async def test_the_catalogue_a_staff_load_stores_is_the_one_the_worker_reads(api_db, worker_db):
    cat = catalogue(key())

    loaded = await PgCatalogues(api_db, BOOTSTRAP).load(cat)
    back = await newest(worker_db)

    assert loaded == Loaded(3, 2, 0)
    assert (back.key, back.stages, back.routes) == (cat.key, cat.stages, cat.routes)


async def test_the_bundled_catalogue_is_one_the_database_accepts_whole(api_db):
    bundled = Catalogue.read(BUNDLED, BUNDLED_KEY)

    loaded = await PgCatalogues(api_db, BOOTSTRAP).load(Catalogue(key(), bundled.stages, bundled.routes, bundled.meta))

    assert loaded == Loaded(len(bundled.stages), len(bundled.routes), 0)


async def test_a_loaded_catalogue_is_listed_first_with_its_licence(api_db):
    cat = catalogue(key())

    await PgCatalogues(api_db, BOOTSTRAP).load(cat)
    listed = await PgCatalogues(api_db, BOOTSTRAP).catalogues()

    first = listed[0]
    assert (first.key, first.title, first.licence, first.active) == (
        cat.key,
        cat.meta["title"],
        cat.meta["licence"],
        True,
    )


async def test_a_reload_retires_what_the_file_dropped_and_loading_it_again_restores_it(api_db, worker_db):
    full, side = catalogue(key()), PgCatalogues(api_db, BOOTSTRAP)
    await side.load(full)

    dropped = await side.load(catalogue(full.key, without_bravo=True))
    shrunk = await newest(worker_db)
    restored = await side.load(full)
    back = await newest(worker_db)

    assert (dropped, restored) == (Loaded(2, 1, 2), Loaded(3, 2, 0))
    assert (set(shrunk.stages), [r.id for r in shrunk.routes]) == ({"A", "M"}, ["r2"])
    assert (back.stages, back.routes) == (full.stages, full.routes)


@pytest.mark.parametrize(
    ("bad", "hint"),
    [
        (lambda c: Catalogue("Not A Key", c.stages, c.routes, c.meta), "catalogue_invalid"),
        (
            lambda c: Catalogue(c.key, c.stages | {"A": replace(c.stages["A"], radius_m=10)}, c.routes, c.meta),
            "stages_invalid",
        ),
        (
            lambda c: Catalogue(c.key, c.stages, (*c.routes, Route("r3", "To nowhere", ("A", "Z"))), c.meta),
            "routes_invalid",
        ),
    ],
    ids=["key", "radius", "unknown stage"],
)
async def test_a_catalogue_the_database_refuses_maps_to_its_hint_and_stores_nothing(api_db, worker_db, bad, hint):
    cat = bad(catalogue(key()))

    with pytest.raises(Invalid) as refused:
        await PgCatalogues(api_db, BOOTSTRAP).load(cat)

    assert refused.value.code == hint
    assert cat.key not in [r["key"] for r in await worker_db.call("fleet.stage_catalogues_list")]


@pytest.mark.parametrize("who", ["support", "owner"])
async def test_a_load_by_anyone_without_stage_catalogue_is_refused(api_db, who):
    owner, _ = await owner_and_tenant(api_db)
    actor = owner if who == "owner" else await support_user(api_db)

    with pytest.raises(Forbidden) as refused:
        await PgCatalogues(api_db, actor).load(catalogue(key()))

    assert refused.value.code == {"support": "permission_denied", "owner": "not_staff"}[who]


@dataclass(frozen=True)
class Linked:
    tenant: UUID
    vehicle: UUID
    positions: int


@pytest.fixture
async def linked(api_db) -> Linked:
    owner, tenant = await owner_and_tenant(api_db)
    imei = luhn_imei(f"35209308{random.randint(0, 999999):06d}")
    devices = DeviceAdmin(api_db, BOOTSTRAP)
    await devices.add_to_stock(imei, "FMB140")
    await devices.assign_to_fleet(imei, tenant)
    store = FleetStore(api_db)
    vehicle = (await store.vehicle_create(owner, tenant, f"KD{digits(8)}L")).id
    await store.vehicle_link_device(owner, tenant, vehicle, imei)
    legacy, lines = PgLegacy(api_db, BOOTSTRAP), out_and_back(imei)
    start = (await imported(legacy, lines)).seams[imei].first_legacy
    await legacy.backdate_link(vehicle, imei, start, None, start)
    return Linked(tenant, vehicle, len(lines))


async def test_a_vehicle_s_history_becomes_a_published_set_and_the_same_set_again_publishes_nothing(
    api_db, worker_db, linked
):
    await PgCatalogues(api_db, BOOTSTRAP).load(catalogue(key()))
    side, now = az.PgAutoZones(worker_db), datetime.now(UTC)
    cat = await side.catalogue()

    (seen,) = await az.gather(side, linked.tenant, cat, now)
    plan = az.plan([seen], cat, await side.known(linked.tenant), now)
    first = await side.publish(linked.tenant, plan)
    known = await side.known(linked.tenant)
    again = await side.publish(linked.tenant, az.plan([seen], cat, known, now))

    assert (seen.vehicle, seen.positions) == (linked.vehicle, linked.positions)
    assert [(z.name, z.main) for z in plan.zones] == [("Alpha Stage", True), ("Bravo End", True)]
    assert (first.published, first.version, first.zones, first.main, first.demoted) == (True, 1, 2, 2, 0)
    assert (again.published, again.version, again.zone_set_id) == (False, 1, first.zone_set_id)
    assert sorted((k.key, k.override, k.name) for k in known) == sorted((z.key, None, z.name) for z in plan.zones)


async def test_a_preview_is_the_set_the_publish_then_makes_and_it_keeps_nothing(api_db, worker_db, linked):
    await PgCatalogues(api_db, BOOTSTRAP).load(catalogue(key()))
    side, now = az.PgAutoZones(worker_db), datetime.now(UTC)
    cat = await side.catalogue()
    (seen,) = await az.gather(side, linked.tenant, cat, now)
    plan = az.plan([seen], cat, [], now)

    preview = await side.preview(linked.tenant, plan)
    kept = await side.known(linked.tenant)
    before = await worker_db.call("fleet.zone_set_for_engine", linked.tenant)
    await side.publish(linked.tenant, plan)
    published = await PgCompare(worker_db).zones(linked.tenant)

    assert kept == [] and before == []
    assert (preview.changed, preview.demoted, preview.zones.version) == (True, 0, 1)
    assert preview.zones.zones == published.zones


async def test_a_preview_of_a_set_the_publish_would_refuse_is_refused_the_same_way(api_db, worker_db):
    _, tenant = await owner_and_tenant(api_db)

    with pytest.raises(Conflict) as refused:
        await az.PgAutoZones(worker_db).preview(tenant, az.AutoPlan((), (), {}, 0))

    assert refused.value.code == "zone_set_empty"


def zone(main: bool = True, key: str | None = None, lat: float = ALPHA[0]) -> az.Candidate:
    c = cell_for(*ALPHA)
    kind = "terminus" if main else "stage"
    return az.Candidate(key or f"cell:{c.size}:{c.lat}:{c.lon}", "Alpha Stage", lat, ALPHA[1], kind, 3600, 1)


SPOT = (ALPHA[0], ALPHA[1])
PUBLISH_REFUSALS = {
    "unknown tenant": (lambda t, v: (uuid4(), (zone(),), {}), NotFound, "tenant_not_found"),
    "another tenant's vehicle": (lambda t, v: (t, (zone(),), {uuid4(): (SPOT,)}), NotFound, "vehicle_not_found"),
    "nothing": (lambda t, v: (t, (), {}), Conflict, "zone_set_empty"),
    "no terminus": (lambda t, v: (t, (zone(main=False),), {}), Conflict, "main_zone_required"),
    "stage of no catalogue": (lambda t, v: (t, (zone(key="stop:none-such:A"),), {}), Invalid, "zones_invalid"),
    "off the map": (lambda t, v: (t, (zone(lat=91),), {}), Invalid, "zones_invalid"),
    "six night spots": (lambda t, v: (t, (zone(),), {v: (SPOT,) * 6}), Invalid, "night_invalid"),
}


@pytest.mark.parametrize(("case", "error", "code"), PUBLISH_REFUSALS.values(), ids=PUBLISH_REFUSALS.keys())
async def test_a_publish_the_database_refuses_maps_to_its_error(api_db, worker_db, case, error, code):
    owner, tenant = await owner_and_tenant(api_db)
    vehicle = (await FleetStore(api_db).vehicle_create(owner, tenant, f"KD{digits(8)}L")).id
    target, zones, night = case(tenant, vehicle)

    with pytest.raises(error) as refused:
        await az.PgAutoZones(worker_db).publish(target, az.AutoPlan(zones, (), night, 0))

    assert refused.value.code == code
