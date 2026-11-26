from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

StatusKind = Literal["live", "stopped", "offline", "unknown"]
UnknownReason = Literal["no_tracker", "never_reported", "unverified"]
KINDS: tuple[StatusKind, ...] = ("live", "stopped", "offline", "unknown")


@dataclass(frozen=True, slots=True)
class StatusRow:
    vehicle_id: UUID
    plate: str
    imei: str | None
    time: datetime | None
    lat: float | None
    lon: float | None
    angle: int | None
    speed: int | None
    stale: bool
    quarantined: bool
    moving: bool
    since: datetime | None
    place_name: str | None


@dataclass(frozen=True, slots=True)
class Spot:
    lat: float
    lon: float
    heading: int | None
    speed_kmh: int | None
    time: datetime


@dataclass(frozen=True, slots=True)
class VehicleStatus:
    vehicle_id: UUID
    plate: str
    status: StatusKind
    unknown_reason: UnknownReason | None
    position: Spot | None
    since: datetime | None
    place_name: str | None


@dataclass(frozen=True, slots=True)
class FleetStatus:
    items: tuple[VehicleStatus, ...]
    counts: dict[StatusKind, int]


def status_of(row: StatusRow) -> VehicleStatus:
    reason = _unknown_reason(row)
    if reason is not None:
        return VehicleStatus(row.vehicle_id, row.plate, "unknown", reason, None, None, None)
    kind: StatusKind = "offline" if row.stale else "live" if row.moving else "stopped"
    return VehicleStatus(row.vehicle_id, row.plate, kind, None, _spot(row), row.since, row.place_name)


def fleet_status(rows: Sequence[StatusRow]) -> FleetStatus:
    items = tuple(status_of(r) for r in rows)
    seen = Counter(i.status for i in items)
    return FleetStatus(items, {k: seen[k] for k in KINDS})


def _unknown_reason(row: StatusRow) -> UnknownReason | None:
    if row.imei is None:
        return "no_tracker"
    if row.time is None or row.lat is None or row.lon is None:
        return "never_reported"
    if row.quarantined:
        return "unverified"
    return None


def _spot(row: StatusRow) -> Spot:
    assert row.time is not None and row.lat is not None and row.lon is not None
    heading = row.angle if row.angle is not None and 0 <= row.angle <= 360 else None
    speed = row.speed if row.speed is not None and row.speed >= 0 else None
    return Spot(row.lat, row.lon, heading, speed, row.time)
