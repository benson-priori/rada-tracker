from datetime import UTC, datetime

from rada.devices import codec
from rada.devices.store import IngestResult, QueuedCommand

QUEUED, SENT, ANSWERED, TIMEOUT, EXPIRED, CANCELLED = "queued", "sent", "answered", "timeout", "expired", "cancelled"


class MemoryDeviceStore:
    def __init__(self, allowed=(), sims=None):
        self.allowed = set(allowed)
        self.sims: dict[str, str] = dict(sims or {})
        self.attested: dict[str, str] = {}
        self.fail_attest = False
        self.online: dict[str, str] = {}
        self.rejected: dict[str, dict] = {}
        self.commands: dict[int, dict] = {}
        self.raw: list[tuple[str, str, bytes]] = []
        self.positions: list[tuple[str, dict]] = []
        self.latest: dict[str, dict] = {}
        self.events: list[dict] = []
        self.fail_ingest = False
        self._next_id = 1

    async def boot_reset(self) -> None:
        self.online.clear()
        for c in self.commands.values():
            if c["status"] == SENT:
                c["status"] = TIMEOUT

    async def session_started(self, imei: str, peer: str) -> bool:
        if imei not in self.allowed:
            r = self.rejected.setdefault(imei, {"attempts": 0, "peer": peer})
            r["attempts"] += 1
            r["peer"] = peer
            return False
        self.online[imei] = peer
        return True

    async def session_ended(self, imei: str, peer: str) -> None:
        if self.online.get(imei) == peer:
            del self.online[imei]

    async def ingest_batch(self, imei: str, peer: str, raw: bytes, records: list[dict]) -> IngestResult:
        if self.fail_ingest:
            raise RuntimeError("ingest unavailable")
        self.raw.append((imei, peer, raw))
        seen = {(i, r["time"], r["lat"], r["lon"]) for i, r in self.positions}
        inserted = duplicates = 0
        ignition = self.latest.get(imei, {}).get("ignition")
        for rec in sorted(records, key=lambda r: r["time"]):
            key = (imei, rec["time"], rec["lat"], rec["lon"])
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            self.positions.append((imei, rec))
            inserted += 1
            value = rec["io"].get("239")
            if value is not None and value != ignition:
                self.events.append({"imei": imei, "time": rec["time"], "kind": "ignition", "value": value})
                ignition = value
        if records:
            last = max(records, key=lambda r: r["time"])
            current = self.latest.get(imei)
            if current is None or last["time"] >= current["time"]:
                self.latest[imei] = {**last, "ignition": ignition, "peer": peer}
        return IngestResult(inserted, duplicates)

    async def attest_sim(self, imei: str, iccid: str) -> bool:
        if self.fail_attest:
            raise RuntimeError("attestation unavailable")
        self.attested[imei] = iccid
        return self.sims.setdefault(imei, iccid) == iccid

    async def next_queued_command(self, imei: str) -> QueuedCommand | None:
        for cid in sorted(self.commands):
            c = self.commands[cid]
            if c["imei"] == imei and c["status"] == QUEUED:
                return QueuedCommand(cid, c["text"])
        return None

    async def mark_command_sent(self, command_id: int) -> None:
        self._transition(command_id, QUEUED, SENT, sent_at=datetime.now(UTC))

    async def mark_command_answered(self, command_id: int, response: str) -> None:
        self._transition(command_id, SENT, ANSWERED, response=response)

    async def mark_command_timeout(self, command_id: int) -> None:
        self._transition(command_id, SENT, TIMEOUT)

    async def expire_queued(self, older_than: datetime) -> None:
        for c in self.commands.values():
            if c["status"] == QUEUED and c["created_at"] < older_than:
                c["status"] = EXPIRED

    def enqueue(self, imei: str, text: str, source: str = "test") -> int:
        cid = self._next_id
        self._next_id += 1
        self.commands[cid] = {
            "imei": imei,
            "text": codec.validate_command(text),
            "status": QUEUED,
            "source": source,
            "created_at": datetime.now(UTC),
            "response": None,
        }
        return cid

    def cancel(self, command_id: int) -> bool:
        c = self.commands.get(command_id)
        if c is None or c["status"] != QUEUED:
            return False
        c["status"] = CANCELLED
        return True

    def status(self, command_id: int) -> str:
        return self.commands[command_id]["status"]

    def _transition(self, command_id: int, expected: str, new: str, **fields) -> None:
        c = self.commands.get(command_id)
        if c is not None and c["status"] == expected:
            c["status"] = new
            c.update(fields)
