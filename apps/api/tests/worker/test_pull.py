import asyncio
import logging
from datetime import timedelta

import pytest

from rada.adapters.clock import FakeClock, SystemClock
from rada.adapters.payments import FakePaymentSource, PaymentTemporary, StatementLine, StatementPage
from rada.billing.models import PullRange, StatementStored, VerifyRun
from rada.core.errors import Invalid
from rada.worker.pull import PULL_BUDGET_S, VERIFY_REPEATS, StatementPull
from tests.worker.support import AT, records

PAYBILL = "5123456"
OTHER = "5123457"
START = AT - timedelta(hours=2)


class Billing:
    """`BillingJobs` as the loop calls it: the ranges given, each call recorded, the answers scripted."""

    def __init__(self, ranges=(), verify=(), refuse=None, conflicting=0):
        self.ranges = list(ranges)
        self.verify = list(verify)
        self.refuse = refuse
        self.conflicting = conflicting
        self.calls = []

    async def pull_window(self, as_of=None):
        self.calls.append(("pull_window",))
        return self.ranges

    async def statement_record(self, shortcode, lines):
        self.calls.append(("statement_record", shortcode, len(lines)))
        if self.refuse is not None:
            raise self.refuse
        return StatementStored(stored=len(lines) - self.conflicting, seen=0, conflicting=self.conflicting)

    async def statement_pulled(self, shortcode, through):
        self.calls.append(("statement_pulled", shortcode, through))
        return through

    async def verify_receipts(self, limit=50, as_of=None):
        self.calls.append(("verify_receipts", limit))
        return self.verify.pop(0) if self.verify else VerifyRun(verified=0, failed=0, set_aside=0)

    def named(self, fn):
        return [c[1:] for c in self.calls if c[0] == fn]


class Paced:
    """A statement source whose every page takes `seconds` on the clock, and that may set `stop` after a page."""

    def __init__(self, inner, clock, seconds=0.0, stop=None):
        self.inner, self.clock, self.seconds, self.stop = inner, clock, seconds, stop
        self.asked = []

    async def pull(self, shortcode, start, end, offset=0):
        self.asked.append((shortcode, offset))
        self.clock.advance(self.seconds)
        page = await self.inner.pull(shortcode, start, end, offset)
        if self.stop is not None:
            self.stop.set()
        return page


class Slow:
    """A statement source that answers each pull for `shortcode` after the next of `delays` in real seconds, or never
    for None, and passes every other pull on at once."""

    def __init__(self, inner, shortcode, *delays):
        self.inner, self.shortcode, self.delays = inner, shortcode, list(delays)
        self.asked = []

    async def pull(self, shortcode, start, end, offset=0):
        self.asked.append((shortcode, offset))
        if shortcode == self.shortcode:
            delay = self.delays.pop(0)
            if delay is None:
                await asyncio.Event().wait()
            await asyncio.sleep(delay)
        return await self.inner.pull(shortcode, start, end, offset)


class Stuck:
    """A statement source whose every pull for `shortcode` takes `seconds` on the clock and then fails with `error`,
    or with no error is never answered, and that passes every other pull on."""

    def __init__(self, inner, clock, shortcode, seconds, error=None):
        self.inner, self.clock, self.shortcode, self.seconds, self.error = inner, clock, shortcode, seconds, error
        self.asked = []

    async def pull(self, shortcode, start, end, offset=0):
        self.asked.append((shortcode, offset))
        if shortcode != self.shortcode:
            return await self.inner.pull(shortcode, start, end, offset)
        self.clock.advance(self.seconds)
        if self.error is not None:
            raise self.error
        await asyncio.Event().wait()


class Fixed:
    """A statement source that answers every pull with the same page."""

    def __init__(self, page):
        self.page = page

    async def pull(self, shortcode, start, end, offset=0):
        return self.page


def statement(n, shortcode=PAYBILL, page_size=1000):
    src = FakePaymentSource()
    src.page_size = page_size
    for i in range(n):
        src.post_to_statement(shortcode, f"TJN{i:07d}", 150_000, AT - timedelta(minutes=30), "123456")
    return src


