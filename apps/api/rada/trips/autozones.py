"""Automatic zones: where a tenant's vehicles stand still longest, each named and classified by Rada itself and
published by the system through `fleet.zone_set_auto_publish`. A place where a vehicle mostly stands at night is
where it parks: a zone of kind `night`, never a terminus. Where the vehicle's stage order fits catalogue routes,
only places at those routes' ends are termini; otherwise every daytime place is. A daytime place the geocoder calls
a petrol station, a car wash or a garage is a zone of that kind and never a terminus, because a run that ends there
is a service visit, not a trip; so is a place with no landmark at all whose daytime stands are long and seldom. The
database keeps the owner's renames and removals, demotes a terminus over a night spot, and suffixes a name an owner
already uses.

Naming runs in `resolve`, after the clustering, because it asks a provider: `plan` stays pure and testable, and the
provider is asked once per place rather than once per still fix. A place the provider cannot name still gets one
(`rada.trips.naming`): the zone a name is required for never falls back to "Place 1"."""

import asyncio
import json
import logging
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from itertools import count
from typing import Any, Literal, Protocol
from uuid import UUID

from rada.adapters.geocoder.port import SERVICE_KINDS, Geocoder, GeocoderError, Place as GeoPlace, cell_for
from rada.core.db import Db
from rada.core.errors import error_code
from rada.core.geo import distance_m
from rada.trips import route_match
from rada.trips.dwell import Place, StillLog
from rada.trips.naming import landmark, name_for
from rada.trips.passenger_names import PassengerNames
from rada.trips.positions import Position
from rada.trips.route_match import Fit, Passages
from rada.trips.stages import Catalogue
from rada.trips.telemetry import to_position
from rada.trips.zones import ZoneSet

log = logging.getLogger("rada.trips.autozones")

ZoneKind = Literal["terminus", "stage", "night", "garage", "car_wash", "fuel"]
ZONE_KINDS: frozenset[str] = frozenset({"terminus", "stage", "night", "garage", "car_wash", "fuel"})
NOISE_ZONE_KINDS: frozenset[str] = frozenset({"garage", "car_wash", "fuel"})
"""The kinds a run may end in without being a trip. Kept beside the geocoder's `SERVICE_KINDS`, which they mirror."""

RADIUS_M = 150
NAME_WITHIN_M = 150
END_WITHIN_M = 300
MERGE_M = 2 * RADIUS_M
MAX_ZONES = 200
MAX_NIGHT_SPOTS = 5
NAME_MAX = 60
LOOKBACK = timedelta(days=60)
RETIRE_AFTER = timedelta(days=60)
PAGE = 5000
NAME_TIMEOUT_S = 10.0
"""The most one name lookup may take. The whole job is bounded by this times the places it has to ask about, and a
provider that fails once is not asked again in the run, so an outage costs one timeout, not two hundred."""
NEAR_WITHIN_M = 2000
"""How far "Near <place>" may reach. Beyond this the named place says nothing useful about where the vehicle stood,
so the coordinates are the honest answer."""
NIGHT_LABEL = "Night parking"
"""What a night spot with nothing named within reach is called. It is never sent to a provider, so this is all Rada
can say about it, and it says more to an owner than its coordinates do."""
NIGHT_LABEL_RE = re.compile(re.escape(NIGHT_LABEL) + " ([1-9][0-9]{0,3})")
GARAGE_DAY_S = 3600.0
"""An hour or more of daytime standing per visit, at a place with no landmark and few visits, is a garage."""


@dataclass(frozen=True, slots=True)
class Source:
    vehicle: UUID
    imei: str
    from_at: datetime
    until: datetime | None


@dataclass(frozen=True, slots=True)
class Known:
    key: str
    override: str | None
    last_seen: datetime
    name: str = ""
    """The name the layer last published the key with."""


