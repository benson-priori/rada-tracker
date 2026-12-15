import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

from rada.core.geo import Disc, distance_m, on_earth
from rada.trips.routes import Route


class ZoneKind(StrEnum):
    """What a zone is for. A terminus or stage is where a trip starts and ends; a night spot is where a vehicle
    sleeps; a garage, car wash or fuel stop is a service place, and a run to one is noise, never a trip."""

    TERMINUS = "terminus"
    STAGE = "stage"
    NIGHT = "night"
    GARAGE = "garage"
    CAR_WASH = "car_wash"
    FUEL = "fuel"


SERVICE_KINDS = frozenset({ZoneKind.GARAGE, ZoneKind.CAR_WASH, ZoneKind.FUEL})
"""The kinds a visit to which is a noise run of that kind, not a trip."""


@dataclass(frozen=True, slots=True)
class Zone:
    name: str
    lat: float
    lon: float
    radius_m: int
    main: bool
    kind: str = ""
    """Left empty by a caller that does not know it yet: `main` then says terminus, and anything else is a stage."""
    aliases: tuple[str, ...] = field(default=(), compare=False)
    """Its other names. They are not compared: a place that gains one is the same place."""
    disc: Disc = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.name or not on_earth(self.lat, self.lon) or self.radius_m <= 0:
            raise ValueError("zone_invalid")
        kind = self.kind or (ZoneKind.TERMINUS if self.main else ZoneKind.STAGE)
        object.__setattr__(self, "kind", ZoneKind(kind).value)
        object.__setattr__(self, "disc", Disc.around(self.lat, self.lon, self.radius_m))

    @property
    def service(self) -> bool:
        return self.kind in SERVICE_KINDS

    def gap_to(self, other: "Zone") -> float:
        """How far this circle's edge is from `other`'s; below 0 when they overlap."""
        return distance_m(self.lat, self.lon, other.lat, other.lon) - self.radius_m - other.radius_m


