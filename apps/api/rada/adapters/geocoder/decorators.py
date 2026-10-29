import asyncio
import logging

from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock
from rada.adapters.errors import HealthResult
from rada.adapters.geocoder.port import (
    CELL_SIZE_UDEG,
    Cell,
    Geocoder,
    GeocoderTemporary,
    Place,
    cell_for,
    validate_coords,
)
from rada.adapters.geocoder.store import PlaceStore, PlaceStoreUnavailable
from rada.adapters.ratelimit import RateLimited, TokenBucket
from rada.adapters.retry import RetryPolicy, retrying

log = logging.getLogger("rada.adapters.geocoder")
EMPTY_ANSWER_TTL_SECONDS = 3600


class _Delegating:
    def __init__(self, inner: Geocoder):
        self.inner = inner
        self.name = inner.name

    async def healthcheck(self) -> HealthResult:
        return await self.inner.healthcheck()


class RetryingGeocoder(_Delegating):
    def __init__(self, inner: Geocoder, policy: RetryPolicy, clock: Clock):
        super().__init__(inner)
        self.policy = policy
        self.clock = clock

    async def reverse(self, lat: float, lon: float) -> Place:
        return await retrying(lambda: self.inner.reverse(lat, lon), self.policy, self.clock)


class RateLimitedGeocoder(_Delegating):
    def __init__(self, inner: Geocoder, bucket: TokenBucket):
        super().__init__(inner)
        self.bucket = bucket

    async def reverse(self, lat: float, lon: float) -> Place:
        try:
            await self.bucket.acquire()
        except RateLimited as e:
            raise GeocoderTemporary("rate_limited", str(e), retry_after=e.retry_after) from e
        return await self.inner.reverse(lat, lon)


class CachedGeocoder(_Delegating):
    """Answers from the place store by grid cell; a store outage falls through to the provider.

    Concurrent misses on one cell share one provider lookup, so a batch of trips ending at the same stage
    costs one request rather than one each (and one rate-limit token). An empty answer is kept for an hour
    only, so a misrouted provider or a gap in the map heals quickly.
    """

    def __init__(self, inner: Geocoder, store: PlaceStore, ttl_seconds: float, cell_size: int = CELL_SIZE_UDEG):
        super().__init__(inner)
        self.store = store
        self.ttl_seconds = ttl_seconds
        self.cell_size = cell_size
        self.hits = 0
        self.misses = 0
        self.merged = 0
        self.store_errors = 0
        self._inflight: dict[Cell, asyncio.Task[Place]] = {}

    async def reverse(self, lat: float, lon: float) -> Place:
        lat, lon = validate_coords(lat, lon)
        cell = cell_for(lat, lon, self.cell_size)
        cached = await self._get(cell)
        if cached is not None:
            self.hits += 1
            return cached
        self.misses += 1
        lookup = self._inflight.get(cell)
        if lookup is None:
            lookup = asyncio.ensure_future(self._lookup(cell, lat, lon))
            self._inflight[cell] = lookup
            lookup.add_done_callback(lambda done: self._finished(cell, done))
        else:
            self.merged += 1
        return await asyncio.shield(lookup)

    async def _lookup(self, cell: Cell, lat: float, lon: float) -> Place:
        place = await self.inner.reverse(lat, lon)
        await self._put(cell, place, lat, lon)
        return place

    def _finished(self, cell: Cell, done: "asyncio.Task[Place]") -> None:
        if self._inflight.get(cell) is done:
            del self._inflight[cell]
        if not done.cancelled():
            done.exception()

    async def healthcheck(self) -> HealthResult:
        provider, store = await self.inner.healthcheck(), await self.store.healthcheck()
        if store.ok:
            return provider
        note = f"cache {store.adapter}: {store.detail}, serving uncached"
        return HealthResult(
            provider.ok, provider.adapter, "; ".join(d for d in (provider.detail, note) if d), provider.latency_ms
        )

    async def _get(self, cell: Cell) -> Place | None:
        try:
            return await self.store.get(self.inner.name, cell)
        except PlaceStoreUnavailable as e:
            self._store_failed("get", e)
            return None

    async def _put(self, cell: Cell, place: Place, lat: float, lon: float) -> None:
        ttl = self.ttl_seconds if place.found else min(self.ttl_seconds, EMPTY_ANSWER_TTL_SECONDS)
        try:
            await self.store.put(self.inner.name, cell, place, ttl, lat=lat, lon=lon)
        except PlaceStoreUnavailable as e:
            self._store_failed("put", e)

    def _store_failed(self, op: str, e: PlaceStoreUnavailable) -> None:
        self.store_errors += 1
        log.warning(
            "place store unavailable; geocoding without the cache",
            extra={"event": "place_store_unavailable", "op": op, "code": e.detail.get("code", e.code)},
        )


def with_retry(geocoder: Geocoder, policy: RetryPolicy | None = None, clock: Clock | None = None) -> Geocoder:
    return RetryingGeocoder(geocoder, policy or RetryPolicy(), clock or SystemClock())


def with_rate_limit(
    geocoder: Geocoder, per_second: float, burst: int | None = None, clock: Clock | None = None, max_wait: float = 10.0
) -> Geocoder:
    bucket = TokenBucket(per_second, burst or max(1, int(per_second)), clock or SystemClock(), max_wait=max_wait)
    return RateLimitedGeocoder(geocoder, bucket)


def with_cache(geocoder: Geocoder, store: PlaceStore, ttl_seconds: float, cell_size: int = CELL_SIZE_UDEG) -> Geocoder:
    return CachedGeocoder(geocoder, store, ttl_seconds, cell_size)