@dataclass(frozen=True, slots=True)
class Evidence:
    vehicle: UUID
    places: tuple[Place, ...]
    fits: tuple[Fit, ...]
    positions: int

    def termini(self, catalogue: Catalogue | None) -> set[int]:
        """The daytime places near an end of a leading route, when at least two are; else every daytime place."""
        day = [i for i, p in enumerate(self.places) if not p.mostly_nights]
        if catalogue is None or not self.fits:
            return set(day)
        ends = {sid for f in self.fits for sid in f.route.ends}
        at_ends = {
            i
            for i in day
            if any(s.id in ends for _, s in catalogue.near(self.places[i].lat, self.places[i].lon, END_WITHIN_M))
        }
        return at_ends if len(at_ends) >= 2 else set(day)


@dataclass(frozen=True, slots=True)
class Candidate:
    key: str
    name: str
    lat: float
    lon: float
    kind: ZoneKind
    still_s: float
    vehicles: int
    stage: str = ""
    """The catalogue stop this place sits on, kept apart from `name` so a later naming pass can still prefer it."""
    day_s_per_visit: float = 0.0
    seldom: bool = False
    passenger: str = ""
    """The approved stage name whose radius holds this place: the name passengers use, ahead of the catalogue's."""

    @property
    def main(self) -> bool:
        """A terminus is the one kind a trip may start and end at; every other kind is a plain zone."""
        return self.kind == "terminus"

    @property
    def noise(self) -> bool:
        return self.kind in NOISE_ZONE_KINDS

    @property
    def from_catalogue(self) -> bool:
        return self.key.startswith("stop:")

    def payload(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "lat": self.lat,
            "lon": self.lon,
            "radius_m": RADIUS_M,
            "main": self.main,
            "kind": self.kind,
        }


@dataclass(frozen=True, slots=True)
class AutoPlan:
    zones: tuple[Candidate, ...]
    retire: tuple[str, ...]
    night: Mapping[UUID, tuple[tuple[float, float], ...]]
    skipped: int
    night_numbers: Mapping[str, int] = field(default_factory=dict)
    """The N of the "Night parking N" the layer gave each key it goes on publishing under its own name, so naming the
    plan again keeps those numbers."""

    def payload(self) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]]]:
        """`p_zones`, `p_retire` and `p_night` for `fleet.zone_set_auto_publish`."""
        night = [
            {"vehicle_id": str(v), "spots": [{"lat": lat, "lon": lon, "radius_m": RADIUS_M} for lat, lon in spots]}
            for v, spots in self.night.items()
        ]
        return [z.payload() for z in self.zones], list(self.retire), night


@dataclass(frozen=True, slots=True)
class Published:
    zone_set_id: UUID
    version: int
    published: bool
    zones: int
    main: int
    demoted: int


@dataclass(frozen=True, slots=True)
class Preview:
    """What a publish would leave the engine with, worked out and thrown away."""

    zones: ZoneSet
    changed: bool
    demoted: int


class _Cluster:
    def __init__(self, p: Place, main: bool, vehicle: UUID):
        self.lat, self.lon, self.still_s = p.lat, p.lon, p.still_s
        self.main, self.night, self.vehicles = main, p.mostly_nights, {vehicle}
        self.day_s_per_visit, self.seldom = p.day_s_per_visit, p.seldom

    def take(self, p: Place, main: bool, vehicle: UUID) -> None:
        self.still_s += p.still_s
        self.main, self.night = self.main or main, self.night or p.mostly_nights
        self.vehicles.add(vehicle)
        self.day_s_per_visit = max(self.day_s_per_visit, p.day_s_per_visit)
        self.seldom = self.seldom and p.seldom

    @property
    def kind(self) -> ZoneKind:
        """What the fleet's own standing says, before a provider is asked: where it parks, where it turns trips
        round, or a stage it waits at on the way."""
        if self.night:
            return "night"
        return "terminus" if self.main else "stage"


def _key_and_stage(lat: float, lon: float, catalogue: Catalogue | None) -> tuple[str, str]:
    """A place is keyed by the catalogue stop it sits on, so the same stop is one zone for every vehicle, and
    otherwise by its grid cell. The stop's name is the first hint for naming it; a cell has none of its own."""
    stage = catalogue.nearest(lat, lon, NAME_WITHIN_M) if catalogue else None
    if stage is not None:
        return f"stop:{catalogue.key}:{stage.id}", stage.name[:NAME_MAX].strip()
    cell = cell_for(lat, lon)
    return f"cell:{cell.size}:{cell.lat}:{cell.lon}", ""


