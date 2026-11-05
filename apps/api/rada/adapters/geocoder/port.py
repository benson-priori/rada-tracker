import math
from dataclasses import dataclass
from typing import Literal, Protocol

from rada.adapters.errors import AdapterError, HealthResult, Indeterminate, Permanent, Temporary
from rada.adapters.http import ErrorFamily
from rada.adapters.validation import lure, one_line

PlaceKind = Literal["stage", "road", "suburb", "town", "poi", "area", "fuel", "car_wash", "garage", "unknown"]
PLACE_KINDS: frozenset[str] = frozenset(
    {"stage", "road", "suburb", "town", "poi", "area", "fuel", "car_wash", "garage", "unknown"}
)
SERVICE_KINDS: frozenset[str] = frozenset({"fuel", "car_wash", "garage"})
"""Where a vehicle goes to be served rather than to carry anyone: a run that ends in one is noise, not a trip."""
LANDMARK_KINDS: frozenset[str] = frozenset({"stage", "poi"}) | SERVICE_KINDS
"""Kinds whose name is the place itself ("Shell Westlands"), not the road or area around it."""


class GeocoderError(AdapterError):
    code = "geocoder_error"


class GeocoderTemporary(GeocoderError, Temporary):
    code = "geocoder_temporary"


class GeocoderPermanent(GeocoderError, Permanent):
    code = "geocoder_permanent"


class GeocoderIndeterminate(GeocoderError, Indeterminate):
    code = "geocoder_indeterminate"


ERRORS = ErrorFamily(GeocoderTemporary, GeocoderPermanent, GeocoderIndeterminate)


MAX_NAME = 80


def clean_name(value: object) -> str:
    """Make a provider's place name safe to put in an SMS to an owner.

    Place names come from crowd-edited map data, so they are attacker-influenced text that ends up
    in a message we pay for and that an owner trusts. Line breaks would let a name forge extra lines
    in a template, control and format characters can hide or reorder what is displayed, and an
    unbounded name would push one SMS into several segments and inflate the bill. A name carrying a
    phone number or a link is a lure ("call 0712...", "pay at bit.ly/..."), not a place, so it is
    dropped whole and the caller shows coordinates instead.
    """
    text = one_line(value)
    if lure(text):
        return ""
    return text[:MAX_NAME].strip()


@dataclass(frozen=True)
class Place:
    name: str
    kind: PlaceKind
    source: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", clean_name(self.name))
        object.__setattr__(self, "kind", normalise_kind(self.kind))

    @property
    def found(self) -> bool:
        return bool(self.name)


class Geocoder(Protocol):
    name: str

    async def reverse(self, lat: float, lon: float) -> Place: ...

    async def healthcheck(self) -> HealthResult: ...


def validate_coords(lat: object, lon: object) -> tuple[float, float]:
    if (
        isinstance(lat, bool)
        or isinstance(lon, bool)
        or not isinstance(lat, int | float)
        or not isinstance(lon, int | float)
    ):
        raise GeocoderPermanent("invalid_coordinates", "latitude and longitude must be numbers")
    lat_f, lon_f = float(lat), float(lon)
    if (
        not (math.isfinite(lat_f) and math.isfinite(lon_f))
        or not (-90.0 <= lat_f <= 90.0)
        or not (-180.0 <= lon_f <= 180.0)
    ):
        raise GeocoderPermanent(
            "invalid_coordinates", "latitude must be within [-90, 90] and longitude within [-180, 180]"
        )
    return lat_f, lon_f


def cache_key(lat: float, lon: float, precision: int = 4) -> str:
    return f"{round(lat, precision):.{precision}f},{round(lon, precision):.{precision}f}"


CELL_SIZE_UDEG = 2000


@dataclass(frozen=True)
class Cell:
    """A square of the grid places are cached and learned on, in micro-degrees.

    The default 2000 (0.002 degrees, about 220 m in Kenya) groups the turn-back points of one place
    into one cell, so a place is geocoded once and counted as one. Computed here and nowhere else:
    the database stores the integers it is given and never recomputes them.
    """

    size: int
    lat: int
    lon: int


def cell_for(lat: float, lon: float, size: int = CELL_SIZE_UDEG) -> Cell:
    return Cell(size, round(lat * 1_000_000) // size, round(lon * 1_000_000) // size)


def normalise_kind(value: object) -> PlaceKind:
    return value if value in PLACE_KINDS else "unknown"  # type: ignore[return-value]


def nothing(source: str) -> Place:
    return Place("", "unknown", source)
