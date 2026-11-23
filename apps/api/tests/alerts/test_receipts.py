import asyncio
import logging
from collections.abc import Sequence
from typing import Any

import pytest

from rada.adapters.push import FakePushGateway, NullPushGateway, PushReceipt, PushTemporary
from rada.adapters.push.port import MAX_RECEIPTS
from rada.alerts.jobs import AlertsJobs
from rada.alerts.models import PushReceiptDue, PushReceiptRecorded
from rada.alerts.receipts import PushReceiptsJob, PushReceiptsRun
from rada.core.errors import Invalid
from tests.contract import RecordingDb, assert_matches_returns


def ticket(n: int) -> str:
    return f"0190a1b2-0000-7000-8000-{n:012d}"


def due(*ns: int) -> list[dict[str, Any]]:
    return [{"notification_id": n, "ticket": ticket(n)} for n in ns]


def kept(t: str, state: str, reason: str | None) -> dict[str, Any]:
    n = int(t.rsplit("-", 1)[1])
    return {"result": "recorded", "notification_id": n, "token_disabled": reason == "device_not_registered"}


def worker_db(rows: list[dict[str, Any]], record: Any = kept) -> RecordingDb:
    return RecordingDb("rada_worker", {"alerts.push_receipts_due": rows, "alerts.push_receipt_record": record})


def recorded(db: RecordingDb) -> list[tuple]:
    return [args for fn, args in db.calls if fn == "alerts.push_receipt_record"]


def job(db: Any, gateway: Any, **kw: Any) -> PushReceiptsJob:
    return PushReceiptsJob(AlertsJobs(db), gateway, **{"limit": 300, **kw})


async def run(j: PushReceiptsJob, stop: asyncio.Event | None = None) -> PushReceiptsRun:
    return await j.run_once(stop or asyncio.Event())


def test_the_models_match_the_procedures():
    assert_matches_returns(PushReceiptDue, "alerts.push_receipts_due")
    assert_matches_returns(PushReceiptRecorded, "alerts.push_receipt_record")


async def test_each_held_receipt_is_kept_with_its_state_and_a_reason_only_when_failed():
    db, push = worker_db(due(1, 2, 3)), FakePushGateway()
    push.hold_receipt(PushReceipt(ticket(1), "delivered"))
    push.hold_receipt(PushReceipt(ticket(2), "failed", "device_not_registered"))
    push.hold_receipt(PushReceipt(ticket(3), "unknown", "unknown_reason"))
    result = await run(job(db, push))
    assert db.args_of("alerts.push_receipts_due") == (300,)
    assert push.receipt_asks == [[ticket(1), ticket(2), ticket(3)]]
    assert recorded(db) == [
        (ticket(1), "delivered", None),
        (ticket(2), "failed", "device_not_registered"),
        (ticket(3), "unknown", None),
    ]
    assert result == PushReceiptsRun(False, 3, 3, {"recorded": 3}, 1, {}, False)


async def test_a_ticket_with_no_receipt_yet_is_not_kept_and_stays_due():
    db, push = worker_db(due(1, 2)), FakePushGateway()
    push.hold_receipt(PushReceipt(ticket(2), "delivered"))
    result = await run(job(db, push))
    assert recorded(db) == [(ticket(2), "delivered", None)]
    assert (result.due, result.answered) == (2, 1)


async def test_due_tickets_are_asked_for_in_chunks_the_gateway_accepts():
    ns = range(1, 1501)
    db, push = worker_db(due(*ns)), FakePushGateway()
    for n in ns:
        push.hold_receipt(PushReceipt(ticket(n), "delivered"))
    result = await run(job(db, push, limit=MAX_RECEIPTS, chunk=MAX_RECEIPTS))
    assert [len(ask) for ask in push.receipt_asks] == [1000, 500]
    assert (result.due, result.answered, result.results) == (1500, 1500, {"recorded": 1500})


async def test_a_smaller_chunk_splits_the_page():
    db, push = worker_db(due(1, 2, 3, 4, 5)), FakePushGateway()
    await run(job(db, push, chunk=2))
    assert [len(ask) for ask in push.receipt_asks] == [2, 2, 1]


async def test_stop_set_before_a_chunk_asks_for_no_more():
    db, push = worker_db(due(1, 2, 3)), FakePushGateway()
    stop = asyncio.Event()
    stop.set()
    result = await run(job(db, push, chunk=1), stop)
    assert (push.receipt_asks, result.answered) == ([], 0)


async def test_more_only_when_the_page_was_full_and_a_receipt_was_kept():
    full, push = worker_db(due(1, 2)), FakePushGateway()
    push.hold_receipt(PushReceipt(ticket(1), "delivered"))
    assert (await run(job(full, push, limit=2))).more is True
    assert (await run(job(worker_db(due(1, 2)), FakePushGateway(), limit=2))).more is False
    assert (await run(job(worker_db(due(1)), push, limit=2))).more is False


async def test_a_receipt_the_store_refuses_is_counted_and_the_rest_are_kept(caplog):
    def record(t: str, state: str, reason: str | None) -> dict[str, Any]:
        if t == ticket(1):
            raise Invalid("report invalid", "report_invalid")
        return kept(t, state, reason)

    db, push = worker_db(due(1, 2), record), FakePushGateway()
    push.hold_receipt(PushReceipt(ticket(1), "delivered"))
    push.hold_receipt(PushReceipt(ticket(2), "delivered"))
    caplog.set_level(logging.DEBUG)
    result = await run(job(db, push))
    assert (result.results, result.faults) == ({"recorded": 1}, {"report_invalid": 1})
    for r in caplog.records:
        text = r.getMessage() + " ".join(str(v) for v in r.__dict__.values())
        assert ticket(1) not in text and ticket(2) not in text


class Unavailable:
    name = "down"

    async def receipts(self, tickets: Sequence[str]) -> list[PushReceipt]:
        raise PushTemporary("provider_unavailable", retry_after=30)


async def test_a_gateway_error_propagates_so_the_job_runner_retries_it():
    db = worker_db(due(1))
    with pytest.raises(PushTemporary):
        await run(job(db, Unavailable()))
    assert recorded(db) == []


@pytest.mark.parametrize("gateway", [None, NullPushGateway()], ids=["no_gateway", "no_receipts"])
async def test_a_gateway_that_cannot_answer_receipts_is_skipped_with_no_database_call(gateway):
    db = worker_db(due(1))
    assert await run(job(db, gateway)) == PushReceiptsRun(skipped=True)
    assert db.calls == []


@pytest.mark.parametrize("kw", [{"limit": 0}, {"limit": 1001}, {"chunk": 0}, {"chunk": 1001}])
def test_limits_outside_what_the_gateway_takes_are_refused(kw):
    with pytest.raises(ValueError):
        job(RecordingDb("rada_worker"), FakePushGateway(), **kw)