def named(zones: Sequence[Candidate], places: Mapping[str, GeoPlace], held: Mapping[str, int]) -> tuple[Candidate, ...]:
    """Every candidate's final name, by the one rule in `rada.trips.naming`.

    Two passes, because "Near <place>" needs the places that could be named outright: the first takes the catalogue
    stop or what the provider calls the point, the second falls back to the nearest place the first pass named, then
    for a night spot to "Night parking N" (`_night_numbers`), and then to the coordinates. A zone must carry a name
    the database will accept, so the chain never ends empty.
    """
    direct = [name_for(passenger=z.passenger or None, stage=z.stage or None, place=places.get(z.key)) for z in zones]
    near = [None if name else _nearest_named(zones, direct, i) for i, name in enumerate(direct)]
    nights = [z.key for i, z in enumerate(zones) if z.kind == "night" and not direct[i] and near[i] is None]
    numbers = _night_numbers(nights, {z.key for z in zones}, held)
    filled = [
        name
        or name_for(
            near=near[i],
            label=f"{NIGHT_LABEL} {numbers[z.key]}" if z.key in numbers else None,
            point=(z.lat, z.lon),
        )
        for i, (z, name) in enumerate(zip(zones, direct, strict=True))
    ]
    return tuple(replace(z, name=name) for z, name in zip(zones, _unique(filled), strict=True))


def _night_number(name: str) -> int | None:
    m = NIGHT_LABEL_RE.fullmatch(name)
    return int(m[1]) if m else None


def _night_numbers(nights: Sequence[str], planned: Collection[str], held: Mapping[str, int]) -> dict[str, int]:
    """The number each night spot in `nights` (keys, longest still first) is labelled with.

    A spot keeps the number the layer already gave it, so a rebuild in which two spots trade places in still time
    never swaps their names on the owner's screens. A new spot takes the lowest number free: one no spot in this plan
    keeps and no zone left out of it, which the layer still publishes, holds.
    """
    taken = {n for k, n in held.items() if k not in planned}
    out: dict[str, int] = {}
    for k in nights:
        if k in held and held[k] not in taken:
            out[k] = held[k]
            taken.add(held[k])
    free = (n for n in count(1) if n not in taken)
    return out | {k: next(free) for k in nights if k not in out}


def _nearest_named(zones: Sequence[Candidate], names: Sequence[str], i: int) -> str | None:
    at = min(
        ((distance_m(zones[i].lat, zones[i].lon, z.lat, z.lon), j) for j, z in enumerate(zones) if j != i and names[j]),
        default=None,
    )
    return None if at is None or at[0] > NEAR_WITHIN_M else names[at[1]]


def _kind(z: Candidate, place: GeoPlace | None) -> ZoneKind:
    """What the provider knows about a place, over what the fleet's standing alone could say.

    A night spot and a catalogue stop keep the kind the fleet's own evidence gave them: a vehicle parked at a stage
    overnight is still a stage, and the catalogue is better evidence than a reverse geocode. Elsewhere a petrol
    station, car wash or garage is taken as read. A place with no landmark at all that is stood at for an hour or
    more a visit and visited seldom is a garage: that is what a garage looks like from the outside, and calling it
    a terminus would turn every repair into a day's trips.
    """
    if z.kind == "night" or z.from_catalogue:
        return z.kind
    if place is not None and place.kind in SERVICE_KINDS:
        return place.kind  # type: ignore[return-value]
    if not landmark(place) and z.day_s_per_visit >= GARAGE_DAY_S and z.seldom:
        return "garage"
    return z.kind


