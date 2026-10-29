import pytest

from rada.adapters.clock.fake import FakeClock
from rada.adapters.geocoder.pg_store import MAX_TTL_SECONDS, PgPlaceStore
from rada.adapters.geocoder.port import Cell, Place, cell_for
from rada.adapters.geocoder.store import MemoryPlaceStore, PlaceStore, PlaceStoreUnavailable
from rada.core.errors import DbUnavailable, Invalid
from tests.adapters.geocoder.store_contract import CELL, KENCOM, PlaceStoreContract
from tests.adapters.stub_db import StubDb


class TestMemoryPlaceStoreContract(PlaceStoreContract):
    async def store(self) -> PlaceStore:
        return MemoryPlaceStore(FakeClock())


async def test_memory_store_expires_by_the_clock():
    clock = FakeClock()
    s = MemoryPlaceStore(clock)
    await s.put("nominatim", CELL, Place("Kencom Stage", "stage", "nominatim"), 60, lat=KENCOM[0], lon=KENCOM[1])
    clock.advance(61)
    assert await s.get("nominatim", CELL) is None


@pytest.mark.parametrize(
    ("lat", "lon", "cell"),
    [
        (-1.286389, 36.817223, Cell(2000, -644, 18408)),
        (-1.287999, 36.817999, Cell(2000, -644, 18408)),
        (-1.288001, 36.817223, Cell(2000, -645, 18408)),
        (0.0, 0.0, Cell(2000, 0, 0)),
        (-0.0000001, -0.0000001, Cell(2000, 0, 0)),
        (-0.0000006, 0.0019994, Cell(2000, -1, 0)),
        (0.0, 0.0019999, Cell(2000, 0, 1)),
        (90.0, 180.0, Cell(2000, 45000, 90000)),
    ],
)
def test_cells_are_integer_floors_of_micro_degrees(lat, lon, cell):
    assert cell_for(lat, lon) == cell


def test_a_cell_is_about_two_hundred_metres_so_one_turn_back_place_is_one_cell():
    assert cell_for(-1.286389, 36.817223) == cell_for(-1.2875, 36.8165)
    assert cell_for(-1.286389, 36.817223) != cell_for(-1.2895, 36.817223)


def pg(db: StubDb) -> PgPlaceStore:
    return PgPlaceStore(db, clock=FakeClock())  # type: ignore[arg-type]


async def test_pg_store_calls_the_published_procedures_with_the_cell_integers():
    db = StubDb({"fleet.place_cache_get": {"name": "Kencom Stage", "kind": "stage", "source": "nominatim"}})
    s = pg(db)
    place = await s.get("nominatim", CELL)
    await s.put("nominatim", CELL, place, 30 * 86400.0, lat=KENCOM[0], lon=KENCOM[1])
    assert db.calls == [
        ("fleet.place_cache_get", ("nominatim", 2000, -644, 18408)),
        (
            "fleet.place_cache_put",
            ("nominatim", 2000, -644, 18408, KENCOM[0], KENCOM[1], "Kencom Stage", "stage", "nominatim", 2592000),
        ),
    ]


async def test_pg_store_cleans_what_it_reads_back():
    db = StubDb({"fleet.place_cache_get": {"name": "Road\u202eX\nY", "kind": "motorway", "source": "nominatim"}})
    place = await pg(db).get("nominatim", CELL)
    assert place == Place("RoadX Y", "unknown", "nominatim")


async def test_pg_store_clamps_the_ttl_and_skips_a_zero_one():
    db = StubDb()
    s = pg(db)
    await s.put("nominatim", CELL, Place("A", "road", "nominatim"), 10 * 365 * 86400.0, lat=0.0, lon=0.0)
    await s.put("nominatim", CELL, Place("A", "road", "nominatim"), 0.5, lat=0.0, lon=0.0)
    assert [c[1][-1] for c in db.calls] == [MAX_TTL_SECONDS]


async def test_a_non_finite_ttl_never_raises_after_the_provider_answered():
    db = StubDb()
    s = pg(db)
    for ttl in (float("inf"), float("nan"), float("-inf"), -1.0):
        await s.put("nominatim", CELL, Place("A", "road", "nominatim"), ttl, lat=0.0, lon=0.0)
    assert [c[1][-1] for c in db.calls] == [MAX_TTL_SECONDS], "inf is capped at a year; the rest are skipped"


@pytest.mark.parametrize("error", [DbUnavailable("OSError"), Invalid("text_invalid"), RuntimeError("protocol")])
async def test_pg_store_raises_only_store_unavailable(error):
    s = pg(StubDb(error=error))
    with pytest.raises(PlaceStoreUnavailable) as e:
        await s.get("nominatim", CELL)
    assert e.value.detail == {"code": getattr(error, "code", type(error).__name__)}
    with pytest.raises(PlaceStoreUnavailable):
        await s.put("nominatim", CELL, Place("A", "road", "nominatim"), 60, lat=0.0, lon=0.0)


async def test_pg_store_health_proves_the_database_and_the_grant():
    ok = await pg(StubDb()).healthcheck()
    assert ok.ok and ok.adapter == "pg_places"
    down = await pg(StubDb(error=DbUnavailable("OSError"))).healthcheck()
    assert not down.ok and down.detail == "db_unavailable"


async def test_a_database_that_hangs_is_cut_off_by_the_stores_own_deadline():
    slow = PgPlaceStore(StubDb(delay=1.0), timeout=0.05)  # type: ignore[arg-type]
    with pytest.raises(PlaceStoreUnavailable) as e:
        await slow.get("nominatim", CELL)
    assert e.value.detail == {"code": "timeout"}
    assert (await slow.healthcheck()).detail == "timeout"
