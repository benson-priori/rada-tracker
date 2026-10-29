import asyncio

import pytest
from pydantic import ValidationError

from rada.adapters.clock.fake import FakeClock
from rada.adapters.errors import HealthResult
from rada.adapters.geocoder import select
from rada.adapters.geocoder.decorators import EMPTY_ANSWER_TTL_SECONDS, with_cache, with_rate_limit, with_retry
from rada.adapters.geocoder.fake import FakeGeocoder
from rada.adapters.geocoder.port import Cell, GeocoderPermanent, GeocoderTemporary, Place, cell_for
from rada.adapters.geocoder.store import MemoryPlaceStore, PlaceStoreUnavailable
from rada.adapters.retry import RetryPolicy
from rada.core.settings import Settings
from tests.adapters.geocoder.contract import KENCOM


async def test_cache_serves_nearby_points_from_one_provider_call_and_expires_by_ttl():
    clock = FakeClock()
    fake = FakeGeocoder()
    fake.add(*KENCOM, "Kencom Stage")
    g = with_cache(fake, MemoryPlaceStore(clock), ttl_seconds=3600)
    first = await g.reverse(-1.286389, 36.817223)
    again = await g.reverse(-1.286412, 36.817201)
    assert first == again == Place("Kencom Stage", "stage", "fake") and len(fake.calls) == 1
    assert g.hits == 1 and g.misses == 1
    clock.advance(3601)
    await g.reverse(*KENCOM)
    assert len(fake.calls) == 2


async def test_cache_stores_empty_results_too_so_misses_are_not_repeated():
    fake = FakeGeocoder()
    fake.nothing_at(-3.0, 45.0)
    g = with_cache(fake, MemoryPlaceStore(FakeClock()), ttl_seconds=60)
    assert not (await g.reverse(-3.0, 45.0)).found
    assert not (await g.reverse(-3.0, 45.0)).found and len(fake.calls) == 1


async def test_an_empty_answer_is_kept_for_an_hour_not_for_the_whole_ttl():
    """A misrouted provider or a gap in the map must heal within the hour, not after a month."""
    clock = FakeClock()
    fake = FakeGeocoder()
    fake.nothing_at(-3.0, 45.0)
    g = with_cache(fake, MemoryPlaceStore(clock), ttl_seconds=30 * 86400)
    await g.reverse(-3.0, 45.0)
    clock.advance(EMPTY_ANSWER_TTL_SECONDS - 1)
    await g.reverse(-3.0, 45.0)
    assert len(fake.calls) == 1
    clock.advance(2)
    await g.reverse(-3.0, 45.0)
    assert len(fake.calls) == 2


class Gated:
    """A provider that answers only when released, so concurrent callers really overlap."""

    name = "gated"

    def __init__(self, fail: bool = False) -> None:
        self.release = asyncio.Event()
        self.calls = 0
        self.fail = fail

    async def reverse(self, lat: float, lon: float) -> Place:
        self.calls += 1
        await self.release.wait()
        if self.fail:
            raise GeocoderTemporary("provider_down")
        return Place("Kencom Stage", "stage", self.name)

    async def healthcheck(self) -> HealthResult:
        return HealthResult(True, self.name)


async def test_concurrent_misses_on_one_cell_share_one_provider_lookup():
    provider = Gated()
    store = MemoryPlaceStore(FakeClock())
    g = with_cache(provider, store, ttl_seconds=600)
    callers = [asyncio.create_task(g.reverse(-1.286389 + i * 1e-5, 36.817223)) for i in range(20)]
    await asyncio.sleep(0)
    provider.release.set()
    places = await asyncio.gather(*callers)
    assert provider.calls == 1 and g.merged == 19 and {p.name for p in places} == {"Kencom Stage"}
    assert await store.get("gated", cell_for(*KENCOM)) is not None and not g._inflight


async def test_a_shared_lookup_that_fails_fails_every_waiter_and_the_next_call_tries_again():
    provider = Gated(fail=True)
    g = with_cache(provider, MemoryPlaceStore(FakeClock()), ttl_seconds=600)
    callers = [asyncio.create_task(g.reverse(*KENCOM)) for _ in range(3)]
    await asyncio.sleep(0)
    provider.release.set()
    results = await asyncio.gather(*callers, return_exceptions=True)
    assert provider.calls == 1 and all(isinstance(r, GeocoderTemporary) for r in results)
    provider.fail = False
    assert (await g.reverse(*KENCOM)).found and provider.calls == 2


async def test_a_caller_that_gives_up_does_not_cancel_the_lookup_for_the_others():
    provider = Gated()
    g = with_cache(provider, MemoryPlaceStore(FakeClock()), ttl_seconds=600)
    leaver, stayer = asyncio.create_task(g.reverse(*KENCOM)), asyncio.create_task(g.reverse(*KENCOM))
    await asyncio.sleep(0)
    leaver.cancel()
    provider.release.set()
    assert (await stayer).found and provider.calls == 1
    with pytest.raises(asyncio.CancelledError):
        await leaver