async def resolve(plan: AutoPlan, geocoder: Geocoder | None, *, timeout: float = NAME_TIMEOUT_S) -> AutoPlan:
    """The plan with every place named and classified by what a provider can add, asked once per place.

    A provider that fails or is not configured costs nothing: the kinds the fleet's own standing gave stand, and
    the names fall back through the same rule. Nothing here writes, so a run can always be repeated.
    """
    places = await _ask(plan.zones, geocoder, timeout)
    classified = tuple(replace(z, kind=_kind(z, places.get(z.key))) for z in plan.zones)
    return replace(plan, zones=named(classified, places, plan.night_numbers))


async def _ask(zones: Sequence[Candidate], geocoder: Geocoder | None, timeout: float) -> dict[str, GeoPlace]:
    """A night spot is never asked about: it may be someone's home, the provider sits outside Rada, and its kind is
    already settled. It takes its name from the place beside it or its coordinates."""
    out: dict[str, GeoPlace] = {}
    if geocoder is None:
        return out
    for z in zones:
        if z.from_catalogue or z.passenger or z.kind == "night":
            continue
        try:
            async with asyncio.timeout(timeout):
                place = await geocoder.reverse(z.lat, z.lon)
        except (GeocoderError, TimeoutError) as e:
            log.warning(
                "the geocoder failed; the rest of this run's places are named from the fleet's own evidence",
                extra={"event": "autozones.geocoder_failed", "code": error_code(e), "named": len(out)},
            )
            break
        if place.found:
            out[z.key] = place
    return out


