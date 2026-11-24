"""Rada's side of the legacy import, through the legacy procedures. Each call runs as the super `--actor` names: the
procedures check the `legacy_import` permission and write one audit row per call."""

import json
from datetime import date, datetime
from uuid import UUID

from rada.core.db import Db
from rada.ops.legacy import InRada


class PgLegacy:
    def __init__(self, db: Db, actor: UUID):
        self.db, self.actor = db, actor

    async def seam(self, imei: str) -> datetime | None:
        return await self.db.call_value("telemetry.legacy_seam", self.actor, imei)

    async def import_batch(self, imei: str, records: list[dict[str, object]]) -> tuple[int, int, int]:
        row = await self.db.call_one("telemetry.legacy_import_batch", self.actor, imei, json.dumps(records))
        return row["inserted"], row["duplicates"], row["rejected"]

    async def day_counts(self, imei: str) -> dict[date, InRada]:
        rows = await self.db.call("telemetry.legacy_day_counts", self.actor, imei)
        return {r["day"]: InRada(r["legacy"], r["native"]) for r in rows}

    async def backdate_link(
        self, vehicle: UUID, imei: str, start: datetime, end: datetime | None, commissioned_at: datetime | None
    ) -> UUID:
        return await self.db.call_value(
            "fleet.legacy_backdate_link", self.actor, vehicle, imei, start, end, commissioned_at
        )
