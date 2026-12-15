from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_row_or_none, from_rows, jsonb
from rada.fleet.models import (
    DeviceLink,
    LearnedPlace,
    LearnedPlaceFilter,
    Paybill,
    PaymentTarget,
    StaffVehicle,
    StaffVehicleFilter,
    Till,
    Vehicle,
    VehicleField,
    VehicleFilter,
    VehiclePosition,
    VehicleStatus,
    Zone,
    ZoneRoute,
    ZoneSet,
)
from rada.fleet.status import StatusRow


class FleetStore:
    """The `rada_api` fleet procedures. The database decides every rule; this is the typed edge of it."""

    def __init__(self, db: Db):
        self.db = db

    async def vehicle_create(self, actor: UUID, tenant: UUID, plate: str, model: str | None = None) -> Vehicle:
        return from_row(Vehicle, await self.db.call_one("fleet.vehicle_create", actor, tenant, plate, model))

    async def vehicle_get(self, actor: UUID, tenant: UUID, vehicle: UUID) -> Vehicle:
        return from_row(Vehicle, await self.db.call_one("fleet.vehicle_get", actor, tenant, vehicle))

    async def vehicles_list(self, actor: UUID, tenant: UUID, filter: VehicleFilter | None = None) -> list[Vehicle]:
        rows = await self.db.call("fleet.vehicles_list", actor, tenant, jsonb(filter))
        return from_rows(Vehicle, rows)

    async def vehicles_count(self, actor: UUID, tenant: UUID, filter: VehicleFilter | None = None) -> int:
        """How many vehicles the filter reaches; its `limit` and `offset` make no difference."""
        return await self.db.call_value("fleet.vehicles_count", actor, tenant, jsonb(filter))

    async def vehicle_update(
        self,
        actor: UUID,
        tenant: UUID,
        vehicle: UUID,
        model: str | None = None,
        seats: int | None = None,
        clear: Sequence[VehicleField] = (),
    ) -> Vehicle:
        """A PATCH: None keeps a field, and only a field named in `clear` is emptied."""
        row = await self.db.call_one("fleet.vehicle_update", actor, tenant, vehicle, model, seats, list(clear))
        return from_row(Vehicle, row)

    async def vehicle_set_status(self, actor: UUID, tenant: UUID, vehicle: UUID, status: VehicleStatus) -> None:
        await self.db.call_value("fleet.vehicle_set_status", actor, tenant, vehicle, status)

    async def staff_vehicles_list(self, actor: UUID, filter: StaffVehicleFilter | None = None) -> list[StaffVehicle]:
        """One page of every fleet's vehicles, for the office. Staff only, and gated on `vehicle_reassign` in the
        database: it is the one vehicle read that crosses tenants."""
        rows = await self.db.call("fleet.staff_vehicles_list", actor, jsonb(filter))
        return from_rows(StaffVehicle, rows)

    async def staff_vehicles_count(self, actor: UUID, filter: StaffVehicleFilter | None = None) -> int:
        """How many vehicles the same filter reaches; its `limit` and `offset` make no difference."""
        return await self.db.call_value("fleet.staff_vehicles_count", actor, jsonb(filter))

    async def vehicle_reassign(self, actor: UUID, vehicle: UUID, to_tenant: UUID, reason: str) -> Vehicle:
        """A staff move of one vehicle to another fleet, and the vehicle as it stands there. No tenant is passed in:
        the vehicle names the fleet it is leaving. The database holds every rule - the permission, the destination's
        existence and state, the live trip that blocks the move, and what travels with the vehicle."""
        row = await self.db.call_one("fleet.vehicle_reassign", actor, vehicle, to_tenant, reason)
        return from_row(Vehicle, row)

    async def vehicle_set_payment_target(
        self,
        actor: UUID,
        tenant: UUID,
        vehicle: UUID,
        target: Till | Paybill,
        effective_from: datetime | None = None,
    ) -> PaymentTarget:
        row = await self.db.call_one(
            "fleet.vehicle_set_payment_target", actor, tenant, vehicle, *target.args(), effective_from
        )
        return from_row(PaymentTarget, row)

    async def payment_target_current(self, actor: UUID, tenant: UUID, vehicle: UUID) -> PaymentTarget | None:
        row = await self.db.call_one("fleet.payment_target_current", actor, tenant, vehicle)
        return from_row_or_none(PaymentTarget, row)

    async def payment_targets_list(self, actor: UUID, tenant: UUID, vehicle: UUID) -> list[PaymentTarget]:
        return from_rows(PaymentTarget, await self.db.call("fleet.payment_targets_list", actor, tenant, vehicle))

    async def vehicle_link_device(
        self, actor: UUID, tenant: UUID, vehicle: UUID, imei: str, effective_from: datetime | None = None
    ) -> DeviceLink:
        row = await self.db.call_one("fleet.vehicle_link_device", actor, tenant, vehicle, imei, effective_from)
        return from_row(DeviceLink, row)

    async def vehicle_unlink_device(self, actor: UUID, tenant: UUID, vehicle: UUID) -> bool:
        return bool(await self.db.call_value("fleet.vehicle_unlink_device", actor, tenant, vehicle))

    async def zone_set_create(self, actor: UUID, tenant: UUID) -> ZoneSet:
        return from_row(ZoneSet, await self.db.call_one("fleet.zone_set_create", actor, tenant))

    async def zone_upsert(
        self,
        actor: UUID,
        tenant: UUID,
        zone: UUID | None,
        name: str,
        lat: float,
        lon: float,
        radius_m: int,
        main: bool = False,
    ) -> Zone:
        row = await self.db.call_one(
            "fleet.zone_upsert", actor, tenant, zone, name, float(lat), float(lon), radius_m, main
        )
        return from_row(Zone, row)

    async def zone_delete(self, actor: UUID, tenant: UUID, zone: UUID) -> bool:
        return bool(await self.db.call_value("fleet.zone_delete", actor, tenant, zone))

    async def zone_set_publish(self, actor: UUID, tenant: UUID) -> ZoneSet:
        return from_row(ZoneSet, await self.db.call_one("fleet.zone_set_publish", actor, tenant))

    async def zone_publish_one(
        self, actor: UUID, tenant: UUID, name: str, lat: float, lon: float, radius_m: int, overnight: bool | None
    ) -> Zone:
        """Live at once, without the draft. `overnight` None lets the fleet's night parking answer."""
        row = await self.db.call_one(
            "fleet.zone_publish_one", actor, tenant, name, float(lat), float(lon), radius_m, overnight
        )
        return from_row(Zone, row)

    async def zone_names_set(self, actor: UUID, tenant: UUID, zone: UUID, name: str, aliases: Sequence[str]) -> Zone:
        row = await self.db.call_one("fleet.zone_names_set", actor, tenant, zone, name, list(aliases))
        return from_row(Zone, row)

    async def zone_set_current(self, actor: UUID, tenant: UUID, include_draft: bool = False) -> ZoneSet | None:
        row = await self.db.call_one("fleet.zone_set_current", actor, tenant, include_draft)
        return from_row_or_none(ZoneSet, row)

    async def zones_list(self, actor: UUID, tenant: UUID, zone_set: UUID | None = None) -> list[Zone]:
        return from_rows(Zone, await self.db.call("fleet.zones_list", actor, tenant, zone_set))

    async def zone_routes_list(self, actor: UUID, tenant: UUID, zone_set: UUID | None = None) -> list[ZoneRoute]:
        return from_rows(ZoneRoute, await self.db.call("fleet.zone_routes_list", actor, tenant, zone_set))

    async def latest_positions(self, actor: UUID, tenant: UUID) -> list[VehiclePosition]:
        return from_rows(VehiclePosition, await self.db.call("fleet.latest_positions", actor, tenant))

    async def vehicle_statuses(self, actor: UUID, tenant: UUID) -> list[StatusRow]:
        return from_rows(StatusRow, await self.db.call("fleet.vehicle_statuses", actor, tenant))

    async def learned_places_list(
        self, actor: UUID, tenant: UUID, filter: LearnedPlaceFilter | None = None
    ) -> list[LearnedPlace]:
        """Most visited first; candidates with 3 visits or more unless the filter says otherwise. A member with a
        vehicle scope gets an empty list."""
        rows = await self.db.call("fleet.learned_places_list", actor, tenant, jsonb(filter))
        return from_rows(LearnedPlace, rows)

    async def learned_place_rename(self, actor: UUID, tenant: UUID, place: UUID, name: str) -> LearnedPlace:
        row = await self.db.call_one("fleet.learned_place_rename", actor, tenant, place, name)
        return from_row(LearnedPlace, row)

    async def learned_place_dismiss(self, actor: UUID, tenant: UUID, place: UUID) -> LearnedPlace:
        return from_row(LearnedPlace, await self.db.call_one("fleet.learned_place_dismiss", actor, tenant, place))

    async def learned_place_promote(self, actor: UUID, tenant: UUID, place: UUID, radius_m: int = 100) -> Zone:
        """Adds the place to the draft zone set, unpublished, and returns the zone."""
        return from_row(Zone, await self.db.call_one("fleet.learned_place_promote", actor, tenant, place, radius_m))
