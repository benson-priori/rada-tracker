"""The PlaceStore contract against the real `fleet.place_cache_*` procedures, as `rada_api` and `rada_worker`.

Each case starts from an empty cache. The superuser fixture empties `fleet.place_cache` (test set-up only; the
store itself reaches the database through procedures).
"""

from typing import Any
from uuid import UUID, uuid4

import pytest

from rada.adapters.geocoder.pg_store import PgPlaceStore
from rada.adapters.geocoder.port import Place, cell_for
from rada.core.db import Db
from rada.core.errors import Forbidden, Invalid
from tests.adapters.geocoder.store_contract import CELL, KENCOM, TTL, PlaceStoreContract

EMPTY = "delete from fleet.place_cache"
STAFF = UUID("00000000-0000-4000-8000-000000000001")
STAGE = Place("Kencom Stage", "stage", "nominatim")
BLOCKED = Place("", "unknown", "purge")


class PgHarness(PlaceStoreContract):
    db: Db
    admin: Any

    async def store(self) -> PgPlaceStore:
        await self.admin.execute(EMPTY)
        return PgPlaceStore(self.db)


class TestPgPlaceStoreAsApi(PgHarness):
    @pytest.fixture(autouse=True)
    async def _database(self, api_db, admin):
        self.db, self.admin = api_db, admin
        yield
        await admin.execute(EMPTY)

    async def test_a_block_on_a_cell_that_is_not_cached_holds_and_reads_as_no_name(self):
        s = await self.store()
        assert await s.purge_cell(STAFF, "nominatim", CELL, block_days=30) == 1
        assert await s.get("nominatim", CELL) is None
        assert await s.purge_cell(STAFF, "nominatim", CELL, block_days=30, apply=True) == 1
        assert await s.get("nominatim", CELL) == BLOCKED
        await s.put("nominatim", CELL, STAGE, TTL, lat=KENCOM[0], lon=KENCOM[1])
        assert await s.get("nominatim", CELL) == BLOCKED

    async def test_a_purge_by_name_counts_first_then_deletes_only_the_matches(self):
        s = await self.store()
        other = cell_for(-1.3, 36.8)
        await s.put("nominatim", CELL, STAGE, TTL, lat=KENCOM[0], lon=KENCOM[1])
        await s.put("nominatim", other, Place("Old Stage", "stage", "nominatim"), TTL, lat=-1.3, lon=36.8)
        assert await s.purge_name(STAFF, "nominatim", "KENCOM", block_days=0) == 1
        assert await s.get("nominatim", CELL) == STAGE
        assert await s.purge_name(STAFF, "nominatim", "KENCOM", block_days=0, apply=True) == 1
        assert await s.get("nominatim", CELL) is None
        assert await s.get("nominatim", other) == Place("Old Stage", "stage", "nominatim")

    async def test_only_staff_may_purge_and_the_databases_refusals_reach_the_caller(self):
        s = await self.store()
        with pytest.raises(Forbidden):
            await s.purge_cell(uuid4(), "nominatim", CELL, block_days=30, apply=True)
        with pytest.raises(Invalid) as e:
            await s.purge_name(STAFF, "nominatim", "ab", block_days=0, apply=True)
        assert e.value.code == "purge_invalid"


class TestPgPlaceStoreAsWorker(PgHarness):
    @pytest.fixture(autouse=True)
    async def _database(self, worker_db, admin):
        self.db, self.admin = worker_db, admin
        yield
        await admin.execute(EMPTY)

    async def test_prune_deletes_only_expired_cells_and_reports_the_count(self):
        s = await self.store()
        stale, fresh = cell_for(-1.3, 36.8), CELL
        await s.put("nominatim", stale, Place("Old Stage", "stage", "nominatim"), TTL, lat=-1.3, lon=36.8)
        await s.put("nominatim", fresh, STAGE, TTL, lat=KENCOM[0], lon=KENCOM[1])
        await self.admin.execute(
            "update fleet.place_cache set expires_at = now() - interval '1 second' where cell_lat = $1", stale.lat
        )
        assert await s.prune(limit=10) == 1
        assert await s.prune(limit=10) == 0
        assert await s.get("nominatim", fresh) == STAGE

    async def test_prune_is_bounded_by_its_limit(self):
        s = await self.store()
        for i in range(3):
            lat = -1.3 - i * 0.01
            await s.put(
                "nominatim", cell_for(lat, 36.8), Place(f"Stage {i}", "stage", "nominatim"), TTL, lat=lat, lon=36.8
            )
        await self.admin.execute("update fleet.place_cache set expires_at = now() - interval '1 second'")
        assert [await s.prune(limit=2) for _ in range(3)] == [2, 1, 0]
