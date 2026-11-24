"""Google Geocoding adapter.

This provider authenticates with a `key` query parameter, which it requires and which no header replaces,
so the request URL carries a credential. That credential is a billing and quota secret, not a path to tenant
data, but it must not reach a log or an error report. Three things keep it out, and a change to any one of
them should be weighed against the other two: ops pins the `httpx` and `httpcore` loggers above INFO so the
usual request line never appears; `rada.adapters.http.request` builds its errors from the exception type name
only, never the URL or the body; and `_without_cause` below stops an httpx failure, whose own repr embeds the
full URL, from being chained to the error we raise. `tests/adapters/geocoder/test_google.py` asserts the key
appears nowhere in a rendered traceback.
"""

import time
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from rada.adapters import http
from rada.adapters.errors import AdapterConfigError, HealthResult
from rada.adapters.geocoder.port import (
    ERRORS,
    LANDMARK_KINDS,
    GeocoderError,
    GeocoderPermanent,
    GeocoderTemporary,
    Place,
    PlaceKind,
    nothing,
    validate_coords,
)

BASE_URL = "https://maps.googleapis.com"
ALLOW = frozenset({"maps.googleapis.com"})
GEOCODE_PATH = "/maps/api/geocode/json"
RESULT_TYPES = "bus_station|transit_station|route|neighborhood|sublocality|locality|point_of_interest|establishment"
"""Geocoding address types only. A petrol station, car wash or garage comes back under
`point_of_interest|establishment` with `gas_station` and the rest still in the result's own `types`, which
`classify` reads; the Places API types are not accepted here, and an unknown filter value would come back as
INVALID_REQUEST, which this adapter treats as permanent."""
HEALTH_POINT = (-1.286389, 36.817223)

TEMPORARY_STATUSES = frozenset({"OVER_QUERY_LIMIT", "UNKNOWN_ERROR", "OVER_DAILY_LIMIT"})
PERMANENT_STATUSES = frozenset({"REQUEST_DENIED", "INVALID_REQUEST"})
KIND_BY_TYPE: tuple[tuple[str, PlaceKind], ...] = (
    ("gas_station", "fuel"),
    ("car_wash", "car_wash"),
    ("car_repair", "garage"),
    ("bus_station", "stage"),
    ("transit_station", "stage"),
    ("route", "road"),
    ("neighborhood", "suburb"),
    ("sublocality", "suburb"),
    ("locality", "town"),
    ("point_of_interest", "poi"),
    ("establishment", "poi"),
    ("administrative_area_level_2", "area"),
    ("administrative_area_level_1", "area"),
)


def classify(types: Sequence[str]) -> PlaceKind:
    present = {str(t) for t in types}
    for google_type, kind in KIND_BY_TYPE:
        if google_type in present:
            return kind
    return "unknown"


def pick_name(result: Mapping[str, Any], kind: PlaceKind) -> str:
    """A landmark is named by its own first address line ("Shell Westlands"), everything else by the component that
    matches its kind. Reverse geocoding lists a landmark's components street number first, so reading them in order
    would name a petrol station after a house number."""
    components = result.get("address_components")
    if isinstance(components, Sequence) and kind not in LANDMARK_KINDS:
        wanted = {"road": "route", "suburb": "sublocality", "town": "locality"}.get(kind)
        for component in components:
            if isinstance(component, Mapping):
                types = set(component.get("types") or [])
                if wanted is None or wanted in types or (kind == "suburb" and "neighborhood" in types):
                    name = str(component.get("long_name") or "").strip()
                    if name:
                        return name
    formatted = str(result.get("formatted_address") or "").strip()
    return formatted.split(",")[0].strip() if formatted else ""


def _without_cause(error: GeocoderError) -> GeocoderError:
    """Rebuild a transport error so the httpx exception, which embeds the full URL, is not chained to it.

    This provider takes its credential as a `key` query parameter, so the request URL is itself a secret.
    An httpx failure keeps that URL in its own repr, and `raise ... from e` would carry it into any report
    of the outer error. Everything we act on (the stable code, the status, the underlying exception type) is
    already copied onto the error we raise, so dropping the chain costs diagnosis nothing here.
    """
    rebuilt = type(error)(error.code, str(error), detail=error.detail, retry_after=error.retry_after)
    rebuilt.__suppress_context__ = True
    return rebuilt


class GoogleGeocoder:
    name = "google"

    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None):
        if not api_key:
            raise AdapterConfigError(
                "missing_setting", "RADA_GOOGLE_GEOCODING_API_KEY is required when RADA_GEOCODER=google"
            )
        self._key = api_key
        self.unknown_kinds = 0
        self.client = http.client(BASE_URL, ALLOW, headers={"Accept": "application/json"}, transport=transport)

    async def aclose(self) -> None:
        await self.client.aclose()

    async def _geocode(self, lat: float, lon: float) -> Mapping[str, Any]:
        params = {"latlng": f"{lat:.6f},{lon:.6f}", "result_type": RESULT_TYPES, "language": "en", "key": self._key}
        try:
            response = await http.request(self.client, "GET", GEOCODE_PATH, params=params, errors=ERRORS)
        except GeocoderError as e:
            raise _without_cause(e) from None
        payload = http.json_body(response, ERRORS)
        if not isinstance(payload, Mapping):
            raise GeocoderPermanent("bad_provider_json", "geocode response was not an object")
        status = str(payload.get("status") or "")
        if status in TEMPORARY_STATUSES:
            raise GeocoderTemporary(
                "provider_throttled" if "LIMIT" in status else "provider_error",
                f"provider status {status}",
                retry_after=60.0 if "LIMIT" in status else None,
            )
        if status in PERMANENT_STATUSES:
            raise GeocoderPermanent("provider_rejected", f"provider status {status}", detail={"status": status})
        if status not in ("OK", "ZERO_RESULTS"):
            raise GeocoderTemporary(
                "unknown_provider_status", f"provider status {status!r} is not known", detail={"status": status}
            )
        return payload

    async def reverse(self, lat: float, lon: float) -> Place:
        lat, lon = validate_coords(lat, lon)
        payload = await self._geocode(lat, lon)
        results = payload.get("results") or []
        if payload.get("status") == "ZERO_RESULTS" or not results:
            return nothing(self.name)
        first = results[0] if isinstance(results[0], Mapping) else {}
        kind = classify(first.get("types") or [])
        if kind == "unknown":
            self.unknown_kinds += 1
        name = pick_name(first, kind)
        return Place(name, kind, self.name) if name else nothing(self.name)

    async def healthcheck(self) -> HealthResult:
        started = time.monotonic()
        try:
            payload = await self._geocode(*HEALTH_POINT)
        except (GeocoderTemporary, GeocoderPermanent, http.Indeterminate) as e:
            return HealthResult(
                False, self.name, f"{getattr(e, 'code', 'error')}: {e}", int((time.monotonic() - started) * 1000)
            )
        return HealthResult(
            True, self.name, f"status {payload.get('status')}", int((time.monotonic() - started) * 1000)
        )
