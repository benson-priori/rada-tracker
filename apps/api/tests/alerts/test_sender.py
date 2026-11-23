"""The notice sender over the published procedures (`RecordingDb`) and the fake gateway: every outcome of a send
lands on the mark the contract names, one failing row never stops the pass, `stop` hands unsent rows back, and
nothing it logs carries a destination, a claim token or a body."""

import ast
import asyncio
import inspect
import logging
from dataclasses import asdict
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest

from rada.adapters.clock.fake import FakeClock
from rada.adapters.errors import AdapterError
from rada.adapters.push import FakePushGateway
from rada.adapters.sms.decorators import with_cost_reporting, with_retry
from rada.adapters.sms.fake import FakeSmsGateway
from rada.adapters.sms.meter import BudgetExceeded, MeterUnavailable
from rada.adapters.sms.pg_meter import PgCostMeter
from rada.adapters.sms.port import SmsIndeterminate, SmsPermanent, SmsResult, SmsTemporary
from rada.adapters.sms.wording import CATALOGUE, RenderRefused, SeedWordings, Template
from rada.alerts import sender as sender_module
from rada.alerts.models import Claimed
from rada.alerts.notices import Notices
from rada.alerts.sender import FaultStep, NoticeSender, SendRun, max_claim
from rada.alerts.store import AlertsStore
from rada.core.errors import Conflict, DbUnavailable, Invalid, error_code
from rada.fleet.store import FleetStore
from tests.contract import RecordingDb
from tests.fleet.test_fleet_pg import digits, owner_and_tenant

TENANT, USER = uuid4(), uuid4()
PHONE = "+254712345678"
TOKEN = 987_654_321
PARAMS = {"plate": "KDA 123X"}
STATUS = {"sent": "sent", "retry": "queued", "failed": "failed", "unknown": "unknown", "parked": "parked"}


def row(n: int = 1, template: str = "install.vehicle_live", params: dict[str, Any] | None = None) -> dict[str, Any]:
    claimed = Claimed(
        n, TENANT, USER, "sms", template, PARAMS if params is None else params, 0, None, f"ntf:{n}", PHONE, TOKEN + n
    )
    return asdict(claimed)


def marked(outcome: str, *_: object) -> str:
    return STATUS[outcome]


def worker_db(rows: list[dict[str, Any]], **script: Any) -> RecordingDb:
    return RecordingDb(
        "rada_worker",
        {
            "alerts.notification_claim_batch": rows,
            "alerts.notification_begin_send": None,
            "alerts.notification_release": None,
            "alerts.notification_mark": lambda _id, _claim, outcome, *rest: marked(outcome),
            **script,
        },
    )


def sender(db: RecordingDb, gateway: Any = None, **kw: Any) -> NoticeSender:
    kw.setdefault("send_deadline", 5.0)
    kw.setdefault("wordings", SeedWordings())
    return NoticeSender(Notices(db), gateway or FakeSmsGateway(), FakeClock(), **kw)  # type: ignore[arg-type]


async def run(s: NoticeSender, limit: int = 10, stop: asyncio.Event | None = None) -> SendRun:
    return await s.run_once("worker-1", limit, 120, stop or asyncio.Event())


def marks(db: RecordingDb) -> list[tuple]:
    return [args for fn, args in db.calls if fn == "alerts.notification_mark"]


def releases(db: RecordingDb) -> list[tuple]:
    return [args for fn, args in db.calls if fn == "alerts.notification_release"]


class Scripted:
    """A gateway that answers each send with the next scripted error or result."""

    name = "scripted"

    def __init__(self, *answers: object, delay: float = 0.0):
        self.answers = list(answers)
        self.delay = delay
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to_e164: str, body: str, idempotency_key: str) -> SmsResult:
        if self.delay:
            await asyncio.sleep(self.delay)
        answer = self.answers.pop(0) if self.answers else SmsResult("p-1", True, 80, 1)
        if isinstance(answer, BaseException):
            raise answer
        self.sent.append((to_e164, body, idempotency_key))
        return answer  # type: ignore[return-value]


