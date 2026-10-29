from datetime import datetime
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_row_or_none
from rada.fleet.models import EngineZones, VehicleRef


class FleetLookups:
    """The `rada_worker` fleet reads: machine path, no actor, effective-dated answers."""

    def __init__(self, db: Db):
        self.db = db

    async def vehicle_for_imei(self, imei: str, at: datetime | None = None) -> VehicleRef | None:
        return from_row_or_none(VehicleRef, await self.db.call_one("fleet.vehicle_for_imei", imei, at))

    async def vehicle_by_payment_target(
        self, shortcode: str, account_ref: str | None = None, at: datetime | None = None
    ) -> VehicleRef | None:
        row = await self.db.call_one("fleet.vehicle_by_payment_target", shortcode, account_ref, at)
        return from_row_or_none(VehicleRef, row)

    async def zone_set_for_engine(self, tenant: UUID) -> EngineZones | None:
        row = await self.db.call_one("fleet.zone_set_for_engine", tenant)
        return None if row is None else from_row(EngineZones, row)
