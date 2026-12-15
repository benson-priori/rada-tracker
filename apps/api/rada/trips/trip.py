import hashlib
import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from rada.core.geo import distance_m
from rada.trips.events import TRIP_CLOSED, CloseReason

MAX_VIA = 50
SLUG_MAX = 29
_NON_SLUG = re.compile(r"[^a-z0-9]+")


SEPARATOR = "--"
RESERVED = frozenset({"live", "stale", "turned-back", "long-stop", "gap", "outside"})
_HASH_LEN = 4


def slug_plain(name: str | None) -> str:
    return _NON_SLUG.sub("-", (name or "").lower()).strip("-")


def slug(name: str | None, fallback: str) -> str:
    """A zone's half of a route key: `[a-z0-9]` words joined by one hyphen, at most `SLUG_MAX` long. A name cut to
    fit, or one that reads as an engine word (`live`, `gap`), carries a short hash of its full slug, so two stages
    never share a key and a stage named "Gap" is not a gap close."""
    s = slug_plain(name)
    if not s:
        return fallback
    if len(s) <= SLUG_MAX and s not in RESERVED:
        return s
    tag = hashlib.blake2s(s.encode(), digest_size=_HASH_LEN // 2).hexdigest()
    return f"{s[: SLUG_MAX - _HASH_LEN - 1].strip('-')}-{tag}"


def route_key(start_zone: str | None, tail: str | None) -> str:
    """`<start>--<end or engine word>`: a slug never contains two hyphens in a row, so a key splits one way."""
    return f"{slug(start_zone, 'outside')}{SEPARATOR}{tail}"


def rekeyed(key: str, start_zone: str | None, end_zone: str | None) -> str:
    """The route key of the trip that had `key`, its ends now called `start_zone` and `end_zone`; one with no end zone
    keeps the engine word it closed on."""
    return route_key(start_zone, slug(end_zone, "outside") if end_zone else key.split(SEPARATOR, 1)[-1])


def iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="microseconds")


def parse_time(s: str) -> datetime:
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        raise ValueError("time_naive")
    return t


@dataclass(frozen=True, slots=True)
class Mark:
    time: datetime
    lat: float
    lon: float
    m: float
    distance_m: float
    stops: int
    max_speed: int
    via_len: int

    def to_state(self) -> dict[str, Any]:
        return {
            "time": iso(self.time),
            "lat": self.lat,
            "lon": self.lon,
            "m": self.m,
            "distance_m": self.distance_m,
            "stops": self.stops,
            "max_speed": self.max_speed,
            "via_len": self.via_len,
        }

    @classmethod
    def from_state(cls, s: dict[str, Any]) -> "Mark":
        return cls(
            parse_time(s["time"]),
            s["lat"],
            s["lon"],
            s["m"],
            s["distance_m"],
            s["stops"],
            s["max_speed"],
            s["via_len"],
        )


@dataclass(frozen=True, slots=True)
class Closed:
    trip: dict[str, Any]
    event: dict[str, Any]