async def test_a_notice_goes_claim_begin_send_render_send_mark_in_that_order():
    db, gateway = worker_db([row()]), FakeSmsGateway()
    result = await run(sender(db, gateway), limit=10)
    assert [fn for fn, _ in db.calls] == [
        "alerts.notification_claim_batch",
        "alerts.notification_begin_send",
        "alerts.notification_mark",
    ]
    assert db.args_of("alerts.notification_claim_batch") == ("worker-1", 10, 120)
    assert db.args_of("alerts.notification_begin_send") == (1, TOKEN + 1)
    [sms] = gateway.sent
    assert (sms.to, sms.body, sms.idempotency_key) == (
        PHONE,
        CATALOGUE["install.vehicle_live"].seeded.render(PARAMS),
        "ntf:1",
    )
    assert marks(db) == [(1, TOKEN + 1, "sent", None, None, "fake", sms.result.provider_id)]
    assert result == SendRun(1, False, {"sent": 1}, {}, 0, 0, {})


@pytest.mark.parametrize(
    ("error", "mark"),
    [
        (SmsTemporary("provider_unavailable", retry_after=12), ("retry", "provider_unavailable", 12)),
        (BudgetExceeded(retry_after=7200), ("parked", "sms_budget_exceeded", 7200)),
        (MeterUnavailable("sms_budget_unavailable", retry_after=30), ("parked", "sms_budget_unavailable", 30)),
        (SmsTemporary("insufficient_balance", retry_after=3600), ("parked", "insufficient_balance", 3600)),
        (SmsTemporary("provider_unavailable", retry_after=0), ("retry", "provider_unavailable", 1)),
        (SmsPermanent("invalid_msisdn"), ("failed", "invalid_msisdn", None)),
        (SmsIndeterminate("response_lost"), ("unknown", "response_lost", None)),
        (AdapterError("odd_family"), ("unknown", "odd_family", None)),
        (RuntimeError("boom with +254712345678"), ("unknown", "runtime_error", None)),
    ],
)
async def test_each_outcome_of_a_send_is_marked_as_the_contract_names_it(error, mark):
    db = worker_db([row()])
    result = await run(sender(db, Scripted(error)))
    assert marks(db) == [(1, TOKEN + 1, *mark)]
    assert result.outcomes == {mark[0]: 1} and result.reasons == {mark[1]: 1}


@pytest.mark.parametrize("provider_id", ["", "has space", "x" * 101, "ATXid_1" + chr(10)])
async def test_a_sent_message_with_no_usable_id_is_marked_sent_with_no_ref(provider_id):
    """The database refuses a ref outside the port's grammar, and a refused mark would leave a message that went out
    to the sweep as `unknown`; so the sender passes none, and no delivery report can find the row."""
    db = worker_db([row()])
    result = await run(sender(db, Scripted(SmsResult(provider_id, True, 80, 1))))
    assert marks(db) == [(1, TOKEN + 1, "sent", None, None)] and result.outcomes == {"sent": 1}


@pytest.mark.parametrize("name", ["", "Africas_Talking", "africa's talking", "9sms", "a" * 33, "fake" + chr(10)])
def test_a_gateway_whose_name_the_database_would_refuse_is_refused_at_start_up(name):
    """Every `sent` mark carries the name, so a bad one would fail every mark and leave every sent row `unknown`."""
    gateway = Scripted()
    gateway.name = name
    with pytest.raises(ValueError, match="gateway's name"):
        sender(worker_db([]), gateway)


async def test_a_send_the_provider_does_not_accept_is_failed():
    db = worker_db([row()])
    await run(sender(db, Scripted(SmsResult("p-1", False, None, 1))))
    assert marks(db) == [(1, TOKEN + 1, "failed", "provider_rejected", None)]


async def test_a_send_past_its_deadline_is_unknown_and_never_resent():
    db, gateway = worker_db([row()]), Scripted(delay=1.0)
    await run(sender(db, gateway, send_deadline=0.05))
    assert marks(db) == [(1, TOKEN + 1, "unknown", "send_timeout", None)]
    assert gateway.sent == []


@pytest.mark.parametrize(
    ("template", "params", "code"),
    [("alert.unheard_of", PARAMS, "template_unknown"), ("install.vehicle_live", {}, "params_invalid")],
)
async def test_a_notice_that_cannot_be_written_is_failed_after_begin_send_and_nothing_is_sent(template, params, code):
    db, gateway = worker_db([row(template=template, params=params)]), FakeSmsGateway()
    await run(sender(db, gateway))
    assert [fn for fn, _ in db.calls][1:] == ["alerts.notification_begin_send", "alerts.notification_mark"]
    assert marks(db) == [(1, TOKEN + 1, "failed", code, None)]
    assert gateway.sent == []


