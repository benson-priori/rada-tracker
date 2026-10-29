import json
from datetime import UTC, datetime, timedelta

import pytest

from rada.adapters.clock.fake import FakeClock
from rada.adapters.errors import AdapterConfigError
from rada.adapters.payments import FakePaymentSource, daraja as dj, select_statement_source
from rada.adapters.payments.decorators import RetryingStatementSource
from rada.adapters.payments.port import PULL_SPAN, PaymentPermanent, PaymentTemporary, check_pull_window
from rada.adapters.retry import RetryPolicy
from rada.core.settings import Settings
from tests.adapters.payments.contract import SHORTCODE, TRANS_ID
from tests.adapters.payments.statement_contract import END, START, StatementSourceContract
from tests.adapters.payments.test_daraja import CASSETTES, PULL_CALLBACK, _scrub_statement_rows, make_source
from tests.adapters.replay import SCRUBBED, RecordingTransport, ReplayTransport


def two_pages() -> ReplayTransport:
    t = ReplayTransport()
    t.load(CASSETTES / "pull_two_pages.json")
    return t


class DarajaStatementHarness:
    unreadable = 1

    def __init__(self) -> None:
        self.transport = ReplayTransport()
        self.source = make_source(self.transport)

    def arrange(self, scenario: str) -> None:
        if scenario == "none":
            return
        self.transport = two_pages()
        if scenario == "pull_temporary":
            self.transport.queue[1]["response"] = {"raise": "ReadTimeout"}
            del self.transport.queue[2]
        self.source = make_source(self.transport)

    def finish(self) -> None:
        assert self.transport.exhausted(), f"cassette not fully consumed: {len(self.transport.queue)} left"


class TestDarajaStatement(StatementSourceContract):
    @pytest.fixture
    def harness(self) -> DarajaStatementHarness:
        return DarajaStatementHarness()


async def test_the_query_goes_out_as_nairobi_wall_clock_time_and_counts_unreadable_rows():
    t = two_pages()
    src = make_source(t)
    page = await src.pull(SHORTCODE, START, END)
    assert page.next_offset == 3, "the next offset counts every row returned, unreadable ones included"
    assert src.pull_refused == 1 and [line.trans_id for line in page.lines] == [TRANS_ID, "RKJ3HD7Q1A"]
    await src.pull(SHORTCODE, START, END, 3)
    assert t.exhausted()


async def test_a_lost_answer_to_the_query_is_temporary_and_asked_again():
    t = two_pages()
    t.queue[1]["response"] = {"raise": "ReadTimeout"}
    t.queue[2]["request"]["json"]["OffSetValue"] = "0"
    clock = FakeClock()
    src = RetryingStatementSource(make_source(t, clock), RetryPolicy(jitter=0), clock)
    page = await src.pull(SHORTCODE, START, END)
    assert page.lines == () and page.next_offset is None and t.exhausted()


@pytest.mark.parametrize(
    "code, response, expected",
    [
        ("1002", None, "pull_rejected"),
        ("0", None, "pull_rejected"),
        ("1000", {"not": "a list"}, "bad_pull_response"),
        ("1000", "missing", "bad_pull_response"),
    ],
)
async def test_any_other_answer_is_permanent_and_never_an_empty_statement(code, response, expected):
    t = two_pages()
    body = t.queue[1]["response"]["json"]
    body["ResponseCode"] = code
    if response == "missing":
        del body["Response"]
    elif response is not None:
        body["Response"] = response
    del t.queue[2]
    with pytest.raises(PaymentPermanent) as e:
        await make_source(t).pull(SHORTCODE, START, END)
    assert e.value.code == expected


async def test_a_flat_response_list_is_read_like_the_nested_one():
    t = two_pages()
    body = t.queue[1]["response"]["json"]
    body["Response"] = body["Response"][0]
    del t.queue[2]
    page = await make_source(t).pull(SHORTCODE, START, END)
    assert len(page.lines) == 2 and page.refused == 1


@pytest.mark.parametrize(
    "row",
    [
        {"amount": "-10.00"},
        {"amount": "1e3"},
        {"amount": None},
        {"trxDate": "2026-10-16"},
        {"trxDate": "yesterday"},
        {"trxDate": None},
        {"trxDate": "2026-10-24T11:05:09Z"},
        {"trxDate": "2025-10-16T11:05:09Z"},
        {"transactionId": "RKJ 3HD7Q0P"},
        {"transactionId": "x" * 40},
    ],
)
async def test_a_row_the_parser_cannot_read_is_refused_not_guessed(row):
    t = two_pages()
    rows = t.queue[1]["response"]["json"]["Response"][0]
    rows[0] |= row
    del t.queue[2]
    page = await make_source(t).pull(SHORTCODE, START, END)
    assert [line.trans_id for line in page.lines] == ["RKJ3HD7Q1A"] and page.refused == 2


@pytest.mark.parametrize("shift", [-dj.PULL_LINE_SLACK, dj.PULL_LINE_SLACK])
async def test_a_line_just_outside_the_range_asked_for_is_kept_up_to_the_slack(shift):
    t = two_pages()
    rows = t.queue[1]["response"]["json"]["Response"][0]
    rows[0]["trxDate"] = ((START if shift < timedelta(0) else END) + shift).isoformat()
    del t.queue[2]
    page = await make_source(t).pull(SHORTCODE, START, END)
    assert TRANS_ID in [line.trans_id for line in page.lines] and page.refused == 1


