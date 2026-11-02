"""The security notice, offline against a stand-in for the identity read and the fake gateway: who is told, under
which key and in which words, which failures hold the stream, the quiet window per rule, and that no phone, subject or
wording text reaches an SMS or a log."""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from rada.adapters.clock import FakeClock
from rada.adapters.sms.fake import FakeSmsGateway
from rada.adapters.sms.port import SmsTemporary
from rada.adapters.sms.wording import CATALOGUE, SeedWordings
from rada.core.outbox import Event
from rada.identity.jobs import AlertRecipient
from rada.ops.metrics import Metrics
from rada.worker.compose import NOTICE_LOOP, NOTICE_OUTCOMES
from rada.worker.metrics import WorkerMetrics
from rada.worker.phone_notice import held_back
from rada.worker.security_notice import SECURITY_ALERT, WORDING, SecurityNotice
from tests.worker.support import sample

AT = datetime(2026, 10, 30, 21, tzinfo=UTC)
PHONES = ["+254712000001", "+254712000002", "+254712000003"]
OLD, NEW = "Rada: pay to till 123456.", "Rada: pay to till 654321."


class Stand:
    """`IdentityJobs.security_alert_recipients` answering from memory: the named staff, or the supers for None."""

    def __init__(self, staff: list[AlertRecipient], supers: list[AlertRecipient]):
        self.staff = {r.user_id: r for r in staff}
        self.supers = supers
        self.asked: list[list[UUID] | None] = []

    async def security_alert_recipients(self, users: list[UUID] | None) -> list[AlertRecipient]:
        self.asked.append(users)
        return self.supers if users is None else [self.staff[u] for u in users if u in self.staff]


def people(n: int) -> list[AlertRecipient]:
    return [AlertRecipient(uuid4(), PHONES[i]) for i in range(n)]


def alert(event_id: int, rule: str = "sms_wording_changed", severity: str = "high", notify=None) -> Event:
    payload = {"rule": rule, "severity": severity, "subject": "billing.pay_here", "old": OLD, "new": NEW}
    if notify is not None:
        payload["notify"] = [str(u) for u in notify]
    return Event(event_id, f"security:{rule}", SECURITY_ALERT, payload, AT)


def notice(
    stand: Stand,
    sms: FakeSmsGateway,
    clock: FakeClock,
    *,
    quiet: float = 900,
    always=("sms_wording_changed",),
    tally=lambda _: None,
):
    return SecurityNotice(stand, sms, SeedWordings(), clock, quiet=timedelta(seconds=quiet), always=always, tally=tally)


def body(severity: str, rule: str) -> str:
    return CATALOGUE[WORDING].seed.format(severity=severity, rule=rule)


def logged(caplog) -> list[str]:
    return [r.__dict__.get("event") for r in caplog.records if r.name == "rada.worker.security_notice"]


async def test_the_staff_an_alert_names_are_each_told_once_in_the_approved_words(caplog):
    caplog.set_level(logging.INFO)
    named, supers = people(2), people(1)
    stand, sms = Stand(named, supers), FakeSmsGateway()
    n = notice(stand, sms, FakeClock(AT))

    await n.alert(alert(41, notify=[r.user_id for r in named]))
    assert stand.asked == [[r.user_id for r in named]]
    assert [(s.to, s.idempotency_key) for s in sms.sent] == [(r.phone, f"security_alert:41:{r.user_id}") for r in named]
    assert {s.body for s in sms.sent} == {body("high", "sms wording changed")}
    assert logged(caplog) == ["security_notice.sent"]
    text = " ".join(s.body for s in sms.sent) + " ".join(str(r.__dict__) for r in caplog.records)
    for secret in (*PHONES, OLD, NEW, "billing.pay_here", "till"):
        assert secret not in text


