"""Staff's edits to the SMS wordings: the `platform_settings` procedures over `core.sms_wordings`. Every text is put
through `validate` before it is written, so the database holds only what the reader will send; the procedures keep
the staff gate, the version, the 72-hour gate on a `guarded` key and the audit."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from rada.adapters.sms.wording import CATALOGUE, validate
from rada.core.db import Db
from rada.core.errors import NotFound
from rada.core.records import from_row, from_rows


@dataclass(frozen=True, slots=True)
class SmsWording:
    key: str
    text: str
    version: int
    guarded: bool
    updated_at: datetime
    updated_by: UUID | None


@dataclass(frozen=True, slots=True)
class SmsWordingVersion:
    version: int
    text: str
    updated_at: datetime
    updated_by: UUID | None


class SmsWordingAdmin:
    def __init__(self, db: Db):
        self.db = db

    async def all(self, actor: UUID) -> list[SmsWording]:
        """One row per key, by key."""
        return from_rows(SmsWording, await self.db.call("core.sms_wordings_list", actor))

    async def history(
        self, actor: UUID, key: str, before: int | None = None, limit: int = 50
    ) -> list[SmsWordingVersion]:
        """Newest first; `before` is a version, and the page holds the versions below it."""
        rows = await self.db.call("core.sms_wording_history", actor, key, before, limit)
        return from_rows(SmsWordingVersion, rows)

    async def set(self, actor: UUID, key: str, text: str, version: int) -> SmsWording:
        """`NotFound wording_not_found` or `WordingRefused` before anything is written. Saving the text in force again
        writes nothing and returns the row, so a retried save is safe."""
        template = validate(key, text)
        return from_row(SmsWording, await self.db.call_one("core.sms_wording_set", actor, key, template.text, version))

    async def revert(self, actor: UUID, key: str, version: int) -> SmsWording:
        """Back to the approved seed, as a new version over `version`."""
        wording = CATALOGUE.get(key)
        if wording is None:
            raise NotFound("no SMS wording has this key", "wording_not_found")
        return await self.set(actor, key, wording.seed, version)
