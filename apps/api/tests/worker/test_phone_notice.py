"""The old-number notice: offline against a stand-in for the identity read and the fake gateway (what is sent, to
whom, under which key, and which failures hold the stream), then once on the throwaway database through the real
outbox, from a phone change completed by the real procedures."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from rada.adapters.clock import FakeClock
from rada.adapters.sms.fake import FakeSmsGateway
from rada.adapters.sms.meter import BudgetExceeded, MeterUnavailable
from rada.adapters.sms.port import SmsIndeterminate, SmsPermanent, SmsTemporary, segments, validate_body
from rada.adapters.sms.wording import CATALOGUE, SeedWordings, SmsWordings, Template
from rada.core.errors import DbUnavailable, NotFound
from rada.core.outbox import Event, Outbox
from rada.identity.jobs import IdentityJobs, PhoneChangeNotice
from rada.identity.tokens import code_hash
from rada.ops.metrics import Metrics
from rada.worker.consumer import Consumer
from rada.worker.metrics import WorkerMetrics
from rada.worker.phone_notice import PHONE_CHANGED, WORDING, OldNumberNotice, held_back
from tests.api.world import BOOTSTRAP, new_phone
from tests.worker.test_failures_pg import until

AT = datetime(2026, 10, 29, 6, tzinfo=UTC)
OLD, NEW = "+254712345678", "+254798765432"
SEED = CATALOGUE[WORDING].seed
STAFF = "Rada: your sign-in phone is now one ending {new_last3}. If you did not do this, call Rada support at once."


class Saved:
    """The wording staff saved, as `SmsWordings` returns it."""

    def __init__(self, text: str):
        self.text = text
        self.read: list[str] = []

    async def template(self, key: str) -> Template:
        self.read.append(key)
        return CATALOGUE[key].template(self.text)


class Stand:
    """`IdentityJobs.phone_change_notice` answering from memory."""

    def __init__(self, notice: PhoneChangeNotice | None):
        self.notice = notice
        self.asked: list[UUID] = []

    async def phone_change_notice(self, user: UUID) -> PhoneChangeNotice | None:
        self.asked.append(user)
        return self.notice


def changed(event_id: int, user: UUID) -> Event:
    payload = {"user_id": str(user), "old_last3": OLD[-3:], "new_last3": NEW[-3:]}
    return Event(event_id, f"user:{user}", PHONE_CHANGED, payload, AT)


async def test_the_old_number_is_told_the_new_numbers_last_three_digits_under_the_events_key(caplog):
    user, sms = uuid4(), FakeSmsGateway()
    stand = Stand(PhoneChangeNotice(OLD, NEW, AT))
    with caplog.at_level(logging.INFO, logger="rada.worker.phone_notice"):
        await OldNumberNotice(stand, sms, SeedWordings()).phone_changed(changed(7, user))
    assert stand.asked == [user]
    (sent,) = sms.sent
    assert (sent.to, sent.idempotency_key) == (OLD, "phone_changed:7")
    assert sent.body == SEED.format(new_last3="432") and NEW not in sent.body
    assert OLD not in caplog.text and NEW not in caplog.text and OLD[-9:] not in caplog.text


async def test_a_redelivered_event_resends_the_same_message_under_the_same_key():
    sms = FakeSmsGateway()
    notice = OldNumberNotice(Stand(PhoneChangeNotice(OLD, NEW, AT)), sms, SeedWordings())
    for _ in range(2):
        await notice.phone_changed(changed(8, uuid4()))
    assert {s.idempotency_key for s in sms.sent} == {"phone_changed:8"}


async def test_a_user_with_no_change_on_file_is_passed_over(caplog):
    sms = FakeSmsGateway()
    with caplog.at_level(logging.WARNING, logger="rada.worker.phone_notice"):
        await OldNumberNotice(Stand(None), sms, SeedWordings()).phone_changed(changed(9, uuid4()))
    assert sms.sent == [] and "phone_notice.none" in [getattr(r, "event", None) for r in caplog.records]


@pytest.mark.parametrize("kind", ["temporary", "permanent", "indeterminate"])
async def test_a_failed_send_raises_for_the_outbox_to_judge(kind):
    sms = FakeSmsGateway()
    sms.fail_next(kind)
    with pytest.raises((SmsTemporary, SmsPermanent, SmsIndeterminate)):
        notice = OldNumberNotice(Stand(PhoneChangeNotice(OLD, NEW, AT)), sms, SeedWordings())
        await notice.phone_changed(changed(10, uuid4()))


def test_a_temporary_sms_failure_holds_the_stream_and_nothing_else_from_the_gateway_does():
    for held in (SmsTemporary(), BudgetExceeded(), MeterUnavailable(), DbUnavailable()):
        assert held_back(held), held
    for counted in (SmsPermanent(), SmsIndeterminate(), NotFound(), ValueError("x"), KeyError("user_id")):
        assert not held_back(counted), counted


def test_the_seed_is_one_plain_segment_for_any_number():
    for last3 in ("000", "999"):
        body = SEED.format(new_last3=last3)
        assert validate_body(body, 1) == body and segments(body) == 1


async def test_the_words_staff_saved_are_read_at_the_send():
    sms, saved = FakeSmsGateway(), Saved(STAFF)
    await OldNumberNotice(Stand(PhoneChangeNotice(OLD, NEW, AT)), sms, saved).phone_changed(changed(12, uuid4()))
    assert saved.read == [WORDING]
    assert [s.body for s in sms.sent] == [STAFF.format(new_last3="432")]


async def test_a_later_change_on_file_is_told_and_logged_without_either_number(caplog):
    user, sms = uuid4(), FakeSmsGateway()
    later = Stand(PhoneChangeNotice(OLD, NEW, AT + timedelta(hours=25)))
    with caplog.at_level(logging.INFO, logger="rada.worker.phone_notice"):
        await OldNumberNotice(later, sms, SeedWordings()).phone_changed(changed(13, user))
    assert [s.to for s in sms.sent] == [OLD]
    (warned,) = [r for r in caplog.records if r.event == "phone_notice.later_change"]
    assert (warned.event_id, warned.user) == (13, str(user))
    assert OLD not in caplog.text and NEW not in caplog.text


async def test_the_same_change_moments_apart_is_not_called_later(caplog):
    sms = FakeSmsGateway()
    same = Stand(PhoneChangeNotice(OLD, NEW, AT + timedelta(seconds=2)))
    with caplog.at_level(logging.INFO, logger="rada.worker.phone_notice"):
        await OldNumberNotice(same, sms, SeedWordings()).phone_changed(changed(14, uuid4()))
    assert "phone_notice.later_change" not in [getattr(r, "event", None) for r in caplog.records]


async def test_a_completed_phone_change_tells_the_old_number_once_through_the_real_outbox(api_db, worker_db):
    old, new = new_phone(), new_phone()
    user = await api_db.call_value("identity.user_create", BOOTSTRAP, "owner_user", old, None, "Phone Owner", None)
    sms = FakeSmsGateway()
    box = Outbox(
        worker_db,
        f"test.phone_notice.{uuid4().hex[:8]}",
        OldNumberNotice(IdentityJobs(worker_db), sms, SmsWordings(worker_db)).handlers,
        transient=held_back,
    )
    await box.register("tail")
    hashed = code_hash("123456", f"phone_change:{user}", b"test-pepper")
    assert await api_db.call_value("identity.phone_change_begin", user, new, hashed, timedelta(minutes=5)) == "sent"
    assert await api_db.call_value("identity.phone_change_complete", user, hashed) == "ok"

    step = Consumer(box, batch=10, clock=FakeClock(AT), metrics=WorkerMetrics(Metrics("worker")))
    await until(lambda: any(s.to == old for s in sms.sent), lambda: step.step(asyncio.Event()))
    (sent,) = [s for s in sms.sent if s.to == old]
    assert sent.body == SEED.format(new_last3=new[-3:])
    await step.step(asyncio.Event())
    assert [s.to for s in sms.sent].count(old) == 1