async def test_every_attempt_takes_a_rate_token_because_retries_sit_outside_the_limiter():
    clock = FakeClock()
    g = select(
        Settings(geocoder="fake", geocoder_rate_per_second=1.0, _env_file=None),
        clock=clock,
        retry=RetryPolicy(attempts=3, jitter=0),
    )
    fake = g.inner.inner.inner
    fake.fail_next("temporary", times=2)
    await g.reverse(*KENCOM)
    assert clock.sleeps == [0.2, pytest.approx(0.8), 0.4, pytest.approx(0.6)], "backoff, then the token's wait"


@pytest.mark.parametrize("ttl", ["inf", "nan", "-1", "0", str(400 * 86400)])
def test_the_cache_ttl_setting_refuses_values_that_would_break_every_geocode(ttl):
    with pytest.raises(ValidationError):
        Settings(geocoder_cache_ttl_seconds=ttl, _env_file=None)


async def test_cache_validates_coordinates_before_touching_the_store():
    g = with_cache(FakeGeocoder(), MemoryPlaceStore(FakeClock()), ttl_seconds=60)
    with pytest.raises(GeocoderPermanent):
        await g.reverse(95.0, 0.0)


async def test_rate_limit_waits_with_the_clock_and_refuses_as_a_temporary_geocoder_error():
    clock = FakeClock()
    fake = FakeGeocoder()
    g = with_rate_limit(fake, per_second=1.0, burst=1, clock=clock, max_wait=1.5)
    await g.reverse(*KENCOM)
    await g.reverse(*KENCOM)
    assert clock.sleeps == [1.0] and len(fake.calls) == 2
    g2 = with_rate_limit(FakeGeocoder(), per_second=0.1, burst=1, clock=clock, max_wait=1.0)
    await g2.reverse(*KENCOM)
    with pytest.raises(GeocoderTemporary) as e:
        await g2.reverse(*KENCOM)
    assert e.value.code == "rate_limited" and e.value.retry_after == pytest.approx(10.0)


async def test_cache_hits_do_not_consume_rate_tokens():
    clock = FakeClock()
    fake = FakeGeocoder()
    g = with_cache(
        with_rate_limit(fake, per_second=1.0, burst=1, clock=clock), MemoryPlaceStore(clock), ttl_seconds=600
    )
    for _ in range(5):
        await g.reverse(*KENCOM)
    assert len(fake.calls) == 1 and clock.sleeps == []


async def test_retry_retries_temporary_only():
    clock = FakeClock()
    fake = FakeGeocoder()
    fake.fail_next("temporary", times=2)
    g = with_retry(fake, RetryPolicy(attempts=3, jitter=0), clock)
    assert (await g.reverse(*KENCOM)).found and clock.sleeps == [0.2, 0.4]
    fake.fail_next("permanent")
    with pytest.raises(GeocoderPermanent):
        await g.reverse(*KENCOM)
    assert clock.sleeps == [0.2, 0.4]


async def test_points_two_hundred_metres_apart_in_one_cell_are_geocoded_once():
    fake = FakeGeocoder()
    g = with_cache(fake, MemoryPlaceStore(FakeClock()), ttl_seconds=600)
    await g.reverse(-1.286389, 36.817223)
    await g.reverse(-1.2875, 36.8165)
    await g.reverse(-1.2895, 36.817223)
    assert len(fake.calls) == 2


class BrokenStore:
    name = "broken_places"

    def __init__(self) -> None:
        self.puts = 0

    async def get(self, provider: str, cell: Cell) -> Place | None:
        raise PlaceStoreUnavailable(detail={"code": "db_unavailable"})

    async def put(self, provider: str, cell: Cell, place: Place, ttl_seconds: float, *, lat: float, lon: float) -> None:
        self.puts += 1
        raise PlaceStoreUnavailable(detail={"code": "db_unavailable"})

    async def healthcheck(self) -> HealthResult:
        return HealthResult(False, self.name, "db_unavailable")


async def test_a_store_outage_falls_through_to_the_provider_and_is_logged(caplog):
    fake = FakeGeocoder()
    fake.add(*KENCOM, "Kencom Stage")
    g = with_cache(fake, BrokenStore(), ttl_seconds=600)
    assert (await g.reverse(*KENCOM)).name == "Kencom Stage"
    assert g.store_errors == 2 and len(fake.calls) == 1
    events = [r for r in caplog.records if getattr(r, "event", None) == "place_store_unavailable"]
    assert [r.op for r in events] == ["get", "put"] and all(r.code == "db_unavailable" for r in events)


async def test_health_stays_ok_on_a_store_outage_but_says_it_is_serving_uncached():
    g = with_cache(FakeGeocoder(), BrokenStore(), ttl_seconds=600)
    health = await g.healthcheck()
    assert health.ok and "cache broken_places: db_unavailable, serving uncached" in health.detail
    assert (await with_cache(FakeGeocoder(), MemoryPlaceStore(FakeClock()), ttl_seconds=600).healthcheck()).ok
