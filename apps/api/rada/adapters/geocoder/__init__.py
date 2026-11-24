from typing import TYPE_CHECKING

from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock
from rada.adapters.errors import AdapterConfigError
from rada.adapters.geocoder.decorators import with_cache, with_rate_limit, with_retry
from rada.adapters.geocoder.fake import FakeGeocoder
from rada.adapters.geocoder.google import GoogleGeocoder
from rada.adapters.geocoder.nominatim import NominatimGeocoder
from rada.adapters.geocoder.none import NoGeocoder
from rada.adapters.geocoder.pg_store import PgPlaceStore
from rada.adapters.geocoder.port import (
    Geocoder,
    GeocoderError,
    GeocoderIndeterminate,
    GeocoderPermanent,
    GeocoderTemporary,
    Place,
    PlaceKind,
    cell_for,
)
from rada.adapters.geocoder.store import MemoryPlaceStore, PlaceStore, PlaceStoreUnavailable
from rada.adapters.registry import Registry
from rada.adapters.retry import RetryPolicy

if TYPE_CHECKING:
    from rada.core.settings import Settings

__all__ = [
    "FakeGeocoder",
    "Geocoder",
    "GeocoderError",
    "GeocoderIndeterminate",
    "GeocoderPermanent",
    "GeocoderTemporary",
    "GoogleGeocoder",
    "MemoryPlaceStore",
    "NoGeocoder",
    "NominatimGeocoder",
    "PgPlaceStore",
    "Place",
    "PlaceKind",
    "PlaceStore",
    "PlaceStoreUnavailable",
    "cell_for",
    "registry",
    "select",
    "with_cache",
    "with_rate_limit",
    "with_retry",
]

registry: Registry[Geocoder] = Registry("geocoder", "RADA_GEOCODER")


def _secret(value: object) -> str | None:
    if value is None:
        return None
    getter = getattr(value, "get_secret_value", None)
    return str(getter()) if getter else str(value)


def _fake(settings: "Settings") -> Geocoder:
    return FakeGeocoder()


def _none(settings: "Settings") -> Geocoder:
    return NoGeocoder()


def _nominatim(settings: "Settings") -> Geocoder:
    return NominatimGeocoder(settings.nominatim_url)


def _google(settings: "Settings") -> Geocoder:
    return GoogleGeocoder(_secret(settings.google_geocoding_api_key) or "")


registry.add("fake", _fake)
registry.add("none", _none)
registry.add("nominatim", _nominatim)
registry.add("google", _google)


def select(
    settings: "Settings",
    *,
    clock: Clock | None = None,
    store: PlaceStore | None = None,
    retry: RetryPolicy | None = None,
) -> Geocoder:
    """Compose `with_cache(with_retry(with_rate_limit(adapter)))`: every attempt, retries included, takes a token.

    The bucket is per process, so N processes geocoding at once may reach N times the configured rate.
    `none` calls no provider, so it comes back bare: nothing to limit or retry, and no empty answers in the cache.
    """
    if settings.environment == "production" and settings.geocoder == "fake":
        raise AdapterConfigError(
            "fake_geocoder_in_production",
            'the fake geocoder invents place names ("Grid R... C...") that owners would take as real and the place '
            "cache would keep; production must set RADA_GEOCODER=none or a vetted provider",
        )
    adapter = registry.build(settings.geocoder, settings)
    if isinstance(adapter, NoGeocoder):
        return adapter
    clock = clock or SystemClock()
    limited = with_rate_limit(adapter, settings.geocoder_rate_per_second, clock=clock)
    retried = with_retry(limited, retry, clock)
    return with_cache(retried, store or MemoryPlaceStore(clock), settings.geocoder_cache_ttl_seconds)