class Reworded:
    def __init__(self, text: str = "Rada: {plate} is live. Open the Rada app.", fault: Exception | None = None):
        self.text, self.fault, self.keys = text, fault, []

    async def template(self, key: str) -> Template:
        self.keys.append(key)
        if self.fault:
            raise self.fault
        return CATALOGUE[key].template(self.text)


async def test_the_wording_the_reader_gives_is_the_one_sent():
    db, gateway, wordings = worker_db([row()]), FakeSmsGateway(), Reworded()
    await run(sender(db, gateway, wordings=wordings))
    assert wordings.keys == ["install.vehicle_live"]
    assert [sms.body for sms in gateway.sent] == ["Rada: KDA 123X is live. Open the Rada app."]


@pytest.mark.parametrize(
    ("fault", "outcome", "code"),
    [
        (RenderRefused("no wording for this template", "template_unknown"), "failed", "template_unknown"),
        (DbUnavailable("down"), "retry", "db_unavailable"),
        (RuntimeError("reader bug"), "retry", "runtime_error"),
    ],
)
async def test_a_wording_read_that_fails_is_failed_when_refused_and_retried_otherwise(fault, outcome, code):
    db, gateway = worker_db([row()]), FakeSmsGateway()
    await run(sender(db, gateway, wordings=Reworded(fault=fault)))
    assert marks(db) == [(1, TOKEN + 1, outcome, code, None)]
    assert gateway.sent == []


def lost(*_: object) -> None:
    raise Conflict("the claim no longer holds the row", "notification_state")


async def test_a_claim_lost_before_begin_send_is_skipped_never_sent_and_never_marked():
    db, gateway = worker_db([row()], **{"alerts.notification_begin_send": lost}), FakeSmsGateway()
    result = await run(sender(db, gateway))
    assert (result.skipped, gateway.sent, marks(db)) == (1, [], [])


def down(*_: object) -> None:
    raise DbUnavailable("ConnectionRefusedError")


async def test_a_begin_send_that_fails_leaves_the_row_to_the_sweep_and_sends_nothing():
    db, gateway = worker_db([row()], **{"alerts.notification_begin_send": down}), FakeSmsGateway()
    result = await run(sender(db, gateway))
    assert (result.faults, gateway.sent, marks(db)) == ({"begin_send": 1}, [], [])


async def test_a_mark_that_fails_retryably_is_retried_with_backoff_for_the_same_claim():
    calls = []

    def flaky(*args: object) -> str:
        calls.append(args)
        if len(calls) < 3:
            raise DbUnavailable("OSError")
        return "sent"

    db, gateway = worker_db([row()], **{"alerts.notification_mark": flaky}), FakeSmsGateway()
    s = sender(db, gateway)
    result = await run(s)
    assert result.outcomes == {"sent": 1} and result.faults == {}
    [sms] = gateway.sent
    assert calls == [(1, TOKEN + 1, "sent", None, None, "fake", sms.result.provider_id)] * 3
    assert s.clock.sleeps == [0.5, 1.0]  # type: ignore[attr-defined]


async def test_a_mark_that_keeps_failing_is_counted_and_left_to_the_sweep():
    db = worker_db([row()], **{"alerts.notification_mark": down})
    result = await run(sender(db))
    assert result.outcomes == {} and result.faults == {"mark": 1}


async def test_a_mark_refused_because_the_claim_was_taken_back_is_counted_as_lost():
    db = worker_db([row()], **{"alerts.notification_mark": lost})
    assert (await run(sender(db))).faults == {"mark_lost": 1}


async def test_a_mark_refused_for_its_input_is_not_retried():
    calls = []

    def invalid(*args: object) -> None:
        calls.append(args)
        raise Invalid("bad error code", "error_invalid")

    db = worker_db([row()], **{"alerts.notification_mark": invalid})
    assert (await run(sender(db))).faults == {"mark": 1} and len(calls) == 1


