from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pytest

from rada.adapters.clock.fake import FakeClock
from rada.adapters.payments.fake import FakePaymentSource
from rada.adapters.payments.port import PaymentPermanent, PaymentTemporary
from tests.adapters.payments.contract import AT_UTC, SHORTCODE, TRANS_ID, PaymentSourceContract
from tests.adapters.payments.statement_contract import (
    END,
    SECOND,
    SECOND_AT,
    START,
    StatementSourceContract,
    pull_all,
)


class FakeHarness:
    good_ip = "127.0.0.1"
    bad_ip = "41.90.1.2"

    def __init__(self) -> None:
        self.source = FakePaymentSource(clock=FakeClock(AT_UTC))

    def arrange(self, scenario: str) -> None:
        if scenario == "register_temporary":
            self.source.fail_next("temporary")
        elif scenario == "register_permanent":
            self.source.fail_next("permanent")
        elif scenario == "healthcheck_unhealthy":
            self.source.healthy = False
        elif scenario == "healthcheck_ok":
            self.source.healthy = True

    def confirmation(self, **overrides: Any) -> Mapping[str, Any]:
        raw = self.source.generate(
            SHORTCODE, 150_000, account_ref="kda  123x", payer_name="John  Doe", at=AT_UTC, trans_id=TRANS_ID
        )
        raw["payer_name"] = "JOHN DOE"
        for key, value in overrides.items():
            raw[
                {"amount": "amount", "trans_id": "trans_id", "trans_time": "trans_time", "shortcode": "shortcode"}[key]
            ] = value
        return raw

    def status_result(self, trans_id: str, state: str) -> Mapping[str, Any]:
        return {"trans_id": trans_id, "state": state, "amount": "1500.00", "query_ref": "fake-q-1"}

    def finish(self) -> None:
        pass


class TestFakePaymentSource(PaymentSourceContract):
    @pytest.fixture
    def harness(self) -> FakeHarness:
        return FakeHarness()


class FakeStatementHarness:
    unreadable = 0

    def __init__(self) -> None:
        self.source = FakePaymentSource(clock=FakeClock(AT_UTC))

    def arrange(self, scenario: str) -> None:
        self.source = FakePaymentSource(clock=FakeClock(AT_UTC))
        if scenario == "two_pages":
            self.source.page_size = 2
            self.source.post_to_statement(SHORTCODE, TRANS_ID, 150_000, AT_UTC, "482918")
            self.source.post_to_statement(SHORTCODE, SECOND, 25_000_000, SECOND_AT, "707074")
        elif scenario == "pull_temporary":
            self.source.fail_next("temporary")

    def finish(self) -> None:
        pass


class TestFakeStatementSource(StatementSourceContract):
    @pytest.fixture
    def harness(self) -> FakeStatementHarness:
        return FakeStatementHarness()


async def test_generated_money_shows_on_the_statement_and_a_forgery_does_not():
    src = FakePaymentSource(clock=FakeClock(AT_UTC))
    real = src.generate(SHORTCODE, 150_000, account_ref="482918")
    forged = src.generate(SHORTCODE, 150_000, account_ref="482918", on_statement=False)
    src.generate("600987", 500, account_ref="482918")
    src.post_to_statement(SHORTCODE, "EARLY00001", 100, START.replace(hour=9))
    lines, refused, _ = await pull_all(src)
    assert [line.trans_id for line in lines] == [real["trans_id"]] and refused == 0
    assert forged["trans_id"] not in {line.trans_id for line in lines}
    assert lines[0].bill_ref == "482918" and lines[0].trx_at == AT_UTC and END > AT_UTC


async def test_fake_generates_parseable_payments_for_the_canary_and_tracks_reversals():
    clock = FakeClock(datetime(2026, 10, 16, 12, 0, tzinfo=UTC))
    src = FakePaymentSource(clock=clock)
    raw = src.generate(SHORTCODE, 5_000, account_ref="KDA 123X", kind="till")
    m = src.parse(raw)
    assert m.amount_cents == 5_000 and m.kind == "till" and m.trans_time_utc == clock.now()
    assert (await src.status(m.trans_id, SHORTCODE)).state == "completed"
    src.reverse(m.trans_id)
    assert (await src.status(m.trans_id, SHORTCODE)).state == "reversed"
    assert (await src.status("UNKNOWN01", SHORTCODE)).state == "unknown"
    assert src.parsed[m.trans_id] == 1
    src.parse(raw)
    assert src.parsed[m.trans_id] == 2, "the fake counts replays; dedupe on trans_id is the database's job"


async def test_fake_rejects_naive_times_and_counts_origin_rejections():
    src = FakePaymentSource()
    raw = src.generate(SHORTCODE, 100)
    raw["trans_time"] = "2026-10-16T12:00:00"
    with pytest.raises(PaymentPermanent) as e:
        src.parse(raw)
    assert e.value.code == "invalid_trans_time"
    from rada.adapters.errors import RequestMeta

    assert src.verify_origin(RequestMeta("8.8.8.8")) is False and src.origin_rejected == 1


async def test_fake_failure_queue_applies_to_status_too():
    src = FakePaymentSource()
    src.fail_next("temporary")
    with pytest.raises(PaymentTemporary):
        await src.status(TRANS_ID, SHORTCODE)
    assert (await src.status(TRANS_ID, SHORTCODE)).state == "unknown"
