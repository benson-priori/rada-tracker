"""Learned places: each trip that closed by turning back or by a long stop is counted at its end point's grid cell,
named by the one rule in `rada.trips.naming` (ADR-0034 section 4).

Here that rule has only the geocoder to go on: there is no catalogue stop for a turn-back point and no neighbouring
zone to be near. A place it cannot name is counted unnamed and the screens show its coordinates, so this path never
invents "Place 1" either. A long stop that starts at night may be where the vehicle sleeps, so it is never sent to
the geocoder and is counted unnamed, as a night spot is never sent from the zones path. A known night spot is a zone,
where a trip ends by arriving, so it never reaches this path as a long stop."""

import asyncio
import logging
from datetime import datetime
from functools import partial
from typing import Any
from uuid import UUID

from rada.adapters.clock.port import Clock
from rada.adapters.geocoder.port import Geocoder, GeocoderError, cell_for
from rada.core.errors import Invalid, error_code
from rada.core.outbox import Event, Handler
from rada.fleet.jobs import FleetJobs
from rada.fleet.models import LearnedPlaceKind
from rada.trips.dwell import at_night
from rada.trips.events import TRIP_CLOSED, CloseReason
from rada.trips.naming import name_for

log = logging.getLogger("rada.worker.places")

CONSUMER = "worker.places"
NAME_TIMEOUT_S = 10.0
"""The most one name lookup may take, retries and the rate limit included; well inside the outbox's handler
timeout, so a slow provider never parks an event."""
QUIET_S = 60.0
"""After a failed lookup no name is asked for this long, so an outage costs one timeout a minute, not one an event."""
KINDS: dict[str, LearnedPlaceKind] = {CloseReason.TURNED_BACK: "turn", CloseReason.LONG_STOP: "stop"}


class PlaceLearner:
    """Handles `trips.trip_closed`. Other close reasons, and a close with no end point (a stale close), are passed
    over. A missing name never holds the stream: the visit is counted unnamed, and a later visit's name fills the
    place. A malformed event, or one the database refuses, fails as poison."""

    def __init__(
        self,
        fleet: FleetJobs,
        geocoder: Geocoder,
        clock: Clock,
        *,
        name_timeout: float = NAME_TIMEOUT_S,
        quiet: float = QUIET_S,
    ):
        if name_timeout <= 0 or quiet < 0:
            raise ValueError("place_learner_invalid")
        self.fleet = fleet
        self.geocoder = geocoder
        self.clock = clock
        self.name_timeout = name_timeout
        self.quiet = quiet
        self._quiet_until: float | None = None

    @property
    def handlers(self) -> dict[str, Handler]:
        return {TRIP_CLOSED: self.trip_closed}

    async def trip_closed(self, event: Event) -> None:
        p = event.payload
        kind = KINDS.get(p.get("reason"))
        end = p.get("end")
        if kind is None or end is None:
            return
        lat, lon = float(end["lat"]), float(end["lon"])
        at = instant(p["ended_at"])
        observe = partial(
            self.fleet.observe_place,
            tenant=UUID(p["tenant_id"]),
            vehicle=UUID(p["vehicle_id"]),
            trip=UUID(p["trip_id"]),
            kind=kind,
            cell=cell_for(lat, lon),
            lat=lat,
            lon=lon,
            at=at,
        )
        name = None if kind == "stop" and at_night(at) else await self._name(lat, lon)
        try:
            await observe(name=name)
        except Invalid as e:
            if name is None or e.code != "name_invalid":
                raise
            log.warning(
                "place name refused; counted unnamed", extra={"event": "places.name_refused", "event_id": event.id}
            )
            await observe(name=None)

    async def _name(self, lat: float, lon: float) -> str | None:
        if self._quiet_until is not None and self.clock.monotonic() < self._quiet_until:
            return None
        try:
            async with asyncio.timeout(self.name_timeout):
                place = await self.geocoder.reverse(lat, lon)
        except (GeocoderError, TimeoutError) as e:
            self._quiet_until = self.clock.monotonic() + self.quiet
            log.warning(
                "geocoder failed; places are counted unnamed for a while",
                extra={"event": "places.geocoder_failed", "code": error_code(e), "quiet_seconds": self.quiet},
            )
            return None
        self._quiet_until = None
        return name_for(place=place) or None


def instant(value: Any) -> datetime:
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError("ended_at_without_offset")
    return at
