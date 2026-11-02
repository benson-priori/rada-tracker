"""One code path judges a stored payment body, whether the webhook calls it at once or the sweeper finds the row
stuck: origin first, then parse, then the verdict. A row another path judged first is not an error."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import get_args

from rada.adapters.payments.daraja import DEFAULT_IP_ALLOWLIST
from rada.adapters.payments.fake import FakePaymentSource
from rada.core.errors import Conflict
from rada.payments.inbox import PaymentsInbox
from rada.payments.intake import InboxSweeper, PaymentIntake, Stored
from rada.payments.models import InboxSource
from rada.worker.compose import INBOX_SOURCES
from tests.adapters.payments.test_daraja import confirmation, make_source
from tests.adapters.replay import ReplayTransport
from tests.contract import RecordingDb, assert_matches_returns
from tests.fleet.test_fleet_pg import digits

AT = datetime(2026, 10, 23, 6, tzinfo=UTC)
PARSES = {"payments.inbox_mark_parsed": "parsed"}


def body(trans_id: str = "TX12345678", when: str | None = None) -> bytes:
    fields = {"trans_id": trans_id, "trans_time": when or (AT - timedelta(minutes=20)).isoformat()}
    fields |= {"amount": "50.00", "shortcode": "5123456", "msisdn": "254712345678", "kind": "till"}
    return json.dumps(fields).encode()


def stored(i: int, raw: bytes = b"", source: str = "daraja_c2b", peer: str | None = "127.0.0.1") -> Stored:
    return Stored(i, source, raw or body(f"TX{i:08d}"), {}, peer, AT - timedelta(minutes=20))


def intake(db: RecordingDb) -> PaymentIntake:
    return PaymentIntake(PaymentsInbox(db), {"daraja_c2b": FakePaymentSource()})


def test_a_stored_row_matches_the_stuck_list_shape():
    assert_matches_returns(Stored, "payments.inbox_stuck_list")


def test_every_source_the_worker_judges_can_be_stored():
    assert set(INBOX_SOURCES) <= set(get_args(InboxSource))


async def test_each_body_gets_one_verdict_and_the_reason_is_a_code():
    db = RecordingDb("rada_worker", PARSES)
    judge = intake(db).judge
    assert await judge(stored(1)) == "parsed"
    assert json.loads(db.args_of("payments.inbox_mark_parsed")[2])["amount_cents"] == 5000
    assert await judge(stored(2, b"\xff not json")) == "unparseable"
    assert db.args_of("payments.inbox_mark_unparseable")[1:] == ("bad_json",)
    assert await judge(stored(3, body(when="yesterday"))) == "unparseable"
    assert db.args_of("payments.inbox_mark_unparseable")[1:] == ("invalid_trans_time",)
    assert await judge(stored(4, peer="203.0.113.9")) == "mismatch"
    assert db.args_of("payments.inbox_mark_mismatch")[1:] == ("origin_rejected",)
    assert await judge(stored(5, source="sms")) == "source_unsupported"
    assert [fn for fn, args in db.calls if args[0] == 5] == []


async def test_the_databases_verdict_on_a_parsed_body_is_the_outcome_so_its_door_check_holds_for_every_judge():
    db = RecordingDb("rada_worker", {"payments.inbox_mark_parsed": "mismatch"})
    assert await intake(db).judge(stored(1)) == "mismatch"
    assert [fn for fn, _ in db.calls] == ["payments.inbox_mark_parsed"]


async def test_the_daraja_source_judges_the_address_the_guard_judged_never_the_proxy():
    db = RecordingDb("rada_worker", PARSES)
    judge = PaymentIntake(PaymentsInbox(db), {"daraja_c2b": make_source(ReplayTransport())}).judge
    raw = json.dumps(confirmation()).encode()
    assert await judge(stored(1, raw, peer=DEFAULT_IP_ALLOWLIST[0])) == "parsed"
    assert json.loads(db.args_of("payments.inbox_mark_parsed")[2])["amount_cents"] == 150_000
    assert await judge(stored(2, raw, peer="127.0.0.1")) == "mismatch"
    assert db.args_of("payments.inbox_mark_mismatch")[1:] == ("origin_rejected",)


async def test_a_row_another_path_judged_first_is_counted_not_raised():
    def judged(*_):
        raise Conflict("judged", code="inbox_state")

    db = RecordingDb("rada_worker", {"payments.inbox_mark_parsed": judged})
    assert await intake(db).judge(stored(1)) == "already_judged"


async def test_the_sweeper_counts_every_outcome_and_one_bad_row_never_stops_the_rest():
    def mark(inbox_id, *_):
        if inbox_id == 2:
            raise RuntimeError("connection reset")
        return "parsed"

    db = RecordingDb(
        "rada_worker",
        {
            "payments.inbox_stuck_list": [_row(stored(i)) for i in (1, 2, 3)],
            "payments.inbox_mark_parsed": mark,
        },
    )
    run = await InboxSweeper(db, intake(db)).run_once(3, asyncio.Event())
    assert (run.looked, run.outcomes, run.more) == (3, {"parsed": 2, "failed": 1}, True)


async def test_a_stop_ends_the_sweep_between_rows_and_a_short_page_is_not_more():
    stop = asyncio.Event()
    calls = []

    def mark(inbox_id, *_):
        calls.append(inbox_id)
        stop.set()
        return "parsed"

    db = RecordingDb(
        "rada_worker",
        {"payments.inbox_stuck_list": [_row(stored(i)) for i in (1, 2)], "payments.inbox_mark_parsed": mark},
    )
    run = await InboxSweeper(db, intake(db)).run_once(5, stop)
    assert (calls, run.looked, run.more) == ([1], 1, False)


def _row(s: Stored) -> dict:
    return {
        "id": s.id,
        "source": s.source,
        "raw": s.raw,
        "headers": json.dumps(s.headers),
        "peer": s.peer,
        "received_at": s.received_at,
    }


async def test_a_body_the_webhook_stored_is_judged_once_on_the_real_procedures(api_db, worker_db):
    trans_id = f"TX{digits(8)}"
    inbox_id = await PaymentsInbox(api_db).append("daraja_c2b", body(trans_id), {}, "127.0.0.1")
    row = Stored(inbox_id, "daraja_c2b", body(trans_id), {}, "127.0.0.1", AT)
    judge = PaymentIntake(PaymentsInbox(worker_db), {"daraja_c2b": FakePaymentSource()}).judge
    assert await judge(row) == "parsed"
    assert await judge(row) == "already_judged"


async def test_a_body_stored_with_another_door_is_a_mismatch_when_the_sweeper_judges_it(api_db, worker_db, admin):
    trans_id = f"TX{digits(8)}"
    inbox_id = await PaymentsInbox(api_db).append("daraja_c2b", body(trans_id), {}, "127.0.0.1", "5123457")
    row = Stored(inbox_id, "daraja_c2b", body(trans_id), {}, "127.0.0.1", AT)
    sweeper_judge = PaymentIntake(PaymentsInbox(worker_db), {"daraja_c2b": FakePaymentSource()}).judge
    assert await sweeper_judge(row) == "mismatch"
    found = await admin.fetchrow("select status, error, door_shortcode from payments.inbox where id = $1", inbox_id)
    assert tuple(found) == ("mismatch", "shortcode_mismatch", "5123457")


async def test_a_full_page_nobody_can_judge_is_not_more_so_the_loop_cannot_spin(caplog):
    db = RecordingDb("rada_worker", {"payments.inbox_stuck_list": [_row(stored(i, source="sms")) for i in (1, 2)]})
    with caplog.at_level("WARNING", logger="rada.payments.intake"):
        run = await InboxSweeper(db, intake(db)).run_once(2, asyncio.Event())
    assert (run.outcomes, run.more) == ({"source_unsupported": 2}, False)
    assert [r.message for r in caplog.records].count("payments.sweep_unsupported") == 1