def loop(billing, source, clock=None):
    return StatementPull(billing, source, clock or FakeClock(AT), 50)


async def test_a_range_is_stored_page_by_page_in_chunks_of_the_cap_then_marked_then_the_receipts_verified():
    billing = Billing([PullRange(PAYBILL, START, AT)])
    counts = await loop(billing, statement(2600, page_size=2500)).run(asyncio.Event())
    assert billing.calls == [
        ("pull_window",),
        ("statement_record", PAYBILL, 1000),
        ("statement_record", PAYBILL, 1000),
        ("statement_record", PAYBILL, 500),
        ("statement_record", PAYBILL, 100),
        ("statement_pulled", PAYBILL, AT),
        ("verify_receipts", 50),
    ]
    assert counts == {
        "ranges": 1,
        "pulled": 1,
        "cut_short": 0,
        "pull_failed": 0,
        "pages": 3,
        "stored": 2600,
        "seen": 0,
        "conflicting": 0,
        "refused": 0,
        "verified": 0,
        "failed": 0,
        "set_aside": 0,
    }


async def test_nothing_to_pull_while_verification_is_off_still_runs_the_verification_job():
    billing = Billing([])
    counts = await loop(billing, statement(0)).run(asyncio.Event())
    assert billing.calls == [("pull_window",), ("verify_receipts", 50)]
    assert counts["ranges"] == 0


@pytest.mark.parametrize(
    ("kind", "level", "transient"), [("temporary", logging.WARNING, True), ("permanent", logging.ERROR, False)]
)
async def test_a_failed_pull_leaves_its_range_unmarked_and_the_next_range_and_the_verification_still_run(
    caplog, kind, level, transient
):
    src = statement(3)
    src.post_to_statement(OTHER, "TJO0000001", 150_000, AT - timedelta(minutes=30), "123456")
    src.fail_next(kind)
    billing = Billing([PullRange(PAYBILL, START, AT), PullRange(OTHER, START, AT)])
    counts = await loop(billing, src).run(asyncio.Event())
    assert billing.named("statement_pulled") == [(OTHER, AT)]
    assert billing.named("verify_receipts") == [(50,)]
    assert (counts["pulled"], counts["pull_failed"]) == (1, 1)
    [r] = records(caplog, "billing.pull_failed")
    assert (r.levelno, r.shortcode, r.error, r.transient, r.pages) == (level, PAYBILL, f"fake_{kind}", transient, 0)


async def test_a_page_the_database_refuses_stores_nothing_more_and_leaves_the_range_unmarked(caplog):
    billing = Billing([PullRange(PAYBILL, START, AT)], refuse=Invalid("bad page", code="lines_invalid"))
    counts = await loop(billing, statement(3)).run(asyncio.Event())
    assert billing.named("statement_record") == [(PAYBILL, 3)]
    assert billing.named("statement_pulled") == []
    assert counts["pull_failed"] == 1
    [r] = records(caplog, "billing.pull_failed")
    assert (r.levelno, r.error) == (logging.ERROR, "lines_invalid")


async def test_no_page_is_asked_for_once_the_budget_is_spent_and_a_range_cut_short_keeps_its_old_mark(caplog):
    clock = FakeClock(AT)
    src = Paced(statement(5, page_size=2), clock, seconds=PULL_BUDGET_S)
    billing = Billing([PullRange(PAYBILL, START, AT), PullRange(OTHER, START, AT)])
    counts = await loop(billing, src, clock).run(asyncio.Event())
    assert src.asked == [(PAYBILL, 0)]
    assert billing.named("statement_record") == [(PAYBILL, 2)]
    assert billing.named("statement_pulled") == []
    assert billing.named("verify_receipts") == [(50,)]
    assert (counts["cut_short"], counts["pages"]) == (2, 1)
    assert [(r.shortcode, r.pages) for r in records(caplog, "billing.pull_truncated")] == [(PAYBILL, 1), (OTHER, 0)]