def _unique(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for name in names:
        n = seen.get(name.casefold(), 0) + 1
        seen[name.casefold()] = n
        suffix = f" {n}" if n > 1 else ""
        out.append(name[: NAME_MAX - len(suffix)].strip() + suffix)
    return out


def plan(
    evidence: Sequence[Evidence],
    catalogue: Catalogue | None,
    known: Sequence[Known],
    now: datetime,
    names: PassengerNames | None = None,
) -> AutoPlan:
    """The tenant's automatic zones from every vehicle's evidence, longest still first, at most 200. Places of
    different vehicles within 300 m are one zone; it is a terminus if any vehicle ends trips there and none parks
    there at night. Zones the owner removed are left out; an automatic zone unseen for 60 days is retired. A zone
    inside an approved stage takes the name passengers use (`names`)."""
    clusters: list[_Cluster] = []
    flagged = [(p, i in e.termini(catalogue), e.vehicle) for e in evidence for i, p in enumerate(e.places)]
    for p, main, vehicle in sorted(flagged, key=lambda f: -f[0].still_s):
        near = next((c for c in clusters if distance_m(c.lat, c.lon, p.lat, p.lon) <= MERGE_M), None)
        if near is None:
            clusters.append(_Cluster(p, main, vehicle))
        else:
            near.take(p, main, vehicle)
    removed = {k.key for k in known if k.override == "removed"}
    keyed: dict[str, tuple[str, _Cluster]] = {}
    for c in clusters:
        key, stage = _key_and_stage(c.lat, c.lon, catalogue)
        if key in keyed or key in removed:
            continue
        keyed[key] = (stage, c)
    kept = list(keyed.items())[:MAX_ZONES]
    seen = {key for key, _ in kept}
    retire = tuple(
        sorted(k.key for k in known if k.override is None and k.key not in seen and now - k.last_seen > RETIRE_AFTER)
    )
    numbers = {
        k.key: n
        for k in known
        if k.override is None and k.key not in retire and (n := _night_number(k.name)) is not None
    }
    zones = named(
        tuple(
            Candidate(
                key,
                stage,
                c.lat,
                c.lon,
                c.kind,
                c.still_s,
                len(c.vehicles),
                stage,
                c.day_s_per_visit,
                c.seldom,
                names.covering(c.lat, c.lon) if names else "",
            )
            for key, (stage, c) in kept
        ),
        {},
        numbers,
    )
    night = {e.vehicle: tuple((p.lat, p.lon) for p in e.places if p.mostly_nights)[:MAX_NIGHT_SPOTS] for e in evidence}
    return AutoPlan(zones, retire, night, len(clusters) - len(zones), numbers)


class AutoZoneSide(Protocol):
    async def sources(self, tenant: UUID) -> list[Source]: ...

    async def positions(self, imei: str, after: datetime, limit: int) -> list[Position]: ...

    async def catalogue(self) -> Catalogue | None: ...

    async def passenger_names(self) -> PassengerNames: ...

    async def known(self, tenant: UUID) -> list[Known]: ...

    async def publish(self, tenant: UUID, plan: AutoPlan) -> Published: ...

    async def preview(self, tenant: UUID, plan: AutoPlan) -> Preview: ...


async def gather(
    side: AutoZoneSide,
    tenant: UUID,
    catalogue: Catalogue | None,
    now: datetime,
    lookback: timedelta = LOOKBACK,
    progress: Callable[[UUID, int], None] | None = None,
) -> list[Evidence]:
    """Each vehicle's places and route fits from its links' positions over the lookback, read page by page; a
    tracker's time on another vehicle is never this one's."""
    by_vehicle: dict[UUID, list[Source]] = {}
    for s in await side.sources(tenant):
        by_vehicle.setdefault(s.vehicle, []).append(s)
    out = []
    for vehicle, spans in by_vehicle.items():
        log, passages, n = StillLog(), Passages(catalogue) if catalogue else None, 0
        for span in sorted(spans, key=lambda s: s.from_at):
            after = max(span.from_at, now - lookback) - timedelta(microseconds=1)
            while True:
                page = await side.positions(span.imei, after, PAGE)
                inside = [p for p in page if span.until is None or p.time < span.until]
                log.feed(inside)
                if passages:
                    passages.feed(inside)
                n += len(inside)
                if len(page) < PAGE or len(inside) < len(page):
                    break
                after = page[-1].time
            log.cut()
            if passages:
                passages.cut()
        if progress:
            progress(vehicle, n)
        fits = route_match.leading(route_match.fits(passages.days, catalogue)) if passages else []
        out.append(Evidence(vehicle, tuple(log.places(radius_m=RADIUS_M)), tuple(fits), n))
    return out


class PgAutoZones:
    """The worker's side: every link's positions, the active catalogue, and the automatic layer it publishes to."""

    def __init__(self, db: Db):
        self.db = db

    async def sources(self, tenant: UUID) -> list[Source]:
        rows = await self.db.call("fleet.auto_zone_sources", tenant)
        return [Source(r["vehicle_id"], r["imei"], r["from_at"], r["until"]) for r in rows]

    async def positions(self, imei: str, after: datetime, limit: int) -> list[Position]:
        return [to_position(r) for r in await self.db.call("telemetry.positions_since", imei, after, limit)]

    async def catalogue(self) -> Catalogue | None:
        active = [r for r in await self.db.call("fleet.stage_catalogues_list") if r["active"]]
        if not active:
            return None
        key = active[0]["key"]
        stops = await self.db.call("fleet.stage_stops_list", key)
        return Catalogue.from_rows(key, stops, await self.db.call("fleet.stage_routes_list", key))

    async def passenger_names(self) -> PassengerNames:
        return PassengerNames.from_rows(await self.db.call("fleet.named_stages_active"))

    async def known(self, tenant: UUID) -> list[Known]:
        rows = await self.db.call("fleet.auto_zones_list", tenant)
        return [Known(r["auto_key"], r["override"], r["last_seen"], r["name"]) for r in rows]

    async def publish(self, tenant: UUID, plan: AutoPlan) -> Published:
        zones, retire, night = plan.payload()
        r = await self.db.call_one("fleet.zone_set_auto_publish", tenant, _json(zones), retire, _json(night))
        return Published(r["zone_set_id"], r["version"], r["published"], r["zones"], r["main"], r["demoted"])

    async def preview(self, tenant: UUID, plan: AutoPlan) -> Preview:
        zones, retire, night = plan.payload()
        r = await self.db.call_one("fleet.zone_set_auto_preview", tenant, _json(zones), retire, _json(night))
        return Preview(ZoneSet.from_row(r), r["changed"], r["demoted"])


def _json(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), allow_nan=False)