@pytest.mark.parametrize("notify", [None, []])
async def test_an_alert_that_names_no_one_tells_every_super(notify):
    supers = people(2)
    stand, sms = Stand([], supers), FakeSmsGateway()
    await notice(stand, sms, FakeClock(AT)).alert(alert(7, "payment_signature_mismatch", "critical", notify))
    assert stand.asked == [None]
    assert [s.to for s in sms.sent] == [r.phone for r in supers]
    assert sms.sent[0].body == body("critical", "payment signature mismatch")


@pytest.mark.parametrize("known", [False, True], ids=["unknown ids", "no phone on file"])
async def test_named_staff_no_one_can_text_fall_back_to_every_super(caplog, known):
    caplog.set_level(logging.INFO)
    named, supers = [AlertRecipient(uuid4(), None) for _ in range(2)], people(1)
    stand, sms = Stand(named if known else [], supers), FakeSmsGateway()
    await notice(stand, sms, FakeClock(AT)).alert(alert(11, notify=[r.user_id for r in named]))
    assert stand.asked == [[r.user_id for r in named], None]
    assert [s.to for s in sms.sent] == [supers[0].phone]
    assert "security_notice.to_supers" in logged(caplog)


@pytest.mark.parametrize("severity", ["low", "medium", "unknown"])
async def test_low_and_medium_alerts_stay_in_the_audit_log(severity):
    stand, sms = Stand([], people(1)), FakeSmsGateway()
    await notice(stand, sms, FakeClock(AT)).alert(alert(8, severity=severity))
    assert (stand.asked, sms.sent) == ([], [])


async def test_one_recipient_failing_or_without_a_phone_does_not_keep_the_others_from_being_told(caplog):
    caplog.set_level(logging.INFO)
    named = [AlertRecipient(uuid4(), None), *people(3)]
    stand, sms = Stand(named, []), FakeSmsGateway()
    sms.fail_next("permanent")
    sms.fail_next("indeterminate")
    await notice(stand, sms, FakeClock(AT)).alert(alert(9, notify=[r.user_id for r in named]))

    assert [s.to for s in sms.sent] == PHONES[1:]
    assert sms.resends_after_indeterminate == 0
    events = [(r.__dict__.get("event"), r.__dict__.get("user")) for r in caplog.records]
    assert ("security_notice.no_phone", str(named[0].user_id)) in events
    assert ("security_notice.refused", str(named[1].user_id)) in events
    assert ("security_notice.indeterminate", str(named[2].user_id)) in events
    told = next(r for r in caplog.records if r.__dict__.get("event") == "security_notice.sent")
    assert (told.__dict__["told"], told.__dict__["unknown"]) == (1, 1)


async def test_a_temporary_failure_holds_the_stream_and_its_retry_is_not_quieted():
    named = people(2)
    stand, sms = Stand(named, []), FakeSmsGateway()
    n = notice(stand, sms, FakeClock(AT), always=())
    sms.fail_next("temporary")
    event = alert(10, "payment_signature_mismatch", notify=[r.user_id for r in named])
    with pytest.raises(SmsTemporary) as e:
        await n.alert(event)
    assert held_back(e.value)
    await n.alert(event)
    assert [s.to for s in sms.sent] == [r.phone for r in named]


async def test_a_rule_goes_quiet_after_it_is_told_unless_it_is_always_told_or_worse_arrives(caplog):
    caplog.set_level(logging.INFO)
    supers = people(1)
    clock = FakeClock(AT)
    stand, sms = Stand([], supers), FakeSmsGateway()
    n = notice(stand, sms, clock)

    await n.alert(alert(20, "payment_signature_mismatch"))
    await n.alert(alert(21, "payment_signature_mismatch"))
    assert len(sms.sent) == 1 and logged(caplog)[-1] == "security_notice.quiet"
    await n.alert(alert(22, "payment_signature_mismatch", "critical"))
    await n.alert(alert(23, "payment_signature_mismatch", "high"))
    assert [s.idempotency_key.split(":")[1] for s in sms.sent] == ["20", "22"]

    await n.alert(alert(24, "sms_wording_changed"))
    await n.alert(alert(25, "sms_wording_changed"))
    assert [s.idempotency_key.split(":")[1] for s in sms.sent][-2:] == ["24", "25"]

    clock.advance(901)
    await n.alert(alert(26, "payment_signature_mismatch"))
    assert sms.sent[-1].idempotency_key.startswith("security_alert:26:")


