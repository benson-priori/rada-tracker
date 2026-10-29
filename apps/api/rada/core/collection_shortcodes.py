from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row


@dataclass(frozen=True, slots=True)
class CollectionShortcode:
    shortcode: str
    kind: Literal["paybill", "till"]
    label: str
    advertised: bool
    added_by: UUID
    added_at: datetime
    retire_asked_by: UUID | None
    retire_asked_at: datetime | None
    retire_approved_by: UUID | None
    retired_at: datetime | None
    version: int
    advertise_asked_by: UUID | None
    advertise_asked_at: datetime | None
    advertise_approved_by: UUID | None
    advertised_at: datetime | None


class CollectionShortcodes:
    """Rada's own paybill and till numbers, which every payment door checks so money for Rada never becomes a
    tenant's fare (staff `platform_settings`). Advertising one in billing SMS, and retiring one, each take a second
    staff member's approval."""

    def __init__(self, db: Db):
        self.db = db

    async def collection_shortcode_add(
        self, actor: UUID, shortcode: str, kind: Literal["paybill", "till"], label: str
    ) -> CollectionShortcode:
        row = await self.db.call_one("core.collection_shortcode_add", actor, shortcode, kind, label)
        return from_row(CollectionShortcode, row)

    async def collection_shortcode_set_advertised(
        self, actor: UUID, shortcode: str, advertised: bool, version: int
    ) -> CollectionShortcode:
        """`advertised` true asks; false withdraws the advertisement, or your own ask."""
        args = (actor, shortcode, advertised, version)
        return from_row(CollectionShortcode, await self.db.call_one("core.collection_shortcode_set_advertised", *args))

    async def collection_shortcode_advertise_approve(
        self, actor: UUID, shortcode: str, approve: bool, reason: str, version: int
    ) -> CollectionShortcode:
        args = (actor, shortcode, approve, reason, version)
        row = await self.db.call_one("core.collection_shortcode_advertise_approve", *args)
        return from_row(CollectionShortcode, row)

    async def collection_shortcode_retire(
        self, actor: UUID, shortcode: str, ask: bool, reason: str, version: int
    ) -> CollectionShortcode:
        """`ask` false withdraws the request."""
        args = (actor, shortcode, ask, reason, version)
        return from_row(CollectionShortcode, await self.db.call_one("core.collection_shortcode_retire", *args))

    async def collection_shortcode_retire_approve(
        self, actor: UUID, shortcode: str, approve: bool, reason: str, version: int
    ) -> CollectionShortcode:
        args = (actor, shortcode, approve, reason, version)
        row = await self.db.call_one("core.collection_shortcode_retire_approve", *args)
        return from_row(CollectionShortcode, row)
