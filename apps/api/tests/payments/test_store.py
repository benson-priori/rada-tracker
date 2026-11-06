"""Payments wrappers against the published SQL surface, offline: every call is checked by `tests.contract`."""

import asyncio
import json
from datetime import UTC, date, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from rada.adapters.payments import PaymentMessage
from rada.payments.inbox import HEADER_VALUE_MAX, PaymentsInbox, kept_headers
from rada.payments.intake import InboxSweeper, PaymentIntake
from rada.payments.jobs import PaymentsJobs
from rada.payments.models import CashHandin, Hesabu, InboxRun, Invariant, Payment
from rada.payments.store import PaymentsStore
from tests.contract import RecordingDb, assert_matches_returns, assert_matches_type, grants

ACTOR, TENANT, VEHICLE, PAYMENT, TRIP = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
DAY = date(2026, 10, 23)
EAT = timezone(timedelta(hours=3))
MESSAGE = PaymentMessage(
    trans_id="TJN4X7Y2ZA",
    amount_cents=10000,
    trans_time_utc=datetime(2026, 10, 23, 9, 15, tzinfo=EAT),
    shortcode="5123456",
    account_ref="",
    msisdn_masked="2547****5678",
    payer_name="JANE W",
    raw={"MSISDN": "254712345678", "FirstName": "JANE"},
    kind="till",
)


async def exercise_api(db: RecordingDb) -> None:
    inbox = PaymentsInbox(db)
    await inbox.append("daraja_c2b", b'{"TransID": "TJN4X7Y2ZA"}')
    await inbox.append("daraja_c2b", b"{}", {"Content-Type": "application/json"}, "196.201.214.200")
    await inbox.mark_parsed(7, MESSAGE)
    await inbox.mark_unparseable(8, "not_json")
    await inbox.mark_mismatch(9, "signature_mismatch")
    await inbox.status_result("TJN4X7Y2ZA", "AG_20261023_0000", {"ResultCode": 0})
    s = PaymentsStore(db)
    await s.list_for_day(ACTOR, TENANT, DAY)
    await s.list_for_day(ACTOR, TENANT, DAY, VEHICLE)
    await s.unmatched_list(ACTOR)
    await s.unmatched_list(ACTOR, TENANT, 20, 40, "kda")
    await s.unmatched_count(ACTOR)
    await s.unmatched_count(ACTOR, TENANT, "kda")
    await s.assign_unmatched(ACTOR, TENANT, PAYMENT, TRIP, "conductor confirmed on the phone")
    await s.mark_reversed(ACTOR, PAYMENT, "reversed by Safaricom")
    await s.cash_handin_get(ACTOR, TENANT, VEHICLE, DAY)
    await s.cash_handin_set(ACTOR, TENANT, VEHICLE, DAY, 250000, note=None, expected_version=None)
    await s.cash_handin_set(ACTOR, TENANT, VEHICLE, DAY, 240000, note="corrected", expected_version=1)
    await s.hesabu(ACTOR, TENANT, DAY)
    await s.hesabu(ACTOR, TENANT, DAY, 20, 40, "kda")
    await s.hesabu_count(ACTOR, TENANT, DAY, "kda")


def published(role: str) -> set[str]:
    return {fn for (fn, _), roles in grants().items() if fn.startswith("payments.") and role in roles}


async def test_every_api_call_is_on_the_contract_and_every_api_procedure_is_wrapped():
    db = RecordingDb("rada_api")
    await exercise_api(db)
    assert {fn for fn, _ in db.calls} == published("rada_api")


async def test_every_worker_call_is_on_the_contract_and_every_worker_procedure_is_wrapped():
    db = RecordingDb("rada_worker")
    jobs = PaymentsJobs(db)
    assert isinstance(await jobs.process_inbox(), InboxRun)
    await jobs.process_inbox(50, timedelta(hours=1))
    await jobs.invariants()
    await jobs.invariants(DAY)
    inbox = PaymentsInbox(db)
    await inbox.mark_parsed(9, MESSAGE)
    await inbox.mark_unparseable(9, "bad_json")
    await inbox.mark_mismatch(9, "origin_rejected")
    await InboxSweeper(db, PaymentIntake(inbox, {})).run_once(10, asyncio.Event())
    assert {fn for fn, _ in db.calls} == published("rada_worker")


def test_models_match_the_published_shapes():
    assert_matches_type(Payment, "payments.payment_t")
    assert_matches_type(CashHandin, "payments.cash_handin_t")
    assert_matches_returns(Hesabu, "payments.hesabu")
    assert_matches_returns(InboxRun, "payments.job_process_inbox", pending=("collected", "mismatched"))
    assert_matches_returns(Invariant, "payments.job_invariants")