@pytest.mark.parametrize("case", ["no one", "no phone", "all refused"])
async def test_an_alert_that_reached_no_one_is_an_error_and_does_not_quiet_its_rule(caplog, case):
    caplog.set_level(logging.INFO)
    supers = {"no one": [], "no phone": [AlertRecipient(uuid4(), None)], "all refused": people(2)}[case]
    stand, sms = Stand([], supers), FakeSmsGateway()
    n = notice(stand, sms, FakeClock(AT), always=())
    if case == "all refused":
        sms.fail_next("permanent")
        sms.fail_next("permanent")
    await n.alert(alert(40, "payment_signature_mismatch"))
    unreached = [r for r in caplog.records if r.__dict__.get("event") == "security_notice.unreached"]
    assert [(r.levelno, r.__dict__["recipients"]) for r in unreached] == [(logging.ERROR, len(supers))]
    assert "security_notice.sent" not in logged(caplog)
    stand.supers = people(1)
    await n.alert(alert(41, "payment_signature_mismatch"))
    assert sms.sent[-1].idempotency_key.startswith("security_alert:41:")


async def test_an_indeterminate_send_counts_as_reached_and_quiets_the_rule(caplog):
    caplog.set_level(logging.INFO)
    stand, sms = Stand([], people(1)), FakeSmsGateway()
    n = notice(stand, sms, FakeClock(AT), always=())
    sms.fail_next("indeterminate")
    await n.alert(alert(50, "payment_signature_mismatch"))
    told = next(r for r in caplog.records if r.__dict__.get("event") == "security_notice.sent")
    assert (told.__dict__["told"], told.__dict__["unknown"]) == (0, 1)
    await n.alert(alert(51, "payment_signature_mismatch"))
    assert not any(s.idempotency_key.startswith("security_alert:51:") for s in sms.sent)


async def test_a_zero_window_never_quiets():
    stand, sms = Stand([], people(1)), FakeSmsGateway()
    n = notice(stand, sms, FakeClock(AT), quiet=0)
    for i in range(3):
        await n.alert(alert(30 + i, "payment_signature_mismatch"))
    assert len(sms.sent) == 3


async def test_an_alert_no_one_can_be_texted_moves_unreached_from_0_to_1_and_sent_stays_0():
    ops = Metrics("worker")
    tally = WorkerMetrics(ops).tally(NOTICE_LOOP, NOTICE_OUTCOMES)
    stand, sms = Stand([], [AlertRecipient(uuid4(), None)]), FakeSmsGateway()

    def counts() -> dict[str, float | None]:
        return {o: sample(ops, "rada_worker_items_total", loop="security_notice", outcome=o) for o in NOTICE_OUTCOMES}

    assert counts() == {"sent": 0, "unreached": 0, "quiet": 0}
    await notice(stand, sms, FakeClock(AT), always=(), tally=tally).alert(alert(60, "payment_signature_mismatch"))
    assert counts() == {"sent": 0, "unreached": 1, "quiet": 0}


async def test_each_told_of_alert_counts_once_and_a_retried_one_once():
    counted: list[str] = []
    stand, sms = Stand([], people(1)), FakeSmsGateway()
    n = notice(stand, sms, FakeClock(AT), always=(), tally=counted.append)
    await n.alert(alert(70, "payment_signature_mismatch", severity="medium"))
    sms.fail_next("temporary")
    with pytest.raises(SmsTemporary):
        await n.alert(alert(71, "payment_signature_mismatch"))
    await n.alert(alert(71, "payment_signature_mismatch"))
    await n.alert(alert(72, "payment_signature_mismatch"))
    assert counted == ["sent", "quiet"]
