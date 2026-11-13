from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class QueuedCommand:
    id: int
    text: str


@dataclass(frozen=True)
class IngestResult:
    inserted: int
    duplicates: int
    rejected: int = 0
    quarantined: bool = False


class DeviceStore(Protocol):
    async def boot_reset(self) -> None: ...

    async def session_started(self, imei: str, peer: str) -> bool: ...

    async def session_ended(self, imei: str, peer: str) -> None: ...

    async def ingest_batch(self, imei: str, peer: str, raw: bytes, records: list[dict]) -> IngestResult: ...

    async def attest_sim(self, imei: str, iccid: str) -> bool: ...

    async def next_queued_command(self, imei: str) -> QueuedCommand | None: ...

    async def mark_command_sent(self, command_id: int) -> None: ...

    async def mark_command_answered(self, command_id: int, response: str) -> None: ...

    async def mark_command_timeout(self, command_id: int) -> None: ...

    async def expire_queued(self, older_than: datetime) -> None: ...