async def test_one_failing_row_never_stops_the_others():
    db = worker_db([row(1), row(2), row(3)])
    gateway = Scripted(RuntimeError("boom"), SmsResult("p-2", True, 80, 1), SmsPermanent("invalid_msisdn"))
    result = await run(sender(db, gateway, concurrency=1))
    assert [m[2] for m in marks(db)] == ["unknown", "sent", "failed"]
    assert result.outcomes == {"unknown": 1, "sent": 1, "failed": 1}


async def test_rows_not_begun_when_stop_is_set_are_handed_back_at_once_without_an_attempt():
    db, gateway, stop = worker_db([row(1), row(2), row(3)]), FakeSmsGateway(), asyncio.Event()
    stop.set()
    result = await run(sender(db, gateway), stop=stop)
    assert gateway.sent == [] and "alerts.notification_begin_send" not in [fn for fn, _ in db.calls]
    assert releases(db) == [(n, TOKEN + n) for n in (1, 2, 3)] and marks(db) == []
    assert (result.released, result.outcomes, result.skipped, result.faults) == (3, {}, 0, {})


async def test_stop_set_mid_pass_lets_the_row_in_flight_finish_and_releases_the_rest():
    stop = asyncio.Event()

    class Stopping(Scripted):
        async def send(self, to_e164: str, body: str, idempotency_key: str) -> SmsResult:
            stop.set()
            return await super().send(to_e164, body, idempotency_key)

    db = worker_db([row(1), row(2), row(3)])
    result = await run(sender(db, Stopping(), concurrency=1), stop=stop)
    assert [m[2:] for m in marks(db)] == [("sent", None, None, "scripted", "p-1")]
    assert releases(db) == [(2, TOKEN + 2), (3, TOKEN + 3)]
    assert (result.outcomes, result.released) == ({"sent": 1}, 2)


def stopped() -> asyncio.Event:
    stop = asyncio.Event()
    stop.set()
    return stop


async def test_a_release_the_claim_no_longer_holds_is_skipped_and_left_be():
    db = worker_db([row(1), row(2)], **{"alerts.notification_release": lost})
    result = await run(sender(db), stop=stopped())
    assert (result.skipped, result.released, result.faults, marks(db)) == (2, 0, {}, [])


async def test_a_release_that_fails_retryably_is_retried_with_backoff_for_the_same_claim():
    calls = []

    def flaky(*args: object) -> None:
        calls.append(args)
        if len(calls) < 2:
            raise DbUnavailable("OSError")

    db = worker_db([row()], **{"alerts.notification_release": flaky})
    s = sender(db)
    result = await run(s, stop=stopped())
    assert (result.released, result.faults, calls) == (1, {}, [(1, TOKEN + 1)] * 2)
    assert s.clock.sleeps == [0.5]  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("error", "calls"),
    [
        (DbUnavailable("OSError"), 3),
        (Invalid("bad claim", "params_invalid"), 1),
        (RuntimeError("boom"), 1),
    ],
)
async def test_a_release_that_fails_is_counted_and_left_to_the_sweep(error, calls):
    def failing(*_: object) -> None:
        raise error

    db = worker_db([row()], **{"alerts.notification_release": failing})
    result = await run(sender(db), stop=stopped())
    assert (result.faults, result.released, result.skipped, marks(db)) == ({"release": 1}, 0, 0, [])
    assert len(releases(db)) == calls


async def test_sends_run_concurrently_up_to_the_limit_and_no_further():
    in_flight, peak, gate = 0, 0, asyncio.Event()

    class Gated(Scripted):
        async def send(self, to_e164: str, body: str, idempotency_key: str) -> SmsResult:
            nonlocal in_flight, peak
            in_flight += 1
            peak = max(peak, in_flight)
            if peak == 3:
                gate.set()
            await gate.wait()
            in_flight -= 1
            return await super().send(to_e164, body, idempotency_key)

    db = worker_db([row(n) for n in range(1, 8)])
    result = await asyncio.wait_for(run(sender(db, Gated(), concurrency=3)), 5)
    assert peak == 3 and result.outcomes == {"sent": 7}