async def test_parsed_payment_is_utc_and_carries_no_unmasked_payer():
    db = RecordingDb("rada_api")
    await PaymentsInbox(db).mark_parsed(7, MESSAGE)
    inbox_id, trans_id, parsed = db.args_of("payments.inbox_mark_parsed")
    assert (inbox_id, trans_id) == (7, "TJN4X7Y2ZA")
    assert json.loads(parsed) == {
        "amount_cents": 10000,
        "trans_time": "2026-10-23T06:15:00+00:00",
        "shortcode": "5123456",
        "payer_masked": "2547****5678",
    }
    assert "254712345678" not in parsed and "JANE" not in parsed


def test_credential_headers_never_reach_the_inbox():
    kept = kept_headers({"Authorization": "Bearer abc", "Cookie": "s=1", "X-Api-Key": "k", "User-Agent": "Daraja"})
    assert kept == {"user-agent": "Daraja"}
    assert kept_headers(None) == {}


async def test_the_inbox_stores_raw_bytes_and_filtered_headers():
    db = RecordingDb("rada_api")
    await PaymentsInbox(db).append("daraja_c2b", b"\x00raw", {"authorization": "Basic x", "X-Forwarded-For": "1.2.3.4"})
    source, raw, headers, peer, door = db.args_of("payments.inbox_append")
    assert (source, raw, json.loads(headers), peer, door) == (
        "daraja_c2b",
        b"\x00raw",
        {"x-forwarded-for": "1.2.3.4"},
        None,
        None,
    )


async def test_a_daraja_body_is_stored_with_the_door_it_came_in_on():
    db = RecordingDb("rada_api")
    await PaymentsInbox(db).append("daraja_billing", b"{}", {}, "196.201.214.200", "4001234")
    assert db.args_of("payments.inbox_append")[3:] == ("196.201.214.200", "4001234")


async def test_a_cash_correction_states_the_note_and_the_version_it_read():
    s = PaymentsStore(RecordingDb("rada_api"))
    with pytest.raises(TypeError):
        await s.cash_handin_set(ACTOR, TENANT, VEHICLE, DAY, 250000)
    with pytest.raises(TypeError):
        await s.cash_handin_set(ACTOR, TENANT, VEHICLE, DAY, 250000, note=None)
    none = RecordingDb("rada_api", {"payments.cash_handin_get": []})
    assert await PaymentsStore(none).cash_handin_get(ACTOR, TENANT, VEHICLE, DAY) is None


def test_only_headers_kept_as_evidence_reach_the_inbox_so_a_new_credential_header_cannot():
    kept = kept_headers({"X-Daraja-Signature": "s3cret", "X-Auth-Token": "t", "Content-Type": "application/json"})
    assert kept == {"content-type": "application/json"}


async def test_huge_headers_never_cost_the_body_its_row(api_db):
    flood = {"User-Agent": "A" * 100_000, "X-Forwarded-For": "1.2.3.4, " * 5000, "X-Request-Id": "r" * 9000}
    kept = kept_headers(flood)
    assert all(len(v) <= HEADER_VALUE_MAX for v in kept.values())
    inbox_id = await PaymentsInbox(api_db).append("daraja_c2b", b'{"TransID": "TXFLOOD1"}', flood)
    assert inbox_id > 0


async def test_a_status_result_is_stored_as_received_nulls_and_all():
    db = RecordingDb("rada_api")
    params = {"ResultParameter": [{"Key": "x", "Value": None}]}
    raw = {"ResultCode": 0, "ReferenceData": None, "ResultParameters": params}
    await PaymentsInbox(db).status_result("TJN4X7Y2ZA", "AG_20261023_0000", raw)
    assert json.loads(db.args_of("payments.status_result_append")[2]) == raw


async def test_a_verdict_is_never_lost_to_a_long_error():
    db = RecordingDb("rada_api")
    await PaymentsInbox(db).mark_unparseable(8, "x" * 500)
    assert len(db.args_of("payments.inbox_mark_unparseable")[1]) == 200


async def test_invariant_details_decode():
    row = {"name": "trans_ids_match", "ok": False, "detail": '{"distinct": 41, "payments": 40}'}
    (inv,) = await PaymentsJobs(RecordingDb("rada_worker", {"payments.job_invariants": [row]})).invariants(DAY)
    assert (inv.ok, inv.detail) == (False, {"distinct": 41, "payments": 40})


def test_trans_time_utc_message_example_is_eat():
    assert MESSAGE.trans_time_utc.astimezone(UTC).hour == 6
