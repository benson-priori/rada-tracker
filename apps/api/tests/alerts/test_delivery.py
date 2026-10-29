"""Delivery reports over the published procedure (`RecordingDb`, as `rada_api`) and on Postgres: the origin is
checked before anything else, a report that can never be kept is answered and not kept, a database outage is raised
so the provider retries, and nothing logged carries the phone number or the path secret."""

import asyncio
import logging
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest

from rada.adapters.clock.fake import FakeClock
from rada.adapters.errors import RequestMeta
from rada.adapters.sms.africastalking import AfricasTalkingSms
from rada.adapters.sms.decorators import with_retry
from rada.adapters.sms.fake import FakeSmsGateway
from rada.adapters.sms.port import PROVIDER_ID, PROVIDER_NAME
from rada.alerts.delivery import BAD_REPORT, DeliveryReports, Receipt
from rada.alerts.notices import Notices
from rada.alerts.sender import NoticeSender
from rada.alerts.store import AlertsStore
from rada.core.errors import DbUnavailable, Invalid, NotFound
from tests.alerts.test_sender import COVERED, metered, raise_alerts
from tests.contract import ContractViolation, RecordingDb, bodies, check_call

RECORD = "alerts.delivery_report_record"
SECRET = "sms-path-secret-0123456789abcdef"
PHONE = "+254712345678"
META = RequestMeta("196.201.214.200", path_secret=SECRET)
REF = "fake-0a1b2c3d-000001"


def at_report(status: str, reason: str = "", message_id: str = "ATXid_1") -> dict[str, str]:
    return {
        "id": message_id,
        "status": status,
        "phoneNumber": PHONE,
        "networkCode": "63902",
        "failureReason": reason,
        "retryCount": "0",
    }


def recording(**answer: object) -> RecordingDb:
    return RecordingDb("rada_api", {RECORD: answer or {"result": "recorded", "notification_id": 7}})


def fake() -> FakeSmsGateway:
    return FakeSmsGateway(webhook_secret=SECRET)


@pytest.fixture
async def africastalking() -> AsyncIterator[AfricasTalkingSms]:
    gateway = AfricasTalkingSms("sandbox", "not-a-real-key", webhook_secret=SECRET)
    yield gateway
    await gateway.aclose()


async def test_a_report_is_checked_parsed_and_kept_by_one_call_only_the_api_may_make():
    db = recording()
    receipt = await DeliveryReports(db, with_retry(fake())).receive(META, fake().deliver(REF, "delivered"))
    assert receipt == Receipt("recorded", 7)
    assert db.calls == [(RECORD, ("fake", REF, "delivered", None))]
    with pytest.raises(ContractViolation, match="not granted to rada_worker"):
        check_call("rada_worker", RECORD, db.calls[0][1])


@pytest.mark.parametrize(
    ("payload", "kept"),
    [
        (at_report("Success"), ("delivered", None)),
        (at_report("Failed", "UserInBlackList"), ("failed", "blacklisted")),
        (at_report("Rejected", "SomethingNew"), ("failed", "unknown_reason")),
        (at_report("Buffered"), ("unknown", None)),
    ],
)
async def test_an_africas_talking_report_is_kept_under_its_name_with_the_closed_vocabulary(
    africastalking, payload, kept
):
    db = recording()
    await DeliveryReports(db, africastalking).receive(META, payload)
    assert db.args_of(RECORD) == ("africastalking", "ATXid_1", *kept)


@pytest.mark.parametrize("result", ["recorded", "repeat", "ignored"])
async def test_the_databases_verdict_is_the_receipt(result):
    db = recording(result=result, notification_id=None)
    assert await DeliveryReports(db, fake()).receive(META, fake().deliver(REF)) == Receipt(result, None)


@pytest.mark.parametrize("secret", ["wrong-secret-0123456789abcdef", "", None])
async def test_a_report_from_an_unverified_origin_is_the_uniform_404_and_nothing_is_kept(secret):
    db = recording()
    with pytest.raises(NotFound):
        await DeliveryReports(db, fake()).receive(RequestMeta("203.0.113.9", path_secret=secret), fake().deliver(REF))
    assert db.calls == []


async def test_without_a_configured_secret_every_report_is_refused():
    db = recording()
    with pytest.raises(NotFound):
        await DeliveryReports(db, FakeSmsGateway()).receive(META, fake().deliver(REF))
    assert db.calls == []


@pytest.mark.parametrize("message_id", ["None", "has space", "x" * 101, ""])
async def test_a_report_with_no_usable_id_is_answered_and_not_kept(africastalking, message_id):
    """A retry carries the same id, so anything but a 2xx would only make the provider repeat it."""
    db = recording()
    receipt = await DeliveryReports(db, africastalking).receive(META, at_report("Success", message_id=message_id))
    assert receipt == Receipt(BAD_REPORT, code="bad_delivery_report") and db.calls == []


