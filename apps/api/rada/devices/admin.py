import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_rows, jsonb

ICCID_PATTERN = r"^[0-9]{18,22}$"


@dataclass(frozen=True)
class Device:
    imei: str
    model: str
    sim_iccid: str | None
    firmware: str | None
    profile: str | None
    status: str
    tenant_id: UUID | None
    plate: str | None
    first_seen: datetime | None
    last_seen: datetime | None
    peer: str | None
    online: bool
    quarantined: bool
    attested_iccid: str | None
    attested_at: datetime | None
    commissioned_at: datetime | None
    created_at: datetime

    @property
    def sim_matches(self) -> bool | None:
        """Whether the SIM the tracker last reported is the inventory SIM; None until it has reported one."""
        return None if self.attested_iccid is None else self.attested_iccid == self.sim_iccid


@dataclass(frozen=True)
class Command:
    id: int
    imei: str
    command: str
    status: str
    source: str
    created_at: datetime
    sent_at: datetime | None
    answered_at: datetime | None
    response: str | None


@dataclass(frozen=True)
class Rejected:
    imei: str
    attempts: int
    first_seen: datetime
    last_seen: datetime
    peer: str | None


@dataclass(frozen=True)
class Position:
    time: datetime
    lat: float
    lon: float
    speed: int
    sats: int
    io: dict
    quarantined: bool

    @property
    def ignition(self) -> str:
        value = self.io.get("239")
        return "-" if value is None else str(value)


@dataclass(frozen=True)
class Change:
    """A field set to `to` only while it still holds `expected`, the value the clerk read; None means no value."""

    expected: str | None
    to: str | None


@dataclass(frozen=True)
class Correction:
    """One tracker's records as `devices.correct_records` takes them: only the fields given change."""

    imei: str
    sim_iccid: Change | None = None
    plate: Change | None = None

    def payload(self) -> dict[str, str | None]:
        out: dict[str, str | None] = {"imei": self.imei}
        for field, change in (("sim_iccid", self.sim_iccid), ("plate", self.plate)):
            if change is not None:
                out[f"expected_{field}"] = change.expected
                out[field] = change.to
        return out


def swap(
    first: str,
    second: str,
    sims: Sequence[str | None] | None = None,
    plates: Sequence[str | None] | None = None,
) -> tuple[Correction, Correction]:
    """Each tracker takes the other's SIM, plate or both; `sims` and `plates` are what each holds now, in order."""

    def crossed(held: Sequence[str | None] | None, i: int) -> Change | None:
        return None if held is None else Change(held[i], held[1 - i])

    return (
        Correction(first, crossed(sims, 0), crossed(plates, 0)),
        Correction(second, crossed(sims, 1), crossed(plates, 1)),
    )


def _io(value) -> dict:
    if isinstance(value, str):
        value = json.loads(value)
    return value if isinstance(value, dict) else {}


def _command(r) -> Command:
    return Command(
        r["id"],
        r["imei"],
        r["command"],
        r["status"],
        r["source"],
        r["created_at"],
        r["sent_at"],
        r["answered_at"],
        r["response"],
    )


class DeviceAdmin:
    def __init__(self, db: Db, actor: UUID):
        self.db = db
        self.actor = actor

    async def add_to_stock(self, imei: str, model: str, sim: str | None = None, plate: str | None = None) -> Device:
        return from_row(Device, await self.db.call_one("devices.add_to_stock", self.actor, imei, model, sim, plate))

    async def assign_to_fleet(self, imei: str, tenant: UUID) -> Device:
        return from_row(Device, await self.db.call_one("devices.assign_to_fleet", self.actor, imei, tenant))

    async def mark_commissioned(self, imei: str) -> None:
        await self.db.call_value("devices.mark_commissioned", self.actor, imei)

    async def clear_quarantine(self, imei: str, accept_iccid: bool = False, expected_iccid: str | None = None) -> None:
        await self.db.call_value("devices.clear_quarantine", self.actor, imei, accept_iccid, expected_iccid)

    async def correct_records(self, corrections: Sequence[Correction], reason: str) -> list[Device]:
        payload = json.dumps([c.payload() for c in corrections], separators=(",", ":"))
        return from_rows(Device, await self.db.call("devices.correct_records", self.actor, payload, reason))

    async def list_devices(self, **filters) -> list[Device]:
        rows = await self.db.call("devices.list_devices", self.actor, jsonb(**filters))
        return from_rows(Device, rows)

    async def devices_count(self, **filters) -> int:
        return int(await self.db.call_value("devices.devices_count", self.actor, jsonb(**filters)))

    async def device(self, imei: str) -> Device | None:
        return next((d for d in await self.list_devices(imei=imei) if d.imei == imei), None)

    async def list_rejected(self) -> list[Rejected]:
        rows = await self.db.call("devices.list_rejected", self.actor)
        return [Rejected(r["imei"], r["attempts"], r["first_seen"], r["last_seen"], r["peer"]) for r in rows]

    async def enqueue_command(self, imei: str, text: str, source: str = "radactl", tenant: UUID | None = None) -> int:
        return await self.db.call_value("devices.enqueue_command", self.actor, tenant, imei, text, source)

    async def cancel_command(self, command_id: int) -> bool:
        return bool(await self.db.call_value("devices.cancel_command", self.actor, command_id))

    async def get_command(self, command_id: int) -> Command:
        return _command(await self.db.call_one("devices.get_command", self.actor, command_id))

    async def positions(self, imei: str, since: datetime | None, limit: int = 5000) -> list[Position]:
        rows = await self.db.call("telemetry.positions_for_device", self.actor, imei, since, limit)
        return [
            Position(r["time"], r["lat"], r["lon"], r["speed"], r["sats"], _io(r["io"]), bool(r["quarantined"]))
            for r in rows
        ]

    async def list_commands(self, imei: str | None = None, limit: int = 20) -> list[Command]:
        rows = await self.db.call("devices.list_commands", self.actor, imei, limit)
        return [_command(r) for r in rows]
