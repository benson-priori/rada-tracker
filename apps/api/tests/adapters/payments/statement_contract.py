import dataclasses
from datetime import UTC, datetime, timedelta
from typing import Protocol

import pytest

from rada.adapters.payments.port import (
    PULL_SPAN,
    PaymentPermanent,
    PaymentTemporary,
    StatementLine,
    StatementSource,
)
from tests.adapters.payments.contract import AT_UTC, SHORTCODE, TRANS_ID

START = datetime(2026, 10, 16, 10, 0, tzinfo=UTC)
END = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
SECOND = "RKJ3HD7Q1A"
SECOND_AT = datetime(2026, 10, 16, 11, 10, tzinfo=UTC)


class StatementHarness(Protocol):
    source: StatementSource
    unreadable: int
    """How many rows of the `two_pages` scenario the source cannot read."""

    def arrange(self, scenario: str) -> None: ...

    def finish(self) -> None: ...


async def pull_all(source: StatementSource, start: datetime = START, end: datetime = END):
    lines, refused, offset, pages = [], 0, 0, 0
    while offset is not None:
        page = await source.pull(SHORTCODE, start, end, offset)
        lines += page.lines
        refused += page.refused
        offset = page.next_offset
        pages += 1
    return lines, refused, pages


class StatementSourceContract:
    """`two_pages` holds two readable payments in the window: `TRANS_ID`, KSh 1,500 at `AT_UTC` for account
    482918, and `SECOND`, KSh 250,000 at `SECOND_AT` for account 707074. `pull_temporary` fails the first query."""

    @pytest.fixture(autouse=True)
    def _finish(self, harness: StatementHarness):
        yield
        harness.finish()

    async def test_pull_reads_every_page_until_an_empty_one(self, harness: StatementHarness):
        harness.arrange("two_pages")
        lines, refused, pages = await pull_all(harness.source)
        assert [line.trans_id for line in lines] == [TRANS_ID, SECOND] and pages == 2
        first, second = lines
        assert first.amount_cents == 150_000 and first.trx_at == AT_UTC and first.trx_at.tzinfo is UTC
        assert first.bill_ref == "482918" and first.kind == "c2b-pay-bill-debit"
        assert second.amount_cents == 25_000_000 and second.trx_at == SECOND_AT and second.bill_ref == "707074"
        assert second.kind == "c2b-pay-bill-debit"
        assert refused == harness.unreadable, "a row that cannot be read is counted, never guessed at"

    async def test_a_line_keeps_no_phone_number_or_name(self, harness: StatementHarness):
        harness.arrange("two_pages")
        lines, _, _ = await pull_all(harness.source)
        assert {f.name for f in dataclasses.fields(StatementLine)} == {
            "trans_id",
            "amount_cents",
            "trx_at",
            "bill_ref",
            "kind",
        }
        assert "722000000" not in repr(lines) and "UAT2" not in repr(lines)

    @pytest.mark.parametrize(
        "start, end, offset, code",
        [
            (END, START, 0, "pull_window_invalid"),
            (START, START, 0, "pull_window_invalid"),
            (START.replace(tzinfo=None), END, 0, "pull_window_invalid"),
            (START, END.replace(tzinfo=None), 0, "pull_window_invalid"),
            (START, START + PULL_SPAN + timedelta(seconds=1), 0, "pull_window_invalid"),
            ("2026-10-16", END, 0, "pull_window_invalid"),
            (START, END, -1, "pull_offset_invalid"),
            (START, END, True, "pull_offset_invalid"),
            (START, END, 2.0, "pull_offset_invalid"),
        ],
    )
    async def test_pull_refuses_a_bad_window_before_calling_the_provider(
        self, harness: StatementHarness, start, end, offset, code
    ):
        harness.arrange("none")
        with pytest.raises(PaymentPermanent) as e:
            await harness.source.pull(SHORTCODE, start, end, offset)
        assert e.value.code == code

    async def test_pull_refuses_a_bad_shortcode_before_calling_the_provider(self, harness: StatementHarness):
        harness.arrange("none")
        with pytest.raises(PaymentPermanent) as e:
            await harness.source.pull("12", START, END)
        assert e.value.code == "invalid_shortcode"

    async def test_a_temporary_failure_is_temporary(self, harness: StatementHarness):
        harness.arrange("pull_temporary")
        with pytest.raises(PaymentTemporary):
            await harness.source.pull(SHORTCODE, START, END)