@dataclass(frozen=True, slots=True)
class ZoneGroup:
    """Termini a few hundred metres apart that a vehicle drives round as one place, such as a town's stages: each
    within the link of another's edge. Its ground is every member's circle grown by `reach_m`, half the link, so the
    grown edges of two linked members meet."""

    zones: tuple[Zone, ...]
    reach_m: float
    discs: tuple[Disc, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        discs = tuple(Disc.around(z.lat, z.lon, z.radius_m + self.reach_m) for z in self.zones)
        object.__setattr__(self, "discs", discs)

    @property
    def names(self) -> frozenset[str]:
        return frozenset(z.name for z in self.zones)

    def holds(self, lat: float, lon: float) -> bool:
        return any(d.holds(lat, lon) for d in self.discs)


@dataclass(frozen=True, slots=True)
class ZoneSet:
    version: int
    zones: tuple[Zone, ...]
    routes: tuple[Route, ...] = ()
    unlearned: frozenset[str] = frozenset()
    """Termini laid over the set that were none of its own: its routes were learned from trips that could never end
    there, so they never judge an arrival at one."""

    @classmethod
    def empty(cls) -> "ZoneSet":
        return cls(0, ())

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "ZoneSet":
        """A set as `fleet.zone_set_for_engine` reads it, whichever way the driver hands back its JSON."""
        zones, routes = (json.loads(row[k]) if isinstance(row[k], str) else row[k] for k in ("zones", "routes"))
        return cls.from_engine_row(row["version"], zones, routes)

    @classmethod
    def from_engine_row(
        cls, version: int, zones: Iterable[Mapping[str, object]], routes: Iterable[Mapping[str, Any]] = ()
    ) -> "ZoneSet":
        rows = tuple(zones)
        names = {str(z["id"]): str(z["name"]) for z in rows if "id" in z}
        return cls(
            version,
            tuple(
                Zone(
                    str(z["name"]),
                    float(z["lat"]),
                    float(z["lon"]),
                    int(z["radius_m"]),
                    bool(z["main"]),
                    str(z.get("kind") or ""),
                    tuple(map(str, z.get("aliases") or ())),
                )
                for z in rows
            ),
            tuple(Route.from_engine(r, names) for r in routes),
        )

    def with_termini(self, termini: Iterable[Zone]) -> "ZoneSet":
        """This set with `termini` as its termini besides its own: a zone of the same name is replaced, any other is
        added, and each is main. One that was not a terminus of this set is unlearned. The version stays, so the
        result is a view for a replay, never a set to save."""
        added = {z.name: replace(z, main=True) for z in termini}
        if not added:
            return self
        own = {z.name for z in self.zones if self.is_terminus(z.name)}
        kept = tuple(z for z in self.zones if z.name not in added)
        return replace(self, zones=kept + tuple(added.values()), unlearned=self.unlearned | (added.keys() - own))

    def called_now(self, name: str, lat: float, lon: float) -> str:
        """What the zone that was called `name`, its centre at the point, is called in this set: `name` while a zone has
        it, else the one zone that keeps it as an other name, else the zone that stands at that centre, else `name`."""
        if any(z.name == name for z in self.zones):
            return name
        listed = [z.name for z in self.zones if name in z.aliases]
        if len(listed) == 1:
            return listed[0]
        here = self.locate(lat, lon)
        return here.name if here else name

    def routes_from(self, origin: str | None) -> tuple[Route, ...]:
        return tuple(r for r in self.routes if r.origin == origin)

    def straight(self, routes: Iterable[Route], span_ratio: float) -> tuple[Route, ...]:
        """The routes among `routes` that do not wind beyond `span_ratio` times the line between the centres of their
        ends; a route with an end this set no longer has is kept, as nothing measures it."""
        at = {z.name: z for z in self.zones}

        def winds(r: Route) -> bool:
            a, b = at.get(r.origin), at.get(r.destination)
            return bool(a and b) and r.winds(distance_m(a.lat, a.lon, b.lat, b.lon), span_ratio)

        return tuple(r for r in routes if span_ratio <= 0 or not winds(r))

    def routes_judge(self, name: str) -> bool:
        """Whether the routes can judge an arrival at terminus `name`: not when it is unlearned."""
        return name not in self.unlearned

    def locate(self, lat: float, lon: float) -> Zone | None:
        """Nearest centre; a tie goes to the smaller zone, then the name, as in `fleet.zone_at`. A zone whose disc
        refuses the point by its latitude or longitude alone is not measured, so a position costs one measure per
        zone near it, not per zone of the set."""
        best: tuple[float, int, str, Zone] | None = None
        for zone in self.zones:
            d = zone.disc.reach(lat, lon)
            if d is not None and (best is None or (d, zone.radius_m, zone.name) < best[:3]):
                best = (d, zone.radius_m, zone.name, zone)
        return best[3] if best else None

    def terminus_near(self, lat: float, lon: float, within_m: float, besides: str | None) -> Zone | None:
        """The terminus other than `besides` whose centre is nearest the point and within `within_m` of it, when the
        point lies outside every terminus; none when one holds it, since entering a terminus is judged on its own."""
        near = sorted(
            (distance_m(lat, lon, z.lat, z.lon), z.name, z)
            for z in self.zones
            if self.is_terminus(z.name) and not z.service
        )
        if any(d <= z.radius_m for d, _, z in near):
            return None
        return next((z for d, _, z in near if z.name != besides and d <= within_m), None)

    def kind_of(self, name: str | None) -> str:
        """The kind of the zone called `name`, or empty when the set has no such zone: a zone can leave the set
        between the departure that named it and the arrival that asks."""
        return next((z.kind for z in self.zones if z.name == name), "")

    def serves(self, name: str | None) -> bool:
        return self.kind_of(name) in SERVICE_KINDS

    def is_terminus(self, name: str) -> bool:
        has_main = any(z.main for z in self.zones)
        return not has_main or any(z.main and z.name == name for z in self.zones)

    def groups(self, link_m: float) -> tuple[ZoneGroup, ...]:
        """The termini chained by circles within `link_m` of one another's edge, in groups of two or more; none when
        `link_m` is 0. A service place is never in one: a run to it is noise, not a trip into town."""
        if link_m <= 0:
            return ()
        left = [z for z in self.zones if self.is_terminus(z.name) and not z.service]
        found: list[ZoneGroup] = []
        while left:
            members = [left.pop(0)]
            for zone in members:
                linked = [z for z in left if zone.gap_to(z) <= link_m]
                members += linked
                left = [z for z in left if z not in linked]
            if len(members) > 1:
                found.append(ZoneGroup(tuple(members), link_m / 2))
        return tuple(found)
