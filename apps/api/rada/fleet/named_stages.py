"""Named stages: the names passengers use for a stage, which no dataset holds.

A fleet's owner or manager suggests a name for one of the fleet's published zones; Rada staff approve it, as a new
stage or onto one already there, or reject it with a reason the fleet sees. Staff also enter names collected from
customers, drivers and conductors, and keep each stage's history. An active stage names every fleet's automatic zones
inside its radius (`rada.trips.naming`). The database decides every rule (`db/procs/fleet/22x_*`); this is the typed
edge of it, one method per procedure."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_rows

StageStatus = Literal["active", "retired"]
StageSource = Literal["customer", "owner", "catalogue"]
StageChange = Literal["created", "edited", "approved", "retired", "restored"]
SuggestionStatus = Literal["open", "approved", "rejected", "withdrawn"]
CandidateKind = Literal["stage", "catalogue"]


@dataclass(frozen=True, slots=True)
class NamedStage:
    id: UUID
    name: str
    aliases: list[str]
    lat: float
    lon: float
    radius_m: int
    source: StageSource
    catalogue: str | None
    stop_id: str | None
    status: StageStatus
    version: int
    created_at: datetime
    updated_at: datetime
    updated_by_name: str | None


@dataclass(frozen=True, slots=True)
class StageVersion:
    version: int
    change: StageChange
    name: str
    aliases: list[str]
    lat: float
    lon: float
    radius_m: int
    status: StageStatus
    reason: str | None
    suggestion_id: UUID | None
    tenant_name: str | None
    changed_by_name: str | None
    changed_at: datetime


@dataclass(frozen=True, slots=True)
class StageSuggestion:
    id: UUID
    tenant_id: UUID
    tenant_name: str | None
    zone_id: UUID | None
    zone_name: str
    lat: float
    lon: float
    name: str
    note: str | None
    status: SuggestionStatus
    suggested_at: datetime
    suggested_by_name: str | None
    decided_at: datetime | None
    decision_note: str | None
    stage_id: UUID | None
    stage_name: str | None


@dataclass(frozen=True, slots=True)
class StageCandidate:
    """A name already known near a place: an approved stage, or a catalogue stop (Digital Matatus 2019)."""

    kind: CandidateKind
    stage_id: UUID | None
    catalogue: str | None
    stop_id: str | None
    name: str
    aliases: list[str]
    lat: float
    lon: float
    distance_m: int
    covers: bool


@dataclass(frozen=True, slots=True)
class StageNameSettings:
    candidates_within_m: int
    radius_default_m: int
    updated_at: datetime
    updated_by_name: str | None


@dataclass(frozen=True, slots=True)
class StageFilter:
    status: StageStatus | None = None
    q: str | None = None
    near: tuple[float, float] | None = None
    within_m: int | None = None
    limit: int | None = None
    offset: int | None = None

    def payload(self) -> dict[str, Any]:
        out: dict[str, Any] = {"status": self.status, "q": self.q, "within_m": self.within_m}
        out |= {"limit": self.limit, "offset": self.offset}
        if self.near is not None:
            out["near"] = {"lat": self.near[0], "lon": self.near[1]}
        return {k: v for k, v in out.items() if v is not None}


@dataclass(frozen=True, slots=True)
class SuggestionFilter:
    status: SuggestionStatus | None = None
    limit: int | None = None
    offset: int | None = None

    def payload(self) -> dict[str, Any]:
        return {
            k: v
            for k, v in {"status": self.status, "limit": self.limit, "offset": self.offset}.items()
            if v is not None
        }


class NamedStagesStore:
    """The `rada_api` named stage procedures."""

    def __init__(self, db: Db):
        self.db = db

    async def stage_candidates(self, actor: UUID, tenant: UUID, zone: UUID) -> list[StageCandidate]:
        return from_rows(StageCandidate, await self.db.call("fleet.stage_candidates", actor, tenant, zone))

    async def stage_suggest(
        self, actor: UUID, tenant: UUID, zone: UUID, name: str, note: str | None
    ) -> StageSuggestion:
        row = await self.db.call_one("fleet.stage_suggest", actor, tenant, zone, name, note)
        return from_row(StageSuggestion, row)

    async def stage_suggestion_withdraw(self, actor: UUID, tenant: UUID, suggestion: UUID) -> StageSuggestion:
        row = await self.db.call_one("fleet.stage_suggestion_withdraw", actor, tenant, suggestion)
        return from_row(StageSuggestion, row)

    async def stage_suggestions_list(
        self, actor: UUID, tenant: UUID, filter: SuggestionFilter | None = None
    ) -> list[StageSuggestion]:
        rows = await self.db.call("fleet.stage_suggestions_list", actor, tenant, _json(filter))
        return from_rows(StageSuggestion, rows)

    async def stage_suggestions_count(self, actor: UUID, tenant: UUID, filter: SuggestionFilter | None = None) -> int:
        return await self.db.call_value("fleet.stage_suggestions_count", actor, tenant, _json(filter))

    async def staff_stage_suggestions_list(
        self, actor: UUID, filter: SuggestionFilter | None = None
    ) -> list[StageSuggestion]:
        rows = await self.db.call("fleet.staff_stage_suggestions_list", actor, _json(filter))
        return from_rows(StageSuggestion, rows)

    async def staff_stage_suggestions_count(self, actor: UUID, filter: SuggestionFilter | None = None) -> int:
        return await self.db.call_value("fleet.staff_stage_suggestions_count", actor, _json(filter))

    async def stage_suggestion_approve(
        self,
        actor: UUID,
        suggestion: UUID,
        stage: UUID | None,
        version: int | None,
        name: str,
        aliases: Sequence[str],
        radius_m: int | None,
        note: str | None,
    ) -> StageSuggestion:
        """With `stage` None a new stage at the suggestion's place; else the name goes onto that stage, read at
        `version`, whose other names become `aliases`, all of them."""
        row = await self.db.call_one(
            "fleet.stage_suggestion_approve", actor, suggestion, stage, version, name, list(aliases), radius_m, note
        )
        return from_row(StageSuggestion, row)

    async def stage_suggestion_reject(self, actor: UUID, suggestion: UUID, reason: str) -> StageSuggestion:
        row = await self.db.call_one("fleet.stage_suggestion_reject", actor, suggestion, reason)
        return from_row(StageSuggestion, row)

    async def named_stage_create(
        self,
        actor: UUID,
        name: str,
        aliases: Sequence[str],
        lat: float,
        lon: float,
        radius_m: int | None,
        source: Literal["customer", "catalogue"],
        catalogue: str | None,
        stop_id: str | None,
        reason: str,
    ) -> NamedStage:
        row = await self.db.call_one(
            "fleet.named_stage_create",
            actor,
            name,
            list(aliases),
            lat,
            lon,
            radius_m,
            source,
            catalogue,
            stop_id,
            reason,
        )
        return from_row(NamedStage, row)

    async def named_stage_update(
        self,
        actor: UUID,
        stage: UUID,
        version: int,
        name: str,
        aliases: Sequence[str],
        lat: float,
        lon: float,
        radius_m: int,
        reason: str,
    ) -> NamedStage:
        """A full replace; the same values again change nothing, different ones against an older version are 409."""
        row = await self.db.call_one(
            "fleet.named_stage_update", actor, stage, version, name, list(aliases), lat, lon, radius_m, reason
        )
        return from_row(NamedStage, row)

    async def named_stage_set_status(
        self, actor: UUID, stage: UUID, version: int, status: StageStatus, reason: str
    ) -> NamedStage:
        row = await self.db.call_one("fleet.named_stage_set_status", actor, stage, version, status, reason)
        return from_row(NamedStage, row)

    async def named_stages_list(self, actor: UUID, filter: StageFilter | None = None) -> list[NamedStage]:
        return from_rows(NamedStage, await self.db.call("fleet.named_stages_list", actor, _json(filter)))

    async def named_stages_count(self, actor: UUID, filter: StageFilter | None = None) -> int:
        return await self.db.call_value("fleet.named_stages_count", actor, _json(filter))

    async def named_stage_get(self, actor: UUID, stage: UUID) -> NamedStage:
        return from_row(NamedStage, await self.db.call_one("fleet.named_stage_get", actor, stage))

    async def named_stage_history(self, actor: UUID, stage: UUID, limit: int = 50) -> list[StageVersion]:
        return from_rows(StageVersion, await self.db.call("fleet.named_stage_history", actor, stage, limit))

    async def staff_stage_candidates(
        self, actor: UUID, lat: float, lon: float, within_m: int | None = None
    ) -> list[StageCandidate]:
        rows = await self.db.call("fleet.staff_stage_candidates", actor, lat, lon, within_m)
        return from_rows(StageCandidate, rows)

    async def stage_name_settings_get(self, actor: UUID) -> StageNameSettings:
        return from_row(StageNameSettings, await self.db.call_one("fleet.stage_name_settings_get", actor))

    async def stage_name_settings_set(self, actor: UUID, candidates_within_m: int, radius_default_m: int) -> None:
        await self.db.call_value("fleet.stage_name_settings_set", actor, candidates_within_m, radius_default_m)


def _json(filter: StageFilter | SuggestionFilter | None) -> str:
    return json.dumps({} if filter is None else filter.payload(), separators=(",", ":"), allow_nan=False)