async def test_a_report_the_database_refuses_is_answered_and_not_kept():
    def refuse(*_: object) -> None:
        raise Invalid("a report is a provider, its message id, ...", "report_invalid")

    db = RecordingDb("rada_api", {RECORD: refuse})
    assert await DeliveryReports(db, fake()).receive(META, fake().deliver(REF)) == Receipt(
        BAD_REPORT, code="report_invalid"
    )


async def test_a_database_outage_is_raised_so_the_provider_retries():
    def down(*_: object) -> None:
        raise DbUnavailable("OSError")

    with pytest.raises(DbUnavailable):
        await DeliveryReports(RecordingDb("rada_api", {RECORD: down}), fake()).receive(META, fake().deliver(REF))


@pytest.mark.parametrize("name", ["", "Fake", "africa's talking", "9sms", "a" * 33, "fake" + chr(10)])
def test_a_gateway_whose_name_the_database_would_refuse_is_refused_at_start_up(name):
    gateway = fake()
    gateway.name = name
    with pytest.raises(ValueError, match="gateway's name"):
        DeliveryReports(recording(), gateway)


async def test_nothing_logged_carries_the_phone_number_or_the_path_secret(africastalking, caplog):
    caplog.set_level(logging.DEBUG)
    reports = DeliveryReports(recording(), africastalking)
    await reports.receive(META, at_report("Failed", "UserInBlackList"))
    await reports.receive(META, at_report("Success", message_id="None"))
    with pytest.raises(NotFound):
        await reports.receive(RequestMeta("203.0.113.9", path_secret=SECRET + "x"), at_report("Success"))
    logged = " ".join(f"{r.getMessage()} {vars(r)}" for r in caplog.records if r.name.startswith("rada.alerts"))
    assert "alerts.delivery_report_refused" in logged and "alerts.delivery_origin_rejected" in logged
    assert PHONE not in logged and PHONE[1:] not in logged and SECRET not in logged


@pytest.mark.parametrize("fn", ["alerts.notification_mark", RECORD])
def test_the_ports_grammar_is_the_one_the_database_checks(fn):
    """The sender and this handler pass a name or an id only when the port's grammar holds, so the two must agree."""
    body = bodies()[fn]
    assert f"p_provider !~ '^{PROVIDER_NAME.pattern}$'" in body
    assert f"p_provider_ref !~ '^{PROVIDER_ID.pattern}$'" in body


async def test_on_postgres_a_report_finds_the_notice_the_sender_marked(api_db, worker_db):
    notices = Notices(worker_db)
    owner, tenant, _ = await raise_alerts(api_db, notices, 1)
    gateway = fake()
    await NoticeSender(notices, metered(gateway, worker_db), FakeClock(), **COVERED).run_once(
        f"delivery-{uuid4().hex[:8]}", 100, 120, asyncio.Event()
    )
    store = AlertsStore(api_db)
    [notice] = await store.notifications_list(owner, tenant)
    [sms] = [s for s in gateway.sent if s.idempotency_key == f"ntf:{notice.id}"]
    assert (notice.status, notice.last_error, notice.delivery) == ("sent", None, None)
    reports, ref = DeliveryReports(api_db, with_retry(gateway)), sms.result.provider_id

    async def report(state: str, reason: str | None = None) -> Receipt:
        return await reports.receive(META, gateway.deliver(ref, state, reason))

    assert await report("failed", "blacklisted") == Receipt("recorded", notice.id)
    [notice] = await store.notifications_list(owner, tenant)
    assert (notice.status, notice.delivery, notice.delivery_reason) == ("sent", "failed", "blacklisted")
    receipts = [await report("failed", "blacklisted"), await report("unknown"), await report("delivered")]
    assert [r.verdict for r in receipts] == ["repeat", "ignored", "recorded"]
    assert {r.notification_id for r in receipts} == {notice.id}
    [notice] = await store.notifications_list(owner, tenant)
    assert (notice.status, notice.delivery, notice.delivery_reason) == ("sent", "delivered", None)
    assert notice.delivery_at is not None, "a report never moves the status, nor resends a failed delivery"


async def test_on_postgres_a_report_no_notice_holds_is_kept_unmatched(api_db):
    """An OTP's report, or one that beat its mark: kept, so a mark that lands later still finds it."""
    gateway = fake()
    reports, ref = DeliveryReports(api_db, gateway), f"otp-{uuid4().hex}"
    assert await reports.receive(META, gateway.deliver(ref, "delivered")) == Receipt("recorded", None)
    assert await reports.receive(META, gateway.deliver(ref, "failed", "blacklisted")) == Receipt("ignored", None)