async def test_more_is_true_only_when_the_claim_came_back_full():
    assert (await run(sender(worker_db([row(1), row(2)])), limit=2)).more is True
    assert (await run(sender(worker_db([row(1)])), limit=2)).more is False
    assert (await run(sender(worker_db([])), limit=2)) == SendRun(0, False, {}, {}, 0, 0, {})


async def test_a_claim_that_fails_raises_because_the_whole_pass_could_not_start():
    with pytest.raises(DbUnavailable):
        await run(sender(worker_db([], **{"alerts.notification_claim_batch": down})))


async def test_nothing_logged_carries_the_destination_the_claim_token_or_the_body(caplog):
    caplog.set_level(logging.DEBUG)
    gateway = Scripted(
        RuntimeError("boom " + PHONE), SmsResult("p-2", True, 80, 1), SmsPermanent("invalid_msisdn"), delay=0
    )
    db = worker_db([row(1), row(2), row(3), row(4)], **{"alerts.notification_mark": lambda *a: marked(a[2])})
    await run(sender(db, gateway, concurrency=1))
    body = CATALOGUE["install.vehicle_live"].seeded.render(PARAMS)
    events = {r.__dict__.get("event") for r in caplog.records}
    assert {"alerts.notice_marked"} <= events
    for record in caplog.records:
        text = record.getMessage() + " " + " ".join(str(v) for v in record.__dict__.values())
        for secret in (PHONE, "712345678", str(TOKEN + 1), str(TOKEN + 2), body):
            assert secret not in text, f"{record.__dict__.get('event')} carries {secret!r}"


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (OSError("disk full near +254712345678"), "os_error"),
        (SmsTemporary("Provider-Busy!"), "sms_temporary"),
        (type("_9Lives", (Exception,), {})(), "error_9_lives"),
    ],
)
async def test_a_code_outside_the_grammar_is_marked_by_the_one_rule_in_rada_core_errors(error, code):
    """`notification_mark` accepts `^[a-z][a-z0-9_]{0,63}$` only, and the outbox parks by the same rule."""
    db = worker_db([row()])
    await run(sender(db, Scripted(error)))
    assert error_code(error) == code and marks(db)[0][3] == code


class SettleFails:
    """A meter whose reserve works and whose settle always fails: the provider has been called by then."""

    def __init__(self) -> None:
        self.reserved: list[str] = []

    async def reserve(self, key: str, estimated_cents: int, purpose: str) -> None:
        self.reserved.append(key)

    async def settle(self, key: str, actual_cents: int | None, outcome: str) -> None:
        raise MeterUnavailable("sms_budget_unavailable", retry_after=30)

    async def healthcheck(self) -> Any:
        raise NotImplementedError


async def test_a_settle_that_fails_after_an_accepted_send_still_marks_sent_never_parked():
    """Parking a meter outage is safe only because it can come from the reserve alone, before the provider is
    called: the metered gateway swallows a settle failure. If that ever changed, a sent notice would be parked and
    sent again."""
    fake, meter = FakeSmsGateway(), SettleFails()
    db = worker_db([row()])
    await run(sender(db, with_cost_reporting(fake, meter, purpose="notice")))  # type: ignore[arg-type]
    [sms] = fake.sent
    assert meter.reserved == ["ntf:1"]
    assert marks(db) == [(1, TOKEN + 1, "sent", None, None, "fake", sms.result.provider_id)]


@pytest.mark.parametrize(
    ("concurrency", "deadline", "lease", "limit", "ok"),
    [(4, 70.0, 120, 4, True), (4, 70.0, 120, 5, False), (4, 70.0, 120, 20, False), (2, 10.0, 120, 24, True)],
)
async def test_a_claim_the_lease_cannot_cover_is_refused_before_anything_is_claimed(
    concurrency, deadline, lease, limit, ok
):
    db = worker_db([])
    s = sender(db, concurrency=concurrency, send_deadline=deadline)
    assert s.max_claim(lease) == max_claim(concurrency, deadline, lease), "start-up and run_once apply one rule"
    assert (limit <= max_claim(concurrency, deadline, lease)) is ok
    if ok:
        await s.run_once("worker-1", limit, lease, asyncio.Event())
    else:
        with pytest.raises(ValueError, match="claim_exceeds_lease"):
            await s.run_once("worker-1", limit, lease, asyncio.Event())
        assert db.calls == []


