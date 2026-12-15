from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

VehicleStatus = Literal["active", "sold", "retired"]
VehicleField = Literal["model", "seats"]
"""The fields `fleet.vehicle_update` can empty."""
LearnedPlaceKind = Literal["turn", "stop"]
LearnedPlaceStatus = Literal["candidate", "dismissed", "promoted"]


@dataclass(frozen=True, slots=True)
class Vehicle:
    id: UUID
    tenant_id: UUID
    plate: str
    model: str | None
    seats: int | None
    status: str
    current_imei: str | None
    device_since: datetime | None
    payment_target_kind: str | None
    payment_target_ref: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PaymentTarget:
    id: UUID
    vehicle_id: UUID
    kind: str
    till: str | None
    paybill: str | None
    account_ref: str | None
    effective_from: datetime
    effective_to: datetime | None
    set_by: UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class DeviceLink:
    id: UUID
    vehicle_id: UUID
    imei: str
    effective_from: datetime
    effective_to: datetime | None
    linked_by: UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ZoneSet:
    id: UUID
    tenant_id: UUID
    version: int | None
    status: str
    zones: int
    published_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Zone:
    id: UUID
    zone_set_id: UUID
    name: str
    lat: float
    lon: float
    radius_m: int
    main: bool
    aliases: list[str]


@dataclass(frozen=True, slots=True)
class ZoneRoute:
    id: UUID
    origin_zone: UUID
    destination_zone: UUID
    checkpoints: list[dict[str, float]]


@dataclass(frozen=True, slots=True)
class VehiclePosition:
    vehicle_id: UUID
    plate: str
    imei: str | None
    time: datetime | None
    received_at: datetime | None
    lat: float | None
    lon: float | None
    angle: int | None
    speed: int | None
    ignition: int | None
    online: bool | None
    stale: bool | None
    quarantined: bool | None
    moving: bool | None
    zone_name: str | None


@dataclass(frozen=True, slots=True)
class VehicleRef:
    vehicle_id: UUID
    tenant_id: UUID
    plate: str


@dataclass(frozen=True, slots=True)
class EngineZones:
    zone_set_id: UUID
    version: int
    zones: list[dict[str, Any]]
    routes: list[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class Till:
    number: str

    def args(self) -> tuple[str, str | None, str | None, str | None]:
        return "till", self.number, None, None


@dataclass(frozen=True, slots=True)
class Paybill:
    number: str
    account_ref: str

    def args(self) -> tuple[str, str | None, str | None, str | None]:
        return "paybill", None, self.number, self.account_ref


@dataclass(frozen=True, slots=True)
class VehicleFilter:
    status: VehicleStatus | None = None
    q: str | None = None
    with_device: bool | None = None
    limit: int | None = None
    offset: int | None = None


@dataclass(frozen=True, slots=True)
class StaffVehicleFilter:
    """The office's filter across fleets. No tenant: the list is every fleet's, and `q` searches the plate and the
    fleet's name together, which is what someone looking for a vehicle whose fleet is wrong has to hand."""

    status: VehicleStatus | None = None
    q: str | None = None
    limit: int | None = None
    offset: int | None = None


@dataclass(frozen=True, slots=True)
class StaffVehicle:
    """A vehicle as the office sees it: the fleet's name beside it, because a list across fleets is unreadable
    without it."""

    id: UUID
    tenant_id: UUID
    tenant_name: str
    plate: str
    model: str | None
    seats: int | None
    status: str
    current_imei: str | None
    device_since: datetime | None
    payment_target_kind: str | None
    payment_target_ref: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class LearnedPlace:
    id: UUID
    tenant_id: UUID
    kind: LearnedPlaceKind
    name: str | None
    name_source: Literal["geocoder", "owner"] | None
    lat: float
    lon: float
    visits: int
    visits_7d: int
    first_seen: datetime
    last_seen: datetime
    status: LearnedPlaceStatus
    zone_id: UUID | None
    inside_zone: str | None


@dataclass(frozen=True, slots=True)
class LearnedPlaceFilter:
    status: LearnedPlaceStatus | None = None
    kind: LearnedPlaceKind | None = None
    min_visits: int | None = None
    limit: int | None = None


@dataclass(frozen=True, slots=True)
class Observed:
    place_id: UUID
    is_new: bool
    visits: int


@dataclass(frozen=True, slots=True)
class LearningTenant:
    tenant_id: UUID
    zone_set_version: int


@dataclass(frozen=True, slots=True)
class RoutesPublished:
    zone_set_id: UUID
    version: int
    published: bool
    routes: int
    requeued: int
