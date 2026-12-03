"""Shapes of the named stage routes: a fleet's suggestion of the name passengers use for one of its places, the names
already known near a place, and the stages staff keep. Requests forbid unknown fields, so the fleet, the actor and a
suggestion's place come from the route and the session, never the body. A name or alias is 1 to 60 characters and a
note 1 to 300, with no control or bidi characters; the database applies the same rule and also refuses a phone
number."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field

from rada.api.models_zones import ZoneName, showable
from rada.api.security.models import ResponseModel, StrictModel
from rada.fleet.named_stages import (
    CandidateKind,
    NamedStage,
    StageCandidate,
    StageChange,
    StageNameSettings,
    StageSource,
    StageStatus,
    StageSuggestion,
    StageVersion,
    SuggestionStatus,
)

Note = Annotated[str, Field(min_length=1, max_length=300), AfterValidator(showable)]
Aliases = Annotated[list[ZoneName], Field(max_length=10)]
Lat = Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
Lon = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
Radius = Annotated[int, Field(ge=20, le=500)]
CatalogueKey = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,40}$")]
StopId = Annotated[str, Field(pattern=r"^[!-~]{1,40}$")]


class StageSuggestIn(StrictModel):
    """`zone_id` is a zone of the fleet's published set; `note` says where it is or which route and direction."""

    zone_id: UUID
    name: ZoneName
    note: Note | None = None


class StageApproveIn(StrictModel):
    """`stage_id` null makes a new stage at the suggestion's place; else the name goes onto that stage, read at
    `version`. `name` and `aliases` are the stage's names as approved, all of them, so an edit never drops one by
    omission. `radius_m` null keeps an existing stage's radius, or takes the staff-set default for a new one.
    `note` is shown to the fleet."""

    stage_id: UUID | None
    version: int | None = Field(default=None, ge=1)
    name: ZoneName
    aliases: Aliases
    radius_m: Radius | None = None
    note: Note | None = None


class StageRejectIn(StrictModel):
    """Shown to the fleet, so it knows what to change."""

    reason: Note


class StageCreateIn(StrictModel):
    """`source` customer is a name collected from customers, drivers or conductors; catalogue is a catalogue stop's
    name confirmed as the one passengers say. `reason` says who gave it. `catalogue` and `stop_id` name the stop the
    stage sits on, both or neither. `radius_m` null takes the staff-set default."""

    name: ZoneName
    aliases: Aliases
    lat: Lat
    lon: Lon
    radius_m: Radius | None = None
    source: Literal["customer", "catalogue"]
    catalogue: CatalogueKey | None = None
    stop_id: StopId | None = None
    reason: Note


class StageUpdateIn(StrictModel):
    """A full replace: every field is required, so an omitted one never resets. `version` is the one read; an edit
    against an older one is 409 `version_conflict`."""

    version: int = Field(ge=1)
    name: ZoneName
    aliases: Aliases
    lat: Lat
    lon: Lon
    radius_m: Radius
    reason: Note


class StageStatusIn(StrictModel):
    """Retire a stage (it names nothing from the next automatic zone run) or restore it."""

    version: int = Field(ge=1)
    status: StageStatus
    reason: Note


class StageSettingsIn(StrictModel):
    """How far the suggest and review forms look for names, and a new stage's radius when none is given."""

    candidates_within_m: Annotated[int, Field(ge=50, le=2000)]
    radius_default_m: Radius


class StageSuggestionOut(ResponseModel):
    id: UUID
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

    @classmethod
    def of(cls, s: StageSuggestion) -> "StageSuggestionOut":
        return cls(
            id=s.id,
            tenant_name=s.tenant_name,
            zone_id=s.zone_id,
            zone_name=s.zone_name,
            lat=s.lat,
            lon=s.lon,
            name=s.name,
            note=s.note,
            status=s.status,
            suggested_at=s.suggested_at,
            suggested_by_name=s.suggested_by_name,
            decided_at=s.decided_at,
            decision_note=s.decision_note,
            stage_id=s.stage_id,
            stage_name=s.stage_name,
        )


class StageSuggestionsOut(ResponseModel):
    items: list[StageSuggestionOut]
    total: int


class StageCandidateOut(ResponseModel):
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

    @classmethod
    def of(cls, c: StageCandidate) -> "StageCandidateOut":
        return cls(
            kind=c.kind,
            stage_id=c.stage_id,
            catalogue=c.catalogue,
            stop_id=c.stop_id,
            name=c.name,
            aliases=list(c.aliases),
            lat=c.lat,
            lon=c.lon,
            distance_m=c.distance_m,
            covers=c.covers,
        )


class StageCandidatesOut(ResponseModel):
    items: list[StageCandidateOut]


class StageOut(ResponseModel):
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

    @classmethod
    def of(cls, s: NamedStage) -> "StageOut":
        return cls(
            id=s.id,
            name=s.name,
            aliases=list(s.aliases),
            lat=s.lat,
            lon=s.lon,
            radius_m=s.radius_m,
            source=s.source,
            catalogue=s.catalogue,
            stop_id=s.stop_id,
            status=s.status,
            version=s.version,
            created_at=s.created_at,
            updated_at=s.updated_at,
            updated_by_name=s.updated_by_name,
        )


class StagesOut(ResponseModel):
    items: list[StageOut]
    total: int


class StageVersionOut(ResponseModel):
    version: int
    change: StageChange
    name: str
    aliases: list[str]
    lat: float
    lon: float
    radius_m: int
    status: StageStatus
    reason: str | None
    tenant_name: str | None
    changed_by_name: str | None
    changed_at: datetime

    @classmethod
    def of(cls, v: StageVersion) -> "StageVersionOut":
        return cls(
            version=v.version,
            change=v.change,
            name=v.name,
            aliases=list(v.aliases),
            lat=v.lat,
            lon=v.lon,
            radius_m=v.radius_m,
            status=v.status,
            reason=v.reason,
            tenant_name=v.tenant_name,
            changed_by_name=v.changed_by_name,
            changed_at=v.changed_at,
        )


class StageHistoryOut(ResponseModel):
    items: list[StageVersionOut]


class StageSettingsOut(ResponseModel):
    candidates_within_m: int
    radius_default_m: int
    updated_at: datetime
    updated_by_name: str | None

    @classmethod
    def of(cls, s: StageNameSettings) -> "StageSettingsOut":
        return cls(
            candidates_within_m=s.candidates_within_m,
            radius_default_m=s.radius_default_m,
            updated_at=s.updated_at,
            updated_by_name=s.updated_by_name,
        )
