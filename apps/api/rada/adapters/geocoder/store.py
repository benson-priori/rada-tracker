from typing import Protocol

from rada.adapters.cache import MemoryCacheStore
from rada.adapters.clock.port import Clock
from rada.adapters.errors import HealthResult
from rada.adapters.geocoder.port import Cell, GeocoderTemporary, Place


class PlaceStoreUnavailable(GeocoderTemporary):
    code = "place_store_unavailable"


class PlaceStore(Protocol):
    """Provider answers per grid cell, shared by every tenant because a provider's name is the same for all.

    A store raises only `PlaceStoreUnavailable`; the cached geocoder then asks the provider instead,
    so a store outage costs rate-limit tokens, never a failed geocode.
    """

    name: str

    async def get(self, provider: str, cell: Cell) -> Place | None: ...

    async def put(
        self, provider: str, cell: Cell, place: Place, ttl_seconds: float, *, lat: float, lon: float
    ) -> None: ...

    async def healthcheck(self) -> HealthResult: ...


class MemoryPlaceStore:
    name = "memory_places"

    def __init__(self, clock: Clock, max_entries: int = 10_000):
        self.items = MemoryCacheStore(clock, max_entries)

    async def get(self, provider: str, cell: Cell) -> Place | None:
        value = await self.items.get((provider, cell))
        return value if isinstance(value, Place) else None

    async def put(self, provider: str, cell: Cell, place: Place, ttl_seconds: float, *, lat: float, lon: float) -> None:
        await self.items.set((provider, cell), place, ttl_seconds)

    async def healthcheck(self) -> HealthResult:
        return HealthResult(True, self.name, f"{len(self.items)} cells")
