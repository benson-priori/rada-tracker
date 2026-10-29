from rada.adapters.geocoder.port import MAX_NAME, Cell, Place, cell_for
from rada.adapters.geocoder.store import PlaceStore

KENCOM = (-1.286389, 36.817223)
CELL = cell_for(*KENCOM)
TTL = 3600.0


class PlaceStoreContract:
    """Every PlaceStore passes this unchanged. A subclass supplies `store()`, a fresh empty store."""

    async def store(self) -> PlaceStore:
        raise NotImplementedError

    async def test_a_miss_is_none(self):
        assert await (await self.store()).get("nominatim", CELL) is None

    async def test_a_place_round_trips_unchanged(self):
        s = await self.store()
        place = Place("Kencom Stage", "stage", "nominatim")
        await s.put("nominatim", CELL, place, TTL, lat=KENCOM[0], lon=KENCOM[1])
        assert await s.get("nominatim", CELL) == place

    async def test_an_empty_answer_is_cached_so_the_provider_is_not_asked_again(self):
        s = await self.store()
        await s.put("nominatim", CELL, Place("", "unknown", "nominatim"), TTL, lat=KENCOM[0], lon=KENCOM[1])
        cached = await s.get("nominatim", CELL)
        assert cached is not None and not cached.found

    async def test_the_key_is_provider_and_cell_including_its_size(self):
        s = await self.store()
        await s.put("fake", CELL, Place("Fake Stage", "stage", "fake"), TTL, lat=KENCOM[0], lon=KENCOM[1])
        assert await s.get("nominatim", CELL) is None, "a fake's names never reach a real provider's reads"
        assert await s.get("fake", Cell(CELL.size // 2, CELL.lat * 2, CELL.lon * 2)) is None
        assert await s.get("fake", Cell(CELL.size, CELL.lat + 1, CELL.lon)) is None

    async def test_the_last_write_wins(self):
        s = await self.store()
        await s.put("nominatim", CELL, Place("Old Name", "road", "nominatim"), TTL, lat=KENCOM[0], lon=KENCOM[1])
        await s.put("nominatim", CELL, Place("New Name", "road", "nominatim"), TTL, lat=KENCOM[0], lon=KENCOM[1])
        assert (await s.get("nominatim", CELL)) == Place("New Name", "road", "nominatim")

    async def test_a_ttl_below_one_second_stores_nothing(self):
        s = await self.store()
        await s.put("nominatim", CELL, Place("Kencom Stage", "stage", "nominatim"), 0, lat=KENCOM[0], lon=KENCOM[1])
        assert await s.get("nominatim", CELL) is None

    async def test_negative_cells_south_and_west_are_distinct(self):
        s = await self.store()
        north, south = cell_for(0.0005, 36.8), cell_for(-0.0005, 36.8)
        assert north != south
        await s.put("nominatim", north, Place("North", "area", "nominatim"), TTL, lat=0.0005, lon=36.8)
        assert await s.get("nominatim", south) is None

    async def test_a_hostile_name_is_stored_as_the_port_cleaned_it(self):
        s = await self.store()
        raw = "Ken" + chr(0x202E) + "com" + chr(0x2028) + "Stage" + chr(0x2065) + chr(0x061C) + chr(0xFEFF) + chr(0x9F)
        place = Place(raw, "stage", "nominatim")
        assert place.name == "Kencom Stage"
        await s.put("nominatim", CELL, place, TTL, lat=KENCOM[0], lon=KENCOM[1])
        assert await s.get("nominatim", CELL) == place

    async def test_a_long_name_is_stored_cut_to_the_port_limit(self):
        s = await self.store()
        place = Place("Stage " + "x" * 200, "stage", "nominatim")
        await s.put("nominatim", CELL, place, TTL, lat=KENCOM[0], lon=KENCOM[1])
        assert await s.get("nominatim", CELL) == place and len(place.name) == MAX_NAME

    async def test_healthcheck_is_truthful(self):
        health = await (await self.store()).healthcheck()
        assert health.ok and health.adapter
