"""The stage catalogue: public bus stages and the ordered route variants through them, such as the Digital Matatus
2019 feed bundled in `data/`. Automatic zones take their names from it and tell a route's ends from its middle. The
limits are the old dashboard loader's; the database checks them again on load."""

import json
import math
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from rada.core.db import Db
from rada.core.geo import distance_m
from rada.core.records import from_rows

BUNDLED = Path(__file__).with_name("data") / "stages.nairobi.json"
BUNDLED_KEY = "digital-matatus-2019"
MAX_BYTES = 4 * 1024 * 1024
MAX_STAGES = 6000
MAX_ROUTES = 1000
MAX_REFERENCES = 100_000
MAX_ROUTE_STAGES = 300
RADIUS_M = (15, 150)
CELL_DEG = 0.002
ID = re.compile(r"[!-~]{1,40}")
KEY = re.compile(r"[a-z0-9-]{1,40}")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class CatalogueInvalid(ValueError):
    def __init__(self, hint: str, detail: str):
        super().__init__(f"{hint}: {detail}")
        self.hint = hint


def _text(value: object, what: str, maximum: int = 200, hint: str = "stages_invalid") -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
        raise CatalogueInvalid(hint, f"{what} must be 1 to {maximum} characters")
    if any(unicodedata.category(c).startswith("C") for c in value):
        raise CatalogueInvalid(hint, f"{what} holds a control character")
    return value.strip()


def _date(value: object) -> str | None:
    """The database stores a full date or none, so a year alone, such as the 2019 feed's, is sent as none."""
    if not isinstance(value, str) or not DATE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _id(value: object, what: str, hint: str) -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise CatalogueInvalid(hint, f"{what} must be 1 to 40 printable ASCII characters with no space")
    return value


def _optional(value: object, what: str, maximum: int) -> str | None:
    if value in (None, ""):
        return None
    try:
        return _text(value, what, maximum)
    except CatalogueInvalid as e:
        raise CatalogueInvalid("routes_invalid", str(e)) from None


@dataclass(frozen=True, slots=True)
class Stage:
    id: str
    name: str
    lat: float
    lon: float
    radius_m: int


@dataclass(frozen=True, slots=True)
class Route:
    id: str
    name: str
    stages: tuple[str, ...]
    short_name: str | None = None
    direction_id: int | None = None
    headsign: str | None = None

    @property
    def ends(self) -> tuple[str, str]:
        return self.stages[0], self.stages[-1]