@pytest.mark.parametrize("kw", [{"concurrency": 0}, {"send_deadline": 0}, {"mark_attempts": 0}, {"mark_backoff": -1}])
def test_a_sender_refuses_settings_that_cannot_work(kw):
    with pytest.raises(ValueError):
        sender(worker_db([]), **kw)


async def raise_alerts(api_db, notices: Notices, n: int) -> tuple[UUID, UUID, str]:
    owner, tenant = await owner_and_tenant(api_db)
    vehicle = await FleetStore(api_db).vehicle_create(owner, tenant, f"kd{digits(6)}s")
    for _ in range(n):
        await notices.raise_alert(
            tenant,
            "no_payment",
            "critical",
            f"no_payment:sender:{uuid4().hex[:12]}",
            f"{vehicle.plate}: no M-Pesa on the trip that ended at 14:05",
            "No fare was paid by M-Pesa on this trip.",
            vehicle=vehicle.id,
        )
    return owner, tenant, vehicle.plate


COVERED = {"concurrency": 5, "send_deadline": 5.0, "wordings": SeedWordings()}
"""5 sends of at most 5 s each, 24 times over in a 120 s lease: a claim of 100 fits."""


def metered(fake: FakeSmsGateway, db) -> Any:
    return with_cost_reporting(with_retry(fake), PgCostMeter(db), purpose="notice")


async def test_on_the_real_procedures_an_alert_reaches_its_owner_once_through_the_metered_gateway(api_db, worker_db):
    notices = Notices(worker_db)
    owner, tenant, plate = await raise_alerts(api_db, notices, 1)
    fake = FakeSmsGateway()
    result = await NoticeSender(notices, metered(fake, worker_db), FakeClock(), **COVERED).run_once(
        f"test-{uuid4().hex[:8]}", 100, 120, asyncio.Event()
    )
    [notice] = await AlertsStore(api_db).notifications_list(owner, tenant)
    assert (notice.status, notice.attempts, notice.last_error) == ("sent", 1, None)
    [sms] = [s for s in fake.sent if s.idempotency_key == f"ntf:{notice.id}"]
    assert (
        sms.body
        == f"Rada alert: {plate}: no M-Pesa on the trip that ended at 14:05. No fare was paid by M-Pesa on this trip."
    )
    assert sms.to.startswith("+2547") and result.outcomes.get("sent", 0) >= 1


async def test_two_senders_racing_over_one_queue_send_each_notice_exactly_once(api_db, worker_db):
    notices = Notices(worker_db)
    owner, tenant, _ = await raise_alerts(api_db, notices, 3)
    fakes = [FakeSmsGateway(), FakeSmsGateway()]
    senders = [NoticeSender(notices, metered(f, worker_db), FakeClock(), **COVERED) for f in fakes]
    await asyncio.gather(
        *(s.run_once(f"race-{i}-{uuid4().hex[:8]}", 100, 120, asyncio.Event()) for i, s in enumerate(senders))
    )
    mine = {f"ntf:{n.id}": n for n in await AlertsStore(api_db).notifications_list(owner, tenant)}
    sent = [s.idempotency_key for f in fakes for s in f.sent if s.idempotency_key in mine]
    assert len(mine) == 3 and sorted(sent) == sorted(mine), "each notice went out once, from one sender"
    assert {n.status for n in mine.values()} == {"sent"}


async def test_on_postgres_a_stopping_sender_hands_its_rows_back_unmarked_and_the_next_pass_sends_them(
    api_db, worker_db
):
    notices = Notices(worker_db)
    owner, tenant, _ = await raise_alerts(api_db, notices, 1)
    store, fake = AlertsStore(api_db), FakeSmsGateway()
    s = NoticeSender(notices, metered(fake, worker_db), FakeClock(), **COVERED)
    [before] = await store.notifications_list(owner, tenant)
    stop = asyncio.Event()
    stop.set()
    result = await s.run_once(f"stopping-{uuid4().hex[:8]}", 100, 120, stop)
    [notice] = await store.notifications_list(owner, tenant)
    assert result.released >= 1 and result.faults == {} and fake.sent == []
    assert (notice.status, notice.attempts, notice.last_error) == ("queued", 0, None)
    assert notice.not_before == before.not_before, "back in its own place in the queue"
    await s.run_once(f"next-{uuid4().hex[:8]}", 100, 120, asyncio.Event())
    [notice] = await store.notifications_list(owner, tenant)
    assert (notice.status, notice.attempts, notice.last_error) == ("sent", 1, None)


