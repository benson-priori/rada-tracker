import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock
from rada.adapters.errors import HealthResult
from rada.adapters.geocoder.port import Cell, Place, cell_for
from rada.adapters.geocoder.store import PlaceStoreUnavailable
from rada.core.db import Db
from rada.core.errors import RadaError

MAX_TTL_SECONDS = 365 * 86400


class PgPlaceStore:
    """The durable place cache over `fleet.place_cache_*`; survives restarts and is shared by every process."""

    name = "pg_places"

    def __init__(self, db: Db, clock: Clock | None = None, timeout: float = 2.0):
        self.db = db
        self.clock = clock or SystemClock()
        self.timeout = timeout

    async def get(self, provider: str, cell: Cell) -> Place | None:
        row = await self._call(self.db.call_one, "fleet.place_cache_get", provider, cell.size, cell.lat, cell.lon)
        return None if row is None else Place(row["name"], row["kind"], row["source"])

    async def put(self, provider: str, cell: Cell, place: Place, ttl_seconds: float, *, lat: float, lon: float) -> None:
        if not ttl_seconds >= 1:
            return
        ttl = int(min(ttl_seconds, MAX_TTL_SECONDS))
        await self._call(
            self.db.call_value,
            "fleet.place_cache_put",
            provider,
            cell.size,
            cell.lat,
            cell.lon,
            lat,
            lon,
            place.name,
            place.kind,
            place.source,
            ttl,
        )

    async def prune(self, limit: int = 10_000) -> int:
        """Delete up to `limit` expired cells, oldest first; the worker repeats while a call returns `limit`."""
        return int(await self.db.call_value("fleet.job_prune_place_cache", limit))

    async def purge_cell(self, actor: UUID, provider: str, cell: Cell, *, block_days: int, apply: bool = False) -> int:
        """Staff take one cell's name out of every tenant's messages; `block_days` 1..365 holds it off even when
        the cell is not cached, 0 deletes so the next miss asks the provider again. Without `apply` it only counts.
        """
        return await self._purge(actor, provider, cell.size, cell.lat, cell.lon, None, block_days, apply)

    async def purge_name(
        self, actor: UUID, provider: str, name_contains: str, *, block_days: int, apply: bool = False
    ) -> int:
        """As `purge_cell`, for every cached name containing 3..80 characters of plain text (never a pattern)."""
        return await self._purge(actor, provider, None, None, None, name_contains, block_days, apply)

    async def _purge(self, *args: Any) -> int:
        return int(await self.db.call_value("fleet.place_cache_purge", *args))

    async def healthcheck(self) -> HealthResult:
        started = self.clock.monotonic()
        try:
            await self.get("healthcheck", cell_for(0.0, 0.0))
        except PlaceStoreUnavailable as e:
            return HealthResult(False, self.name, str(e.detail.get("code", e.code)), self._ms(started))
        return HealthResult(True, self.name, "", self._ms(started))

    async def _call(self, call: Callable[..., Awaitable[Any]], fn: str, *args: Any) -> Any:
        try:
            async with asyncio.timeout(self.timeout):
                return await call(fn, *args)
        except RadaError as e:
            raise PlaceStoreUnavailable(message="the place cache could not be reached", detail={"code": e.code}) from e
        except TimeoutError as e:
            raise PlaceStoreUnavailable(
                message="the place cache did not answer in time", detail={"code": "timeout"}
            ) from e
        except Exception as e:
            raise PlaceStoreUnavailable(
                message="the place cache failed unexpectedly", detail={"code": type(e).__name__}
            ) from e

    def _ms(self, started: float) -> int:
        return int((self.clock.monotonic() - started) * 1000)