async def test_a_hung_page_is_cancelled_at_the_page_timeout_and_the_next_paybill_is_pulled_in_the_same_run(
    caplog, monkeypatch
):
    monkeypatch.setattr("rada.worker.pull.PULL_BUDGET_S", 0.2)
    monkeypatch.setattr("rada.worker.pull.PAGE_TIMEOUT_S", 0.1)
    src = Slow(statement(1, shortcode=OTHER), PAYBILL, None)
    billing = Billing([PullRange(PAYBILL, START, AT), PullRange(OTHER, START, AT)])
    async with asyncio.timeout(5):
        counts = await StatementPull(billing, src, SystemClock(), 50).run(asyncio.Event())
    assert billing.named("statement_pulled") == [(OTHER, AT)]
    assert billing.named("verify_receipts") == [(50,)]
    assert (counts["cut_short"], counts["pulled"]) == (1, 1)
    assert [(r.shortcode, r.pages) for r in records(caplog, "billing.pull_truncated")] == [(PAYBILL, 0)]


async def test_a_paybill_cut_short_goes_last_on_the_next_run(monkeypatch):
    monkeypatch.setattr("rada.worker.pull.PULL_BUDGET_S", 0.2)
    monkeypatch.setattr("rada.worker.pull.PAGE_TIMEOUT_S", 0.1)
    src = Slow(statement(1, shortcode=OTHER), PAYBILL, None, 0.05)
    billing = Billing([PullRange(PAYBILL, START, AT), PullRange(OTHER, START, AT)])
    pull = StatementPull(billing, src, SystemClock(), 50)
    async with asyncio.timeout(5):
        await pull.run(asyncio.Event())
        src.asked.clear()
        counts = await pull.run(asyncio.Event())
    assert src.asked == [(OTHER, 0), (OTHER, 1), (PAYBILL, 0)]
    assert billing.named("statement_pulled") == [(OTHER, AT), (OTHER, AT), (PAYBILL, AT)]
    assert (counts["cut_short"], counts["pulled"]) == (0, 2)


async def test_two_paybills_each_needing_most_of_the_budget_are_both_marked_within_two_runs():
    clock = FakeClock(AT)
    inner = statement(10, page_size=1)
    for i in range(10):
        inner.post_to_statement(OTHER, f"TJO{i:07d}", 150_000, AT - timedelta(minutes=30), "123456")
    src = Paced(inner, clock, seconds=PULL_BUDGET_S / 15)
    billing = Billing([PullRange(PAYBILL, START, AT), PullRange(OTHER, START, AT)])
    pull = loop(billing, src, clock)
    for _ in range(2):
        await pull.run(asyncio.Event())
    assert sorted(c[0] for c in billing.named("statement_pulled")) == [PAYBILL, OTHER]


@pytest.mark.parametrize("error", [PaymentTemporary("read_timeout", "no answer in time"), None], ids=["fails", "hangs"])
async def test_a_paybill_whose_page_fails_or_hangs_goes_after_one_still_moving_even_one_that_took_longer(
    monkeypatch, error
):
    monkeypatch.setattr("rada.worker.pull.PAGE_TIMEOUT_S", 0.05)
    clock = FakeClock(AT)
    paced = Paced(statement(8, shortcode=OTHER, page_size=1), clock, seconds=PULL_BUDGET_S / 10)
    src = Stuck(paced, clock, PAYBILL, PULL_BUDGET_S / 3, error)
    billing = Billing([PullRange(PAYBILL, START, AT), PullRange(OTHER, START, AT)])
    pull = loop(billing, src, clock)
    async with asyncio.timeout(5):
        await pull.run(asyncio.Event())
        assert billing.named("statement_pulled") == []
        src.asked.clear()
        counts = await pull.run(asyncio.Event())
    assert src.asked == [(OTHER, i) for i in range(9)] + [(PAYBILL, 0)]
    assert billing.named("statement_pulled") == [(OTHER, AT)]
    assert (counts["pulled"], counts["cut_short" if error is None else "pull_failed"]) == (1, 1)