def test_every_fault_step_the_sender_records_is_exported():
    """The worker zero-starts one series per name in `FaultStep`, so a step recorded without being exported would
    get no series until its first failure (ops' rule 43)."""
    tree = ast.parse(inspect.getsource(sender_module))
    recorded = {
        c.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "fault"
        for c in ast.walk(node.args[0])
        if isinstance(c, ast.Constant) and isinstance(c.value, str)
    }
    assert recorded == set(get_args(FaultStep))


DEVICE = f"ExponentPushToken[{uuid4().hex[:22]}]"


ALERT = uuid4()


def push_row(n: int = 1, alert: UUID | None = ALERT) -> dict[str, Any]:
    return {**row(n), "channel": "push", "destination": DEVICE, "alert_id": alert}


async def test_a_push_notice_goes_to_the_push_gateway_and_is_marked_with_its_name():
    db, sms, push = worker_db([push_row()]), Scripted(), FakePushGateway()
    result = await run(sender(db, sms, push=push))
    [sent] = push.sent
    body = CATALOGUE["install.vehicle_live"].seeded.render(PARAMS)
    assert (sent.device_token, sent.title, sent.body, sent.idempotency_key) == (DEVICE, "Rada", body, "ntf:1")
    assert sent.data == (("alert_id", str(ALERT)),)
    assert sms.sent == []
    assert marks(db) == [(1, TOKEN + 1, "sent", None, None, "fake", sent.result.provider_id)]
    assert result.outcomes == {"sent": 1}


async def test_a_push_notice_with_no_alert_sends_no_data():
    db, push = worker_db([push_row(alert=None)]), FakePushGateway()
    await run(sender(db, Scripted(), push=push))
    [sent] = push.sent
    assert sent.data == ()


async def test_a_push_notice_with_no_push_gateway_is_failed_push_disabled_and_nothing_is_sent():
    db, sms = worker_db([push_row()]), Scripted()
    await run(sender(db, sms))
    assert sms.sent == []
    assert marks(db) == [(1, TOKEN + 1, "failed", "push_disabled", None)]


async def test_a_device_the_provider_says_is_gone_is_failed_and_its_token_disabled():
    db, push = worker_db([push_row()], **{"identity.push_token_disable": True}), FakePushGateway()
    push.fail_next("permanent", code="device_not_registered")
    await run(sender(db, Scripted(), push=push))
    assert marks(db) == [(1, TOKEN + 1, "failed", "device_not_registered", None)]
    assert db.args_of("identity.push_token_disable") == (DEVICE, "device_not_registered")


async def test_a_token_disable_that_fails_is_logged_without_the_token_and_the_row_still_failed(caplog):
    db, push = worker_db([push_row()], **{"identity.push_token_disable": down}), FakePushGateway()
    push.fail_next("permanent", code="device_not_registered")
    await run(sender(db, Scripted(), push=push))
    assert marks(db) == [(1, TOKEN + 1, "failed", "device_not_registered", None)]
    (line,) = [r for r in caplog.records if r.__dict__.get("event") == "alerts.push_token_disable_failed"]
    assert DEVICE not in line.getMessage() + " ".join(str(v) for v in line.__dict__.values())


async def test_push_credentials_the_provider_refuses_park_the_notice():
    db, push = worker_db([push_row()]), FakePushGateway()
    push.fail_next("permanent", code="invalid_credentials")
    await run(sender(db, Scripted(), push=push))
    assert marks(db) == [(1, TOKEN + 1, "parked", "invalid_credentials", None)]
    assert not any(fn == "identity.push_token_disable" for fn, _ in db.calls)


async def test_an_sms_notice_goes_to_sms_even_with_a_push_gateway_set():
    db, sms, push = worker_db([row()]), Scripted(), FakePushGateway()
    await run(sender(db, sms, push=push))
    assert (len(sms.sent), push.sent) == (1, [])
    assert marks(db) == [(1, TOKEN + 1, "sent", None, None, "scripted", "p-1")]
