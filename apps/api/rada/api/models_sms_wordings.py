"""Request and response shapes of the staff SMS wording routes. A wording's key, its placeholders and its seed are
code; staff change only the text, over the version they read."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import Field

from rada.adapters.sms.wording import CATALOGUE, MAX_WORDING_CHARS
from rada.adapters.sms.wording_admin import SmsWording, SmsWordingVersion
from rada.api.security.models import ResponseModel, StrictModel

Version = Annotated[int, Field(ge=1, le=2**31 - 1)]
HISTORY_MAX = 100
"""Under the 200 `core.sms_wording_history` clamps to, so the route's one extra row to see a next page always fits."""


class WordingIn(StrictModel):
    text: Annotated[str, Field(min_length=1, max_length=MAX_WORDING_CHARS)]
    version: Version


class RevertIn(StrictModel):
    """Writes the approved seed as a new version over `version`."""

    version: Version


class WordingOut(ResponseModel):
    key: str
    text: str
    version: int
    guarded: bool
    placeholders: list[str]
    seed: str
    updated_at: datetime
    updated_by: UUID | None

    @classmethod
    def of(cls, w: SmsWording) -> "WordingOut":
        wording = CATALOGUE[w.key]
        return cls(
            key=w.key,
            text=w.text,
            version=w.version,
            guarded=w.guarded,
            placeholders=list(wording.placeholders),
            seed=wording.seed,
            updated_at=w.updated_at,
            updated_by=w.updated_by,
        )


class WordingsOut(ResponseModel):
    """By key; the catalogue is small, so not paged."""

    items: list[WordingOut]


class WordingVersionOut(ResponseModel):
    version: int
    text: str
    updated_at: datetime
    updated_by: UUID | None

    @classmethod
    def of(cls, v: SmsWordingVersion) -> "WordingVersionOut":
        return cls(version=v.version, text=v.text, updated_at=v.updated_at, updated_by=v.updated_by)


class WordingHistoryOut(ResponseModel):
    """Newest first. `next_before` asks for the versions below this page, or is null on the last page."""

    items: Annotated[list[WordingVersionOut], Field(max_length=HISTORY_MAX)]
    next_before: int | None