@dataclass(slots=True)
class OpenTrip:
    started_at: datetime
    start_zone: str | None
    origin_lat: float
    origin_lon: float
    zone_set_version: int
    last_time: datetime
    far: Mark
    distance_m: float = 0.0
    max_speed: int = 0
    max_speed_since_far: int = 0
    stops: int = 0
    via: list[str] = field(default_factory=list)
    confirmed: bool = False

    @classmethod
    def depart(
        cls,
        at: datetime,
        start_zone: str | None,
        origin: tuple[float, float],
        here: tuple[float, float],
        zone_set_version: int,
    ) -> "OpenTrip":
        m = distance_m(origin[0], origin[1], here[0], here[1])
        far = Mark(at, here[0], here[1], m, 0.0, 0, 0, 1 if start_zone else 0)
        via = [start_zone] if start_zone else []
        return cls(at, start_zone, origin[0], origin[1], zone_set_version, at, far, via=via)

    def from_origin(self, lat: float, lon: float) -> float:
        return distance_m(self.origin_lat, self.origin_lon, lat, lon)

    def advance(self, at: datetime, lat: float, lon: float, speed: int, segment_m: float) -> None:
        self.distance_m += segment_m
        self.max_speed = max(self.max_speed, speed)
        self.max_speed_since_far = max(self.max_speed_since_far, speed)
        self.last_time = at
        m = self.from_origin(lat, lon)
        if m > self.far.m:
            self.far = Mark(at, lat, lon, m, self.distance_m, self.stops, self.max_speed, len(self.via))
            self.max_speed_since_far = 0

    def began_at(self, at: datetime, covered_m: float) -> None:
        """The run really began at `at` and had covered `covered_m` by the time this trip started reading it."""
        self.started_at = at
        self.distance_m += covered_m

    def confirm_if_travelled(self, min_trip_m: float) -> None:
        if self.distance_m >= min_trip_m and self.far.m >= min_trip_m / 2:
            self.confirmed = True

    def pass_zone(self, name: str) -> None:
        self.note_via(name)
        self.confirmed = True

    def note_via(self, name: str) -> None:
        """Records a terminus driven through without making the run a trip; a departure still has to go far enough."""
        if (not self.via or self.via[-1] != name) and len(self.via) < MAX_VIA:
            self.via.append(name)

    def count_stop(self) -> None:
        self.stops += 1

    def turned_back(self, lat: float, lon: float, turn_back_m: float) -> bool:
        return self.far.m - self.from_origin(lat, lon) >= turn_back_m

    def route_key(self, tail: str) -> str:
        return route_key(self.start_zone, tail)

    def live(self) -> dict[str, Any]:
        return self._payload("live", None, None, self.route_key("live"))

    def close(
        self,
        reason: CloseReason,
        ended_at: datetime,
        end_zone: str | None,
        end: tuple[float, float],
        terminus: bool,
        partial: bool = False,
        whole: bool = False,
    ) -> Closed:
        """`partial` is an arrival that failed its route's checks: it keeps the reason and is short. `whole` is a return
        to the origin long enough to be a run of its own: it keeps the reason and is done."""
        status = "done" if ((reason is CloseReason.ARRIVED and terminus) or whole) and not partial else "short"
        if reason is CloseReason.ARRIVED and not terminus:
            reason = CloseReason.SHORT_TURN
        if end_zone and (not self.via or self.via[-1] != end_zone):
            self.via.append(end_zone)
        tail = slug(end_zone, "outside") if end_zone else reason.value.replace("_", "-")
        trip = self._payload(status, ended_at, end_zone, self.route_key(tail)) | {"reason": reason.value}
        event = {
            "type": TRIP_CLOSED,
            "at": iso(ended_at),
            "payload": {
                "started_at": trip["started_at"],
                "ended_at": trip["ended_at"],
                "status": status,
                "reason": reason.value,
                "start_zone": self.start_zone,
                "end_zone": end_zone,
                "route_key": trip["route_key"],
                "distance_m": trip["distance_m"],
                "end": {"lat": end[0], "lon": end[1]},
            },
        }
        return Closed(trip, event)

    def at_far(self) -> "OpenTrip":
        """The trip as it stood when it got farthest from its origin."""
        far = self.far
        return replace(
            self,
            last_time=far.time,
            distance_m=far.distance_m,
            max_speed=far.max_speed,
            stops=far.stops,
            via=self.via[: far.via_len],
        )

    def split_at_far(self, here: tuple[float, float], at: datetime) -> tuple[Closed, "OpenTrip"]:
        far = self.far
        head = self.at_far()
        closed = head.close(CloseReason.TURNED_BACK, far.time, None, (far.lat, far.lon), False)
        back = OpenTrip.depart(far.time, None, (far.lat, far.lon), here, self.zone_set_version)
        back.last_time = at
        back.distance_m = self.distance_m - far.distance_m
        back.max_speed = self.max_speed_since_far
        back.stops = self.stops - far.stops
        back.via = self.via[far.via_len :]
        back.far = replace(
            back.far,
            time=at,
            distance_m=back.distance_m,
            stops=back.stops,
            max_speed=back.max_speed,
            via_len=len(back.via),
        )
        back.confirmed = True
        return closed, back

    def _payload(self, status: str, ended_at: datetime | None, end_zone: str | None, route_key: str) -> dict[str, Any]:
        until = ended_at or self.last_time
        return {
            "started_at": iso(self.started_at),
            "ended_at": iso(ended_at) if ended_at else None,
            "status": status,
            "start_zone": self.start_zone,
            "end_zone": end_zone,
            "via": list(self.via),
            "far_point": {"lat": self.far.lat, "lon": self.far.lon, "m": round(self.far.m)},
            "distance_m": round(self.distance_m),
            "duration_s": int((until - self.started_at).total_seconds()),
            "max_speed": self.max_speed,
            "stops": self.stops,
            "route_key": route_key,
            "zone_set_version": self.zone_set_version,
        }

    def to_state(self) -> dict[str, Any]:
        return {
            "started_at": iso(self.started_at),
            "start_zone": self.start_zone,
            "origin": [self.origin_lat, self.origin_lon],
            "zone_set_version": self.zone_set_version,
            "last_time": iso(self.last_time),
            "far": self.far.to_state(),
            "distance_m": self.distance_m,
            "max_speed": self.max_speed,
            "max_speed_since_far": self.max_speed_since_far,
            "stops": self.stops,
            "via": list(self.via),
            "confirmed": self.confirmed,
        }

    @classmethod
    def from_state(cls, s: dict[str, Any]) -> "OpenTrip":
        return cls(
            started_at=parse_time(s["started_at"]),
            start_zone=s["start_zone"],
            origin_lat=s["origin"][0],
            origin_lon=s["origin"][1],
            zone_set_version=s["zone_set_version"],
            last_time=parse_time(s["last_time"]),
            far=Mark.from_state(s["far"]),
            distance_m=s["distance_m"],
            max_speed=s["max_speed"],
            max_speed_since_far=s["max_speed_since_far"],
            stops=s["stops"],
            via=list(s["via"]),
            confirmed=s["confirmed"],
        )
