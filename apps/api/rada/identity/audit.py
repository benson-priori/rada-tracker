from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_rows

WHAT_PATTERN = r"^[a-z0-9_.]{1,64}$"
"""An action (`payments.assigned`) or a prefix ending in a dot (`payments.`); the procedure holds the same rule."""
PAGE_MAX = 500


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """One audit row as staff see it. `actor` is null for a system or detection row, `tenant` for a platform row;
    `meta` is what the procedure that wrote it recorded, never a secret, code or hash."""

    id: int
    at: datetime
    actor: UUID | None
    tenant: UUID | None
    what: str
    meta: dict[str, Any]


@dataclass(frozen=True, slots=True)
class AuditFilter:
    """`tenant` one tenant (None: every tenant and the platform's rows), `actor` one actor, `what` an action or a
    prefix ending in a dot, `before` the last id of the previous page, `limit` 1 to 500."""

    tenant: UUID | None = None
    actor: UUID | None = None
    what: str | None = None
    before: int | None = None
    limit: int = 100


class AuditLog:
    """The whole audit log for Rada staff (`rada_api`). The procedure checks `audit_view_all` and the filter, and
    writes one `audit.viewed` row for every page it answers."""

    def __init__(self, db: Db):
        self.db = db

    async def list_all(self, actor: UUID, f: AuditFilter) -> list[AuditEntry]:
        """Newest first. A page as long as `limit` may have more behind it: ask again with `before` set to its last
        id."""
        rows = await self.db.call("audit.list_all", actor, f.tenant, f.actor, f.what, f.before, f.limit)
        return from_rows(AuditEntry, rows)
