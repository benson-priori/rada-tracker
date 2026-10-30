"""Response shapes of the live map. Each is an allowlist over the procedure's row: `fleet_view` alone reads them, so
a live trip leaves out the money it carries (expected and taken) along with the engine's internals."""

from datetime import datetime
from uuid import UUID

from pydantic import Field

from rada.api.security.models import ResponseModel
from rada.fleet.models import VehiclePosition
from rada.trips.models import Trip


class PositionOut(ResponseModel):
    """The position fields are null for a vehicle with no tracker or one that has never reported. The four flags are
    the database's, so every client draws the same picture."""

    vehicle_id: UUID
    plate: str
    imei: str | None
    time: datetime | None = Field(description="When the tracker took the fix.")
    received_at: datetime | None
    lat: float | None
    lon: float | None
    angle: int | None = Field(description="Heading in degrees, 0 is north.")
    speed: int | None = Field(description="km/h.")
    ignition: bool | None
    online: bool = Field(description="The tracker holds a connection to us now.")
    stale: bool = Field(description="Silent for longer than its model reports.")
    quarantined: bool = Field(description="Failed SIM attestation: draw the position as unverified, never as fact.")
    moving: bool = Field(description="Never true for a stale position.")
    zone_name: str | None = Field(description="The published zone the vehicle is in.")

    @classmethod
    def of(cls, p: VehiclePosition) -> "PositionOut":
        return cls(
            vehicle_id=p.vehicle_id,
            plate=p.plate,
            imei=p.imei,
            time=p.time,
            received_at=p.received_at,
            lat=p.lat,
            lon=p.lon,
            angle=p.angle,
            speed=p.speed,
            ignition=None if p.ignition is None else p.ignition == 1,
            online=p.online,
            stale=p.stale,
            quarantined=p.quarantined,
            moving=p.moving,
            zone_name=p.zone_name,
        )


class PositionsOut(ResponseModel):
    """Every active vehicle the member may see, by plate."""

    items: list[PositionOut]


class LiveTripOut(ResponseModel):
    id: UUID
    vehicle_id: UUID
    plate: str
    started_at: datetime
    start_zone: str | None
    via: list[str] = Field(description="The zones passed so far, the start first.")
    distance_m: int | None
    duration_s: int | None
    max_speed: int | None = Field(description="km/h.")
    stops: int | None

    @classmethod
    def of(cls, t: Trip) -> "LiveTripOut":
        return cls(
            id=t.id,
            vehicle_id=t.vehicle_id,
            plate=t.plate,
            started_at=t.started_at,
            start_zone=t.start_zone,
            via=t.via or [],
            distance_m=t.distance_m,
            duration_s=t.duration_s,
            max_speed=t.max_speed,
            stops=t.stops,
        )


class LiveTripsOut(ResponseModel):
    """The trips under way, at most one a vehicle, the earliest start first."""

    items: list[LiveTripOut]


class MapOut(ResponseModel):
    style_url: str = Field(description="A MapLibre style; it carries no key.")
