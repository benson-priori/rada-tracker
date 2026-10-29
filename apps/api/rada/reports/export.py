"""The trips CSV over `reports.export_rows`: the header once, then one chunk per page, so memory holds one page.
Money is in shillings and distance in km, as exact decimals; a money cell is empty when the member may not see
money, never 0."""

from collections.abc import AsyncIterator, Callable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from rada.reports import csv
from rada.reports.models import ExportRow
from rada.reports.store import ReportsStore


def shillings(cents: int | None) -> Decimal | None:
    return None if cents is None else Decimal(cents).scaleb(-2)


def km(metres: int | None) -> Decimal | None:
    return None if metres is None else Decimal(metres).scaleb(-3)


def minutes(seconds: int | None) -> Decimal | None:
    return None if seconds is None else (Decimal(seconds) / 60).quantize(Decimal("0.1"), ROUND_HALF_UP)


COLUMNS: tuple[tuple[str, Callable[[ExportRow], object]], ...] = (
    ("Day", lambda r: r.day),
    ("Plate", lambda r: r.plate),
    ("Started", lambda r: r.started_at),
    ("Ended", lambda r: r.ended_at),
    ("From", lambda r: r.start_zone),
    ("To", lambda r: r.end_zone),
    ("Distance (km)", lambda r: km(r.distance_m)),
    ("Duration (min)", lambda r: minutes(r.duration_s)),
    ("Expected (KSh)", lambda r: shillings(r.expected_cents)),
    ("Taken (KSh)", lambda r: shillings(r.taken_cents)),
    ("Payments", lambda r: r.payments),
    ("Trip", lambda r: r.trip_id),
)


class TripsExport:
    def __init__(self, store: ReportsStore, page_rows: int = 500):
        self.store = store
        self.page_rows = page_rows

    async def chunks(self, actor: UUID, tenant: UUID, to: date, days: int = 1) -> AsyncIterator[str]:
        """The first chunk, the header, comes only after the first page is read. A caller that awaits it before
        starting its response turns a refusal (permission, package, range) into an error, not a broken file."""
        page = await self.store.export_rows(actor, tenant, to, days, limit=self.page_rows)
        yield csv.header([name for name, _ in COLUMNS])
        while True:
            if page.rows:
                yield csv.rows([value(r) for _, value in COLUMNS] for r in page.rows)
            if page.after is None:
                return
            page = await self.store.export_rows(actor, tenant, to, days, page.after, self.page_rows)