async def test_a_stuck_paybill_goes_by_its_time_again_once_a_page_of_it_is_answered():
    clock = FakeClock(AT)
    paced = Paced(statement(8, shortcode=OTHER, page_size=1), clock, seconds=PULL_BUDGET_S / 10)
    src = Stuck(paced, clock, PAYBILL, PULL_BUDGET_S / 3, PaymentTemporary("read_timeout", "no answer in time"))
    billing = Billing([PullRange(PAYBILL, START, AT), PullRange(OTHER, START, AT)])
    pull = loop(billing, src, clock)
    await pull.run(asyncio.Event())
    src.shortcode = None
    for _ in range(2):
        src.asked.clear()
        await pull.run(asyncio.Event())
    assert src.asked[0] == (PAYBILL, 0)


async def test_a_stuck_paybill_behind_one_that_needs_more_than_the_budget_is_still_asked_and_marked_once_it_answers():
    clock = FakeClock(AT)
    paced = Paced(statement(40, shortcode=OTHER, page_size=1), clock, seconds=PULL_BUDGET_S / 10)
    src = Stuck(paced, clock, PAYBILL, PULL_BUDGET_S / 3, PaymentTemporary("read_timeout", "no answer in time"))
    billing = Billing([PullRange(PAYBILL, START, AT), PullRange(OTHER, START, AT)])
    pull = loop(billing, src, clock)
    await pull.run(asyncio.Event())
    src.shortcode = None
    for _ in range(2):
        await pull.run(asyncio.Event())
    assert billing.named("statement_pulled") == [(PAYBILL, AT)]


async def test_a_stop_asks_for_no_more_pages_marks_nothing_and_skips_the_verification():
    stop = asyncio.Event()
    clock = FakeClock(AT)
    src = Paced(statement(5, page_size=2), clock, stop=stop)
    billing = Billing([PullRange(PAYBILL, START, AT), PullRange(OTHER, START, AT)])
    counts = await loop(billing, src, clock).run(stop)
    assert src.asked == [(PAYBILL, 0)]
    assert billing.named("statement_pulled") == []
    assert billing.named("verify_receipts") == []
    assert (counts["ranges"], counts["cut_short"]) == (1, 1)


async def test_a_page_that_does_not_move_the_offset_fails_the_range_instead_of_looping(caplog):
    page = StatementPage((StatementLine("TJN0000001", 150_000, AT, "123456", "pay bill online"),), 0)
    billing = Billing([PullRange(PAYBILL, START, AT)])
    counts = await loop(billing, Fixed(page)).run(asyncio.Event())
    assert billing.named("statement_pulled") == []
    assert counts["pull_failed"] == 1
    assert records(caplog, "billing.pull_failed")[0].error == "pull_offset_stalled"


async def test_refused_and_conflicting_lines_are_counted_and_logged_with_their_paybill(caplog):
    lines = tuple(StatementLine(f"TJN000000{i}", 150_000, AT, "123456", "pay bill online") for i in range(3))
    pages = iter([StatementPage(lines, 5, refused=2), StatementPage((), None)])

    class Source:
        async def pull(self, shortcode, start, end, offset=0):
            return next(pages)

    billing = Billing([PullRange(PAYBILL, START, AT)], conflicting=1)
    counts = await loop(billing, Source()).run(asyncio.Event())
    assert billing.named("statement_pulled") == [(PAYBILL, AT)]
    assert (counts["stored"], counts["conflicting"], counts["refused"]) == (2, 1, 2)
    [r] = records(caplog, "billing.pull_lines")
    assert (r.shortcode, r.refused, r.conflicting) == (PAYBILL, 2, 1)


async def test_the_verification_repeats_while_a_page_fills_and_stops_on_a_short_one():
    full = VerifyRun(verified=30, failed=10, set_aside=10)
    billing = Billing([], verify=[full, VerifyRun(verified=50, failed=0, set_aside=0), VerifyRun(3, 0, 0), full])
    counts = await loop(billing, statement(0)).run(asyncio.Event())
    assert billing.named("verify_receipts") == [(50,)] * 3
    assert (counts["verified"], counts["failed"], counts["set_aside"]) == (83, 10, 10)


async def test_the_verification_is_called_at_most_its_repeats_in_one_run():
    billing = Billing([], verify=[VerifyRun(verified=50, failed=0, set_aside=0)] * (VERIFY_REPEATS + 3))
    await loop(billing, statement(0)).run(asyncio.Event())
    assert len(billing.named("verify_receipts")) == VERIFY_REPEATS
