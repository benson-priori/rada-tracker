"""The Pull loop (billing spec 5.2): each paybill's statement pulled from Safaricom and stored page by page, its
pulled-through mark moved only once every page of the range is stored, then the M-Pesa receipts verified against
what is stored."""

import asyncio
import logging
from collections import Counter

from rada.adapters.clock.port import Clock
from rada.adapters.payments import PaymentPermanent, StatementSource
from rada.billing.jobs import STATEMENT_PAGE_MAX, BillingJobs
from rada.billing.models import PullRange
from rada.core.errors import error_code
from rada.worker.timing import transient

log = logging.getLogger("rada.worker.pull")

PULL_BUDGET_S = 30.0
"""No page is asked for once a run has pulled this long. With the page in flight (one attempt, no retry), the
verification after it still gets its turn inside the job's timeout. A range cut short keeps its old mark, so the next
run pulls it again from there: there is no resume offset (ADR-0034)."""
PAGE_TIMEOUT_S = 15.0
"""A page not answered in this long is cancelled and its range cut short, so a hung paybill leaves the rest of the
budget to the ones after it. It is above the HTTP client's 10 s read limit, so it ends only a page that limit lets
run on, such as one answered a little at a time, or a source with no limit of its own."""
VERIFY_REPEATS = 10
"""Calls of `billing.job_verify_receipts` in one run at most, each a page of accounts."""
COUNTS = (
    "ranges",
    "pulled",
    "cut_short",
    "pull_failed",
    "pages",
    "stored",
    "seen",
    "conflicting",
    "refused",
    "verified",
    "failed",
    "set_aside",
)


class StatementPull:
    """One run: every range `billing.pull_window` lists, quickest on the last run first and stuck ones last, then
    `billing.job_verify_receipts` while a page fills. The ranges share one budget rather than splitting it, so a
    range that needs most of it still finishes: one cut short goes last on the next run, and one never reached goes
    first, so the paybills take turns when they need more than one run. A range that fails or is cut short is left
    unmarked and logged, and the next range still runs; ops pages on `statement_pull_late_30m` when a paybill stays
    unmarked."""

    def __init__(self, billing: BillingJobs, source: StatementSource, clock: Clock, page: int):
        self.billing = billing
        self.source = source
        self.clock = clock
        self.page = page
        self.took: dict[str, float] = {}
        """Seconds each paybill's range took on its last run, so one starved of time goes first on the next."""
        self.stuck: set[str] = set()
        """Paybills whose pull on the last run failed or had a page not answered within `PAGE_TIMEOUT_S`. They go
        after the rest on the next, so their wait cannot take the first seconds of every run from a paybill still
        moving. One the last run never asked is not in it and goes first by its time, so a paybill that needs the
        whole budget cannot keep it from being asked again."""

    async def run(self, stop: asyncio.Event) -> dict[str, int]:
        tally: Counter[str] = Counter()
        deadline = self.clock.monotonic() + PULL_BUDGET_S
        stuck, self.stuck = self.stuck, set()
        ranges = sorted(
            await self.billing.pull_window(),
            key=lambda r: (r.shortcode in stuck, self.took.get(r.shortcode, 0.0)),
        )
        took: dict[str, float] = {}
        for r in ranges:
            if stop.is_set():
                break
            tally["ranges"] += 1
            began = self.clock.monotonic()
            tally[await self.pull(r, deadline, stop, tally)] += 1
            took[r.shortcode] = self.clock.monotonic() - began
        self.took = took
        for _ in range(VERIFY_REPEATS):
            if stop.is_set():
                break
            run = await self.billing.verify_receipts(self.page)
            tally.update(verified=run.verified, failed=run.failed, set_aside=run.set_aside)
            if run.verified + run.failed + run.set_aside < self.page:
                break
        return {k: tally[k] for k in COUNTS}

    async def pull(self, r: PullRange, deadline: float, stop: asyncio.Event, tally: Counter[str]) -> str:
        """One range: each page stored as it comes, in at most `STATEMENT_PAGE_MAX` lines a call, in whatever order
        the pages come; the mark moves to the range's end only after its last page. No page is asked for from
        `deadline`, and one not answered within `PAGE_TIMEOUT_S` is cancelled."""
        offset: int | None = 0
        pages = refused = conflicting = 0
        try:
            async with asyncio.timeout(None) as within:
                while offset is not None:
                    if stop.is_set() or self.clock.monotonic() >= deadline:
                        return _cut_short(r, pages)
                    within.reschedule(asyncio.get_running_loop().time() + PAGE_TIMEOUT_S)
                    page = await self.source.pull(r.shortcode, r.start_at, r.end_at, offset)
                    within.reschedule(None)
                    pages += 1
                    refused += page.refused
                    for i in range(0, len(page.lines), STATEMENT_PAGE_MAX):
                        lines = page.lines[i : i + STATEMENT_PAGE_MAX]
                        stored = await self.billing.statement_record(r.shortcode, lines)
                        tally.update(stored=stored.stored, seen=stored.seen, conflicting=stored.conflicting)
                        conflicting += stored.conflicting
                    if page.next_offset is not None and page.next_offset <= offset:
                        raise PaymentPermanent("pull_offset_stalled", "the next page would not move past this one")
                    offset = page.next_offset
                await self.billing.statement_pulled(r.shortcode, r.end_at)
            return "pulled"
        except Exception as e:
            self.stuck.add(r.shortcode)
            if within.expired():
                return _cut_short(r, pages)
            log.log(
                logging.WARNING if transient(e) else logging.ERROR,
                "pull failed",
                extra={
                    "event": "billing.pull_failed",
                    "shortcode": r.shortcode,
                    "error": error_code(e),
                    "transient": transient(e),
                    "pages": pages,
                },
            )
            return "pull_failed"
        finally:
            tally.update(pages=pages, refused=refused)
            if refused or conflicting:
                log.warning(
                    "statement lines refused or conflicting",
                    extra={
                        "event": "billing.pull_lines",
                        "shortcode": r.shortcode,
                        "refused": refused,
                        "conflicting": conflicting,
                    },
                )


def _cut_short(r: PullRange, pages: int) -> str:
    log.warning("pull cut short", extra={"event": "billing.pull_truncated", "shortcode": r.shortcode, "pages": pages})
    return "cut_short"
