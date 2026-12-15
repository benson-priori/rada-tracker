"""Shapes of the zone routes: the fleet's published zone set, the draft being edited, and a zone as the editor writes
it. The set's version is the one trips record as `zone_set_version`, so a trip can be read against the geometry it was
recognised under. Requests forbid unknown fields, so the set and the fleet come from the route, never the body."""

import hashlib
import json
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, Field

from rada.api.security.models import ResponseModel, StrictModel
from rada.fleet.models import Zone, ZoneRoute, ZoneSet

ZONES_MAX = 200
"""`fleet.zone_set_publish` refuses a set with more."""
ALIASES_MAX = 10
DraftTag = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
_UNSHOWABLE = frozenset(map(chr, [*range(0x20), 0x7F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)]))
"""Control characters and bidi overrides: a name is shown on screens and in `zone_name`, so it must read as typed."""


def showable(name: str) -> str:
    if not _UNSHOWABLE.isdisjoint(name):
        raise ValueError("a zone name holds no control or bidi characters")
    return name


ZoneName = Annotated[str, Field(min_length=1, max_length=60), AfterValidator(showable)]
Latitude = Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
Longitude = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
RadiusM = Annotated[int, Field(ge=20, le=20000)]


def draft_tag(draft: ZoneSet, zones: Sequence[Zone]) -> str:
    """Changes with any zone of the draft, or with a different draft, so a publish names exactly what was reviewed."""
    shape = [str(draft.id), *sorted([str(z.id), z.name, *z.aliases, z.lat, z.lon, z.radius_m, z.main] for z in zones)]
    return hashlib.sha256(json.dumps(shape).encode()).hexdigest()[:32]


class ZoneIn(StrictModel):
    """`main` is this zone's own terminus flag, required on every write so an edit never unticks it by omission; the
    other zones keep theirs. A published set needs at least one terminus, and a trip is complete on arrival at any."""

    name: ZoneName
    lat: Latitude
    lon: Longitude
    radius_m: RadiusM
    main: bool


class AreaIn(StrictModel):
    """One area named from the ground and published at once. Trips start and end there unless vehicles park there for
    the night, which `overnight` says; null is "not sure", and the fleet's own night parking answers it."""

    name: ZoneName
    lat: Latitude
    lon: Longitude
    radius_m: RadiusM
    overnight: bool | None


class ZoneNamesIn(StrictModel):
    """All the names of one place: the one every screen shows and the others people call it, which replace those it
    has. Both are required, so a name is never dropped by leaving it out."""

    name: ZoneName
    aliases: Annotated[list[ZoneName], Field(max_length=ALIASES_MAX)]


class ZonePublishIn(StrictModel):
    """The `tag` of the draft as shown; 409 `draft_changed` when the draft has changed since."""

    tag: DraftTag


class ZoneSetOut(ResponseModel):
    id: UUID
    version: int
    published_at: datetime
    zones: int

    @classmethod
    def of(cls, s: ZoneSet) -> "ZoneSetOut":
        return cls(id=s.id, version=s.version, published_at=s.published_at, zones=s.zones)


class ZoneOut(ResponseModel):
    id: UUID
    name: str
    lat: float
    lon: float
    radius_m: int
    main: bool
    aliases: list[str]

    @classmethod
    def of(cls, z: Zone) -> "ZoneOut":
        return cls(id=z.id, name=z.name, lat=z.lat, lon=z.lon, radius_m=z.radius_m, main=z.main, aliases=z.aliases)


class ZonesOut(ResponseModel):
    """Termini first, then by name. `zone_set` is null and `items` empty until the fleet first publishes."""

    zone_set: ZoneSetOut | None
    items: Annotated[list[ZoneOut], Field(max_length=ZONES_MAX)]


class ZoneDraftSetOut(ResponseModel):
    id: UUID
    zones: int
    created_at: datetime
    tag: DraftTag


class ZoneDraftOut(ResponseModel):
    """The draft being edited, termini first then by name. `zone_set` is null and `items` empty when none is open."""

    zone_set: ZoneDraftSetOut | None
    items: Annotated[list[ZoneOut], Field(max_length=ZONES_MAX)]

    @classmethod
    def of(cls, draft: ZoneSet | None, zones: Sequence[Zone]) -> "ZoneDraftOut":
        if draft is None:
            return cls(zone_set=None, items=[])
        head = ZoneDraftSetOut(id=draft.id, zones=len(zones), created_at=draft.created_at, tag=draft_tag(draft, zones))
        return cls(zone_set=head, items=[ZoneOut.of(z) for z in zones])


class RouteCheckpointOut(ResponseModel):
    lat: float
    lon: float


class MapRouteOut(ResponseModel):
    id: UUID
    origin_zone_id: UUID
    destination_zone_id: UUID
    checkpoints: list[RouteCheckpointOut]

    @classmethod
    def of(cls, r: ZoneRoute) -> "MapRouteOut":
        return cls(
            id=r.id,
            origin_zone_id=r.origin_zone,
            destination_zone_id=r.destination_zone,
            checkpoints=[RouteCheckpointOut(lat=c["lat"], lon=c["lon"]) for c in r.checkpoints],
        )


class MapLayersOut(ResponseModel):
    """Null version, with empty lists, until the fleet first publishes zones."""

    zone_set_version: int | None
    zones: Annotated[list[ZoneOut], Field(max_length=ZONES_MAX)]
    routes: list[MapRouteOut]