async def test_the_same_provider_row_written_differently_maps_to_the_identical_line():
    """Pull windows overlap, so each row is mapped again on the next pull. A line that came out different would read
    as a conflict in the database and hold every receipt in the overlap."""
    t = two_pages()
    del t.queue[2]
    first = (await make_source(t).pull(SHORTCODE, START, END)).lines
    t = two_pages()
    del t.queue[2]
    rows = t.queue[1]["response"]["json"]["Response"][0]
    rows[0] |= {
        "transactionId": "rkj3hd7q0p",
        "trxDate": "2026-10-16T14:05:09.000+03:00",
        "transactiontype": " C2B-PAY-BILL-DEBIT ",
        "billreference": "  482918 ",
        "amount": "1500",
    }
    rows[1] |= {
        "transactionId": "RKJ3HD7Q1A",
        "trxDate": "2026-10-16T11:10:00Z",
        "billreference": "707074",
        "amount": "250000.00",
    }
    again = (await make_source(t).pull(SHORTCODE, START, END)).lines
    assert len(first) == 2 and again == first


async def test_an_unknown_transaction_type_is_kept_as_unknown():
    t = two_pages()
    t.queue[1]["response"]["json"]["Response"][0][0]["transactiontype"] = "c2b;drop table"
    del t.queue[2]
    page = await make_source(t).pull(SHORTCODE, START, END)
    assert page.lines[0].kind == "unknown"


async def test_registration_accepts_new_and_already_registered_and_sends_the_254_form():
    t = ReplayTransport()
    t.load(CASSETTES / "pull_register_ok.json")
    src = make_source(t)
    first = await src.pull_register(SHORTCODE, "0722 000 000", PULL_CALLBACK)
    assert first == dj.PullRegistration(SHORTCODE, "feb5e3f2-fbc-4745-844c-ee37b546f627", False)
    again = await src.pull_register(SHORTCODE, "+254722000000", PULL_CALLBACK)
    assert again.already is True and t.exhausted()


async def test_registration_refused_by_the_provider_is_permanent():
    t = ReplayTransport()
    t.load(CASSETTES / "pull_register_ok.json")
    t.queue[1]["response"]["json"]["ResponseStatus"] = "1002"
    del t.queue[2]
    with pytest.raises(PaymentPermanent) as e:
        await make_source(t).pull_register(SHORTCODE, "254722000000", PULL_CALLBACK)
    assert e.value.code == "pull_register_rejected" and e.value.detail == {"response_status": "1002"}


@pytest.mark.parametrize(
    "number, url, code",
    [
        ("0722 000 00", PULL_CALLBACK, "invalid_nominated_number"),
        ("255722000000", PULL_CALLBACK, "invalid_nominated_number"),
        ("0622000000", PULL_CALLBACK, "invalid_nominated_number"),
        ("", PULL_CALLBACK, "invalid_nominated_number"),
        ("0722000000", "https://api.rada.priori.co.ke/mpesa/pull/x", "invalid_callback_url"),
        ("0722000000", "http://api.rada.priori.co.ke/payments/pull/x", "invalid_callback_url"),
    ],
)
async def test_registration_refuses_a_bad_number_or_url_without_calling_the_provider(number, url, code):
    t = ReplayTransport()
    src = make_source(t)
    with pytest.raises(PaymentPermanent) as e:
        await src.pull_register(SHORTCODE, number, url)
    assert e.value.code == code and t.played == [] and src.token_fetches == 0


def test_a_window_of_exactly_48_hours_is_allowed():
    check_pull_window(START, START + PULL_SPAN, 0)
    check_pull_window(START, START + timedelta(microseconds=1), 10_000_000)
    with pytest.raises(PaymentPermanent):
        check_pull_window(START, END, 10_000_001)


def test_trx_date_with_no_offset_is_nairobi_time_and_with_one_is_as_given():
    assert dj._pull_trx_at("2026-10-16 14:05:09") == datetime(2026, 10, 16, 11, 5, 9, tzinfo=UTC)
    assert dj._pull_trx_at("2026-10-16T11:05:09Z") == datetime(2026, 10, 16, 11, 5, 9, tzinfo=UTC)
    assert dj._pull_trx_at("2026-10-16T14:05:09+03:00") == datetime(2026, 10, 16, 11, 5, 9, tzinfo=UTC)


async def test_the_statement_source_follows_the_payment_sources():
    daraja = Settings(
        payment_sources=["fake", "daraja"],
        daraja_consumer_key="k-not-real",
        daraja_consumer_secret="s-not-real",
        _env_file=None,
    )
    chosen = select_statement_source(daraja)
    assert isinstance(chosen, RetryingStatementSource) and chosen.name == "daraja"
    assert select_statement_source(Settings(payment_sources=["fake"], _env_file=None)).name == "fake"
    with pytest.raises(AdapterConfigError) as e:
        select_statement_source(Settings(payment_sources=["sms_forwarder"], _env_file=None))
    assert e.value.code == "missing_setting"
    await chosen.inner.aclose()  # type: ignore[attr-defined]


def test_a_pull_recording_keeps_no_payer_number():
    t = RecordingTransport()
    t.interactions = [two_pages().queue[1], {"request": {}, "response": {"status": 500, "text": "oops"}}]
    _scrub_statement_rows(t)
    rows = t.interactions[0]["response"]["json"]["Response"][0]
    assert {row["msisdn"] for row in rows} == {SCRUBBED} and "722000000" not in json.dumps(t.interactions)


async def test_the_retrying_wrapper_gives_up_after_its_attempts():
    src = FakePaymentSource()
    src.fail_next("temporary", 3)
    clock = FakeClock()
    with pytest.raises(PaymentTemporary):
        await RetryingStatementSource(src, RetryPolicy(jitter=0), clock).pull(SHORTCODE, START, END)
