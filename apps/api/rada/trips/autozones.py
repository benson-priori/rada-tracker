"""Automatic zones: where a tenant's vehicles stand still longest, named after the catalogue stage within 150 m, and
published by the system through `fleet.zone_set_auto_publish`. A place where a vehicle mostly stands at night is
where it parks: a zone, a night spot, never a terminus. Where the vehicle's stage order fits catalogue routes, only
places at those routes' ends are termini; otherwise every daytime place is. The database keeps the owner's renames
and removals, demotes a terminus over a night spot, and suffixes a name an owner already uses."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from rada.adapters.geocoder.port import cell_for
from rada.core.db import Db
from rada.core.geo import distance_m
from rada.trips import route_match
from rada.trips.dwell import Place, StillLog
from rada.trips.positions import Position
from rada.trips.route_match import Fit, Passages
from rada.trips.stages import Catalogue
from rada.trips.telemetry import to_position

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
    main: bool
    still_s: float
    vehicles: int

    def payload(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "lat": self.lat,
            "lon": self.lon,
            "radius_m": RADIUS_M,
            "main": self.main,
        }


@dataclass(frozen=True, slots=True)
class AutoPlan:
    zones: tuple[Candidate, ...]
    retire: tuple[str, ...]
    night: Mapping[UUID, tuple[tuple[float, float], ...]]
    skipped: int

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


class _Cluster:
    def __init__(self, p: Place, main: bool, vehicle: UUID):
        self.lat, self.lon, self.still_s = p.lat, p.lon, p.still_s
        self.main, self.night, self.vehicles = main, p.mostly_nights, {vehicle}

    def take(self, p: Place, main: bool, vehicle: UUID) -> None:
        self.still_s += p.still_s
        self.main, self.night = self.main or main, self.night or p.mostly_nights
        self.vehicles.add(vehicle)


def _key_and_name(lat: float, lon: float, night: bool, catalogue: Catalogue | None, n: int) -> tuple[str, str]:
    stage = catalogue.nearest(lat, lon, NAME_WITHIN_M) if catalogue else None
    if stage is not None:
        return f"stop:{catalogue.key}:{stage.id}", stage.name[:NAME_MAX].strip()
    cell = cell_for(lat, lon)
    return f"cell:{cell.size}:{cell.lat}:{cell.lon}", f"{'Night parking' if night else 'Place'} {n}"


def _unique(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for name in names:
        n = seen.get(name.casefold(), 0) + 1
        seen[name.casefold()] = n
        suffix = f" {n}" if n > 1 else ""
        out.append(name[: NAME_MAX - len(suffix)].strip() + suffix)
    return out


def plan(evidence: Sequence[Evidence], catalogue: Catalogue | None, known: Sequence[Known], now: datetime) -> AutoPlan:
    """The tenant's automatic zones from every vehicle's evidence, longest still first, at most 200. Places of
    different vehicles within 300 m are one zone; it is a terminus if any vehicle ends trips there and none parks
    there at night. Zones the owner removed are left out; an automatic zone unseen for 60 days is retired."""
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
    unnamed = {False: 0, True: 0}
    for c in clusters:
        key, name = _key_and_name(c.lat, c.lon, c.night, catalogue, unnamed[c.night] + 1)
        if key in keyed or key in removed:
            continue
        unnamed[c.night] += key.startswith("cell:")
        keyed[key] = (name, c)
    kept = list(keyed.items())[:MAX_ZONES]
    names = _unique([name for _, (name, _) in kept])
    zones = tuple(
        Candidate(key, name, c.lat, c.lon, c.main and not c.night, c.still_s, len(c.vehicles))
        for (key, (_, c)), name in zip(kept, names, strict=True)
    )
    seen = {z.key for z in zones}
    retire = tuple(
        sorted(k.key for k in known if k.override is None and k.key not in seen and now - k.last_seen > RETIRE_AFTER)
    )
    night = {e.vehicle: tuple((p.lat, p.lon) for p in e.places if p.mostly_nights)[:MAX_NIGHT_SPOTS] for e in evidence}
    return AutoPlan(zones, retire, night, len(clusters) - len(zones))


class AutoZoneSide(Protocol):
    async def sources(self, tenant: UUID) -> list[Source]: ...

    async def positions(self, imei: str, after: datetime, limit: int) -> list[Position]: ...

    async def catalogue(self) -> Catalogue | None: ...

    async def known(self, tenant: UUID) -> list[Known]: ...

    async def publish(self, tenant: UUID, plan: AutoPlan) -> Published: ...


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

    async def known(self, tenant: UUID) -> list[Known]:
        rows = await self.db.call("fleet.auto_zones_list", tenant)
        return [Known(r["auto_key"], r["override"], r["last_seen"]) for r in rows]

    async def publish(self, tenant: UUID, plan: AutoPlan) -> Published:
        zones, retire, night = plan.payload()
        r = await self.db.call_one("fleet.zone_set_auto_publish", tenant, _json(zones), retire, _json(night))
        return Published(r["zone_set_id"], r["version"], r["published"], r["zones"], r["main"], r["demoted"])


def _json(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), allow_nan=False)
