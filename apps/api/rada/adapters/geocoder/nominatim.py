import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

from rada.adapters import http
from rada.adapters.errors import HealthResult
from rada.adapters.geocoder.port import ERRORS, GeocoderPermanent, Place, PlaceKind, nothing, validate_coords

USER_AGENT = "rada/0.1 (ops@priori.co.ke)"
REVERSE_PATH = "/reverse"
STATUS_PATH = "/status"
ZOOM_BUILDING = 18
"""Nominatim stops at the street at 17 and below, so a stop, fuel station, car wash or garage is only seen at 18."""

STAGE_TYPES = frozenset({"bus_stop", "bus_station", "platform", "stop_position", "station", "taxi"})
TOWN_TYPES = frozenset({"city", "town", "village", "hamlet", "municipality"})
SUBURB_TYPES = frozenset({"suburb", "neighbourhood", "quarter", "residential", "city_block", "borough", "locality"})
POI_CATEGORIES = frozenset({"amenity", "shop", "building", "office", "tourism", "leisure", "healthcare", "education"})
SERVICE_TYPES: dict[tuple[str, str], PlaceKind] = {
    ("amenity", "fuel"): "fuel",
    ("amenity", "car_wash"): "car_wash",
    ("shop", "car_repair"): "garage",
}
"""The OSM tags for the places a matatu visits to be served. Matched before the general POI categories, which
would otherwise flatten all three into `poi` and lose the one thing the engine needs to call a run noise."""
ADDRESS_NAME_KEYS = (
    "road",
    "pedestrian",
    "neighbourhood",
    "suburb",
    "quarter",
    "village",
    "town",
    "city",
    "county",
    "state",
)


def classify(category: str, kind: str) -> PlaceKind:
    category, kind = category.lower(), kind.lower()
    service = SERVICE_TYPES.get((category, kind))
    if service is not None:
        return service
    if category == "public_transport" or kind in STAGE_TYPES:
        return "stage"
    if category == "highway":
        return "road"
    if category == "place":
        if kind in TOWN_TYPES:
            return "town"
        if kind in SUBURB_TYPES:
            return "suburb"
        return "area"
    if category in POI_CATEGORIES:
        return "poi"
    if category in ("boundary", "landuse", "natural"):
        return "area"
    return "unknown"


def own_name(payload: Mapping[str, Any]) -> str:
    return str(payload.get("name") or "").strip()


def place_kind(payload: Mapping[str, Any]) -> PlaceKind:
    """The OSM kind, except that a POI with no name of its own is labelled after what surrounds it, so it is no
    landmark: at building zoom that is every unnamed car park, and calling it one would hide a garage beside it."""
    kind = classify(str(payload.get("category") or payload.get("class") or ""), str(payload.get("type") or ""))
    return "area" if kind == "poi" and not own_name(payload) else kind


def pick_name(payload: Mapping[str, Any]) -> str:
    name = own_name(payload)
    if name:
        return name
    address = payload.get("address")
    if isinstance(address, Mapping):
        for key in ADDRESS_NAME_KEYS:
            value = str(address.get(key) or "").strip()
            if value:
                return value
    display = str(payload.get("display_name") or "").strip()
    return display.split(",")[0].strip() if display else ""


class NominatimGeocoder:
    name = "nominatim"

    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None, zoom: int = ZOOM_BUILDING):
        host = (urlsplit(base_url).hostname or "").lower()
        self.base_url = http.check_url(base_url, {host} if host else set())
        self.zoom = zoom
        self.unknown_kinds = 0
        self.client = http.client(
            self.base_url, {host}, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, transport=transport
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    async def reverse(self, lat: float, lon: float) -> Place:
        lat, lon = validate_coords(lat, lon)
        params = {
            "lat": f"{lat:.6f}",
            "lon": f"{lon:.6f}",
            "format": "jsonv2",
            "zoom": str(self.zoom),
            "addressdetails": "1",
        }
        response = await http.request(self.client, "GET", REVERSE_PATH, params=params, errors=ERRORS)
        payload = http.json_body(response, ERRORS)
        if not isinstance(payload, Mapping):
            raise GeocoderPermanent("bad_provider_json", "reverse response was not an object")
        if payload.get("error"):
            return nothing(self.name)
        kind = place_kind(payload)
        if kind == "unknown":
            self.unknown_kinds += 1
        name = pick_name(payload)
        return Place(name, kind, self.name) if name else nothing(self.name)

    async def healthcheck(self) -> HealthResult:
        started = time.monotonic()
        try:
            response = await http.request(self.client, "GET", STATUS_PATH, params={"format": "json"}, errors=ERRORS)
            payload = http.json_body(response, ERRORS)
        except (GeocoderPermanent, http.Temporary, http.Indeterminate) as e:
            return HealthResult(
                False, self.name, f"{getattr(e, 'code', 'error')}: {e}", int((time.monotonic() - started) * 1000)
            )
        ok = isinstance(payload, Mapping) and str(payload.get("status")) == "0"
        updated = str(payload.get("data_updated", "")) if isinstance(payload, Mapping) else ""
        detail = (
            f"data updated {updated}"
            if ok and updated
            else (str(payload.get("message", "")) if isinstance(payload, Mapping) else "bad status body")
        )
        return HealthResult(ok, self.name, detail, int((time.monotonic() - started) * 1000))