@dataclass(frozen=True)
class Catalogue:
    key: str
    stages: Mapping[str, Stage]
    routes: tuple[Route, ...]
    meta: Mapping[str, Any] = field(default_factory=dict)
    dropped: tuple[str, ...] = field(default=(), compare=False)
    _cells: Mapping[tuple[int, int], tuple[Stage, ...]] = field(init=False, repr=False, compare=False)
    _ends: frozenset[str] = field(init=False, repr=False, compare=False)
    _through: Mapping[str, tuple[int, ...]] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        cells: dict[tuple[int, int], list[Stage]] = defaultdict(list)
        for s in self.stages.values():
            cells[self._cell(s.lat, s.lon)].append(s)
        through: dict[str, list[int]] = defaultdict(list)
        for i, r in enumerate(self.routes):
            for sid in dict.fromkeys(r.stages):
                through[sid].append(i)
        object.__setattr__(self, "_cells", {k: tuple(v) for k, v in cells.items()})
        object.__setattr__(self, "_ends", frozenset(e for r in self.routes for e in r.ends))
        object.__setattr__(self, "_through", {k: tuple(v) for k, v in through.items()})

    @staticmethod
    def _cell(lat: float, lon: float) -> tuple[int, int]:
        return math.floor(lat / CELL_DEG), math.floor(lon / CELL_DEG)

    def near(self, lat: float, lon: float, within_m: float) -> list[tuple[float, Stage]]:
        """Every stage within `within_m` of the point, nearest first; a tie goes to the id."""
        cell_m = CELL_DEG * 110_000
        ry = math.ceil(within_m / cell_m)
        rx = math.ceil(within_m / (cell_m * max(math.cos(math.radians(lat)), 0.01)))
        cy, cx = self._cell(lat, lon)
        found = [
            (d, s)
            for dy in range(-ry, ry + 1)
            for dx in range(-rx, rx + 1)
            for s in self._cells.get((cy + dy, cx + dx), ())
            if (d := distance_m(lat, lon, s.lat, s.lon)) <= within_m
        ]
        return sorted(found, key=lambda f: (f[0], f[1].id))

    def nearest(self, lat: float, lon: float, within_m: float) -> Stage | None:
        found = self.near(lat, lon, within_m)
        return found[0][1] if found else None

    def is_end(self, stage_id: str) -> bool:
        return stage_id in self._ends

    def routes_through(self, stage_ids: Iterable[str]) -> list[Route]:
        return [self.routes[i] for i in sorted({i for sid in stage_ids for i in self._through.get(sid, ())})]

    def payload(self) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        """`p_meta`, `p_stages` and `p_routes` for `fleet.stage_catalogue_load`."""
        stages = [
            {"id": s.id, "name": s.name, "lat": s.lat, "lon": s.lon, "radius_m": s.radius_m}
            for s in self.stages.values()
        ]
        routes = [
            {
                "id": r.id,
                "name": r.name,
                "short_name": r.short_name,
                "direction_id": r.direction_id,
                "headsign": r.headsign,
                "stages": list(r.stages),
            }
            for r in self.routes
        ]
        return dict(self.meta), stages, routes

    @classmethod
    def from_rows(
        cls, key: str, stops: Iterable[Mapping[str, Any]], routes: Iterable[Mapping[str, Any]]
    ) -> "Catalogue":
        """From `fleet.stage_stops_list` and `fleet.stage_routes_list`, which return active rows only."""
        by_id = {
            str(r["stop_id"]): Stage(
                str(r["stop_id"]), str(r["name"]), float(r["lat"]), float(r["lon"]), int(r["radius_m"])
            )
            for r in stops
        }
        return cls(
            key,
            by_id,
            tuple(
                Route(
                    str(r["route_id"]),
                    str(r["name"]),
                    tuple(s for s in r["stops"] if s in by_id),
                    r.get("short_name"),
                    r.get("direction_id"),
                    r.get("headsign"),
                )
                for r in routes
                if sum(1 for s in r["stops"] if s in by_id) >= 2
            ),
        )

    @classmethod
    def read(cls, path: Path, key: str) -> "Catalogue":
        if path.stat().st_size > MAX_BYTES:
            raise CatalogueInvalid("catalogue_invalid", f"the file is over {MAX_BYTES} bytes")
        return cls.parse(json.loads(path.read_text(encoding="utf-8")), key)

    @classmethod
    def parse(cls, doc: Mapping[str, Any], key: str) -> "Catalogue":
        """Validates a stages.nairobi.json-shaped document, schema 1, and keeps its licence and attribution."""
        if not KEY.fullmatch(key):
            raise CatalogueInvalid("catalogue_invalid", "the key is not 1 to 40 lowercase letters, digits or hyphens")
        if (
            doc.get("schema_version") != 1
            or not isinstance(doc.get("stages"), list)
            or not isinstance(doc.get("routes"), list)
        ):
            raise CatalogueInvalid("catalogue_invalid", "not a schema 1 catalogue with stages and routes")
        licence, attribution = doc.get("license"), doc.get("attribution")
        if not isinstance(licence, str) or not licence or not isinstance(attribution, str) or not attribution:
            raise CatalogueInvalid("catalogue_invalid", "the licence and the attribution are required")
        raw_stages, raw_routes = doc["stages"], doc["routes"]
        if not 1 <= len(raw_stages) <= MAX_STAGES or len(raw_routes) > MAX_ROUTES:
            raise CatalogueInvalid("catalogue_invalid", f"at most {MAX_STAGES} stages and {MAX_ROUTES} routes")
        stages: dict[str, Stage] = {}
        for s in raw_stages:
            sid = _id(s.get("id"), "a stage id", "stages_invalid")
            lat, lon, radius = s.get("lat"), s.get("lon"), s.get("radius_m")
            if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (lat, lon, radius)):
                raise CatalogueInvalid("stages_invalid", f"stage {sid} needs a numeric lat, lon and radius")
            if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
                raise CatalogueInvalid("stages_invalid", f"stage {sid} is not a place")
            if not RADIUS_M[0] <= radius <= RADIUS_M[1] or sid in stages:
                raise CatalogueInvalid("stages_invalid", f"stage {sid} is repeated or its radius is out of range")
            stages[sid] = Stage(sid, _text(s.get("name"), f"stage {sid}'s name"), float(lat), float(lon), int(radius))
        routes, ids, refs, blank_directions = [], set(), 0, 0
        for r in raw_routes:
            try:
                rid = _id(r.get("id"), "a route id", "routes_invalid")
                name = _text(r.get("name"), f"route {rid}'s name")
            except CatalogueInvalid as e:
                raise CatalogueInvalid("routes_invalid", str(e)) from None
            seq = r.get("stages")
            if (
                rid in ids
                or not isinstance(seq, list)
                or not 2 <= len(seq) <= MAX_ROUTE_STAGES
                or any(sid not in stages for sid in seq)
            ):
                raise CatalogueInvalid(
                    "routes_invalid", f"route {rid} is repeated, names an unknown stage or has over 300 stages"
                )
            refs += len(seq)
            ids.add(rid)
            direction = r.get("direction_id")
            kept = direction if type(direction) is int and direction in (0, 1) else None
            blank_directions += direction is not None and kept is None
            routes.append(
                Route(
                    rid,
                    name,
                    tuple(seq),
                    _optional(r.get("short_name"), f"route {rid}'s short name", 40),
                    kept,
                    _optional(r.get("headsign"), f"route {rid}'s headsign", 200),
                )
            )
        if refs > MAX_REFERENCES:
            raise CatalogueInvalid("routes_invalid", f"over {MAX_REFERENCES} stage references")
        source_url = doc.get("source_url")
        meta = {
            "title": _text(doc.get("source") or key, "the source", 120, "catalogue_invalid"),
            "licence": _text(licence, "the licence", 40, "catalogue_invalid"),
            "attribution": _text(attribution, "the attribution", 500, "catalogue_invalid"),
            "source_url": None
            if source_url in (None, "")
            else _text(source_url, "the source url", 300, "catalogue_invalid"),
            "data_date": _date(doc.get("data_date")),
            "active": True,
        }
        dropped = []
        if doc.get("data_date") not in (None, "") and meta["data_date"] is None:
            dropped.append(f"data_date {doc['data_date']!r:.40} is not a whole YYYY-MM-DD date, so it is stored blank")
        if blank_directions:
            whose = "1 route's" if blank_directions == 1 else f"{blank_directions} routes'"
            dropped.append(f"{whose} direction_id is not 0 or 1, so it is stored blank")
        return cls(key, stages, tuple(routes), meta, tuple(dropped))


@dataclass(frozen=True, slots=True)
class Loaded:
    stages: int
    routes: int
    retired: int


@dataclass(frozen=True, slots=True)
class StoredCatalogue:
    key: str
    title: str
    licence: str
    attribution: str
    source_url: str
    data_date: date | None
    active: bool
    updated_at: datetime


class PgCatalogues:
    """Staff's side: stores a catalogue as the actor, who needs `stage_catalogue`. A load upserts by id and retires
    the stages and routes the file no longer holds; loading them again restores them."""

    def __init__(self, db: Db, actor: UUID):
        self.db, self.actor = db, actor

    async def load(self, catalogue: Catalogue) -> Loaded:
        meta, stages, routes = (_json(part) for part in catalogue.payload())
        r = await self.db.call_one("fleet.stage_catalogue_load", self.actor, catalogue.key, meta, stages, routes)
        return Loaded(r["stages"], r["routes"], r["retired"])

    async def catalogues(self) -> list[StoredCatalogue]:
        """Every stored catalogue, active first, newest load first."""
        return from_rows(StoredCatalogue, await self.db.call("fleet.stage_catalogues_list"))


def _json(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), allow_nan=False)
