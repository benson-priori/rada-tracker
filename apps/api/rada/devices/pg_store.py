import json
from datetime import datetime

from rada.core.db import Db
from rada.devices.store import IngestResult, QueuedCommand


class PgDeviceStore:
    def __init__(self, db: Db):
        self.db = db

    async def boot_reset(self) -> None:
        await self.db.call_value("devices.boot_reset")

    async def session_started(self, imei: str, peer: str) -> bool:
        return bool(await self.db.call_value("devices.session_started", imei, peer))

    async def session_ended(self, imei: str, peer: str) -> None:
        await self.db.call_value("devices.session_ended", imei, peer)

    async def ingest_batch(self, imei: str, peer: str, raw: bytes, records: list[dict]) -> IngestResult:
        row = await self.db.call_one("telemetry.ingest_batch", imei, peer, raw, json.dumps(records))
        return IngestResult(row["inserted"], row["duplicates"], row["rejected"], bool(row["quarantined"]))

    async def attest_sim(self, imei: str, iccid: str) -> bool:
        return bool(await self.db.call_value("devices.attest_sim", imei, iccid))

    async def next_queued_command(self, imei: str) -> QueuedCommand | None:
        row = await self.db.call_one("devices.next_queued_command", imei)
        if row is None or row["id"] is None:
            return None
        return QueuedCommand(row["id"], row["command"])

    async def mark_command_sent(self, command_id: int) -> None:
        await self.db.call_value("devices.mark_command_sent", command_id)

    async def mark_command_answered(self, command_id: int, response: str) -> None:
        await self.db.call_value("devices.mark_command_answered", command_id, response)

    async def mark_command_timeout(self, command_id: int) -> None:
        await self.db.call_value("devices.mark_command_timeout", command_id)

    async def expire_queued(self, older_than: datetime) -> None:
        await self.db.call_value("devices.expire_queued", older_than)
