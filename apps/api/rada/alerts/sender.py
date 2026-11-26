"""Sends queued notices, one pass per call: claim, `begin_send`, read the wording, render, hand to the gateway,
`mark`.

The worker loops and schedules it. A row that fails is counted and logged here and never raised; only a pass that
cannot start (the claim itself fails) raises. Nothing logged carries a destination, a claim token or a body.
"""

import asyncio
import logging
import math
from collections import Counter, deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Literal, NamedTuple

from rada.adapters.clock.port import Clock
from rada.adapters.errors import AdapterError, Permanent, Temporary
from rada.adapters.push.port import PushGateway, PushResult
from rada.adapters.sms.meter import BudgetExceeded, MeterUnavailable
from rada.adapters.sms.port import PROVIDER_NAME_RULE, SmsGateway, SmsResult, provider_id_ok, provider_name_ok
from rada.adapters.sms.wording import RenderRefused, Wordings
from rada.alerts.models import Claimed, Outcome
from rada.alerts.notices import LOST_CLAIM, Notices
from rada.core.errors import Conflict, RadaError, error_code

log = logging.getLogger("rada.alerts.sender")

FaultStep = Literal["begin_send", "mark", "mark_lost", "release"]

PARKED_CODES = frozenset({"insufficient_balance", "invalid_credentials", "mismatch_sender_id"})
"""Provider conditions that are the platform's, not the message's: wait without spending an attempt."""

PUSH = "push"
PUSH_TITLE = "Rada"
PUSH_DISABLED = "push_disabled"
UNREGISTERED = "device_not_registered"

Decision = tuple[Outcome, str | None, int | None]


class Attempt(NamedTuple):
    """What one send did, as `notification_mark` takes it. `provider_ref` is the provider's id for a `sent` message,
    how its delivery reports find the row; none when the provider gave no id in the port's grammar."""

    outcome: Outcome
    error: str | None = None
    retry_after: int | None = None
    provider_ref: str | None = None


@dataclass(frozen=True)
class SendRun:
    """What one pass did.

    `outcomes` counts the outcomes marked and `reasons` the error codes marked with them. `skipped` rows had lost
    their claim before anything was sent; `released` rows were handed back unsent because `stop` was set; `faults`
    counts the steps that failed for a row (`FaultStep`), whose rows the sweep settles. `more`
    is true when the claim came back full: another pass will likely find work. A short claim does not prove the
    queue empty, because the claim looks at `limit` rows and returns only those it claimed.
    """

    claimed: int
    more: bool
    outcomes: Mapping[str, int]
    reasons: Mapping[str, int]
    skipped: int
    released: int
    faults: Mapping[str, int]


class NoticeSender:
    """`gateway` is the composed one, `sms.select(settings, meter=PgCostMeter(db), purpose="notice")`, so the budget,
    the retries and the cost settle all happen inside `send`. `send_deadline` bounds one whole send, retries
    included (the composed gateway is bounded at about 55 s, plus the meter's two calls); past it the row is
    `unknown`, never resent. Keep the claim's lease above it, so a slow send is not swept from under the worker.
    The gateway's `name` is marked with every `sent` row, so it must fit the database's grammar. `wordings` gives
    each row's template, `SmsWordings(db)` in the worker, so the text staff last saved goes out."""

    def __init__(
        self,
        notices: Notices,
        gateway: SmsGateway,
        clock: Clock,
        *,
        wordings: Wordings,
        concurrency: int = 4,
        send_deadline: float = 70.0,
        mark_attempts: int = 3,
        mark_backoff: float = 0.5,
        push: PushGateway | None = None,
    ):
        if concurrency < 1 or send_deadline <= 0 or mark_attempts < 1 or mark_backoff < 0:
            raise ValueError("concurrency and mark_attempts are at least 1, send_deadline above 0")
        if not all(provider_name_ok(g.name) for g in (gateway, push) if g is not None):
            raise ValueError(PROVIDER_NAME_RULE)
        self.notices = notices
        self.gateway = gateway
        self.push = push
        self.clock = clock
        self.wordings = wordings
        self.concurrency = concurrency
        self.send_deadline = send_deadline
        self.mark_attempts = mark_attempts
        self.mark_backoff = mark_backoff

    def max_claim(self, lease_seconds: int) -> int:
        """The most rows one pass may claim under `lease_seconds`; `run_once` refuses more."""
        return max_claim(self.concurrency, self.send_deadline, lease_seconds)

    async def run_once(self, worker_name: str, limit: int, lease_seconds: int, stop: asyncio.Event) -> SendRun:
        """One pass over at most `limit` claimed rows, `concurrency` at a time. `stop` is checked before each row: the
        rows in flight finish, and every row not yet begun is released back to the queue in its own place.

        A claim the lease cannot cover is refused before anything is claimed: rows past what `concurrency` sends of
        `send_deadline` each fit in `lease_seconds` would only lose their claim and wait for the sweep, so a
        misconfigured worker fails its first pass loudly instead of wasting claims every pass."""
        if limit > self.max_claim(lease_seconds):
            raise ValueError("claim_exceeds_lease")
        rows = await self.notices.claim(worker_name, limit=limit, lease_seconds=lease_seconds)
        tally = _Tally()
        queue = deque(rows)

        async def drain() -> None:
            while queue:
                row = queue.popleft()
                if stop.is_set():
                    await self._release(row, tally)
                else:
                    await self._send(row, tally)

        await asyncio.gather(*(drain() for _ in range(min(self.concurrency, len(rows)))))
        return tally.result(len(rows), more=len(rows) >= limit)

    async def _send(self, row: Claimed, tally: "_Tally") -> None:
        try:
            began = await self.notices.begin_send(row)
        except Exception as e:
            tally.fault("begin_send", row, e)
            return
        if not began:
            tally.skip(row)
            return
        attempt = await self._attempt(row)
        if await self._mark(row, attempt, tally):
            tally.outcomes[attempt.outcome] += 1
            if attempt.error:
                tally.reasons[attempt.error] += 1

    async def _attempt(self, row: Claimed) -> Attempt:
        try:
            template = await self.wordings.template(row.template)
        except RenderRefused as e:
            return Attempt("failed", e.code)
        except Exception as e:
            return Attempt("retry", error_code(e))
        try:
            body = template.render(row.params)
        except RenderRefused as e:
            return Attempt("failed", e.code)
        push = self.push if row.channel == PUSH else None
        if row.channel == PUSH and push is None:
            return Attempt("failed", PUSH_DISABLED)
        try:
            async with asyncio.timeout(self.send_deadline):
                result: PushResult | SmsResult
                if push is not None:
                    data = {"alert_id": str(row.alert_id)} if row.alert_id else {}
                    result = await push.send(row.destination, PUSH_TITLE, body, data, row.idempotency_key)
                else:
                    result = await self.gateway.send(row.destination, body, row.idempotency_key)
        except TimeoutError:
            return Attempt("unknown", "send_timeout")
        except AdapterError as e:
            if row.channel == PUSH and e.code == UNREGISTERED:
                await self._forget_device(row)
            return Attempt(*classify(e))
        except Exception as e:
            return Attempt("unknown", error_code(e))
        if not result.accepted:
            return Attempt("failed", "provider_rejected")
        return Attempt("sent", provider_ref=result.provider_id if provider_id_ok(result.provider_id) else None)

    def _provider(self, row: Claimed) -> str:
        return self.push.name if row.channel == PUSH and self.push is not None else self.gateway.name

    async def _forget_device(self, row: Claimed) -> None:
        """Expo said at send time the device is gone; a failure here is logged and left to the receipts job."""
        try:
            await self.notices.push_token_disable(row.destination, UNREGISTERED)
        except Exception as e:
            fields = _fields("alerts.push_token_disable_failed", row, error=error_code(e))
            log.warning("push token not disabled", extra=fields)

    async def _release(self, row: Claimed, tally: "_Tally") -> None:
        """Queued again in its own place, with no attempt counted and no error recorded. A row the claim no longer
        holds queued is left be and counted skipped; a failure leaves it to the sweep once the lease lapses."""
        try:
            released = await self._retried(lambda: self.notices.release(row))
        except Exception as e:
            tally.fault("release", row, e)
            return
        if not released:
            tally.skip(row)
            return
        tally.released += 1
        log.info("notice released unsent", extra=_fields("alerts.notice_released", row))

    async def _mark(self, row: Claimed, attempt: Attempt, tally: "_Tally") -> bool:
        outcome, error = attempt.outcome, attempt.error
        try:
            status = await self._retried(
                lambda: self.notices.mark(
                    row,
                    outcome,
                    error,
                    attempt.retry_after,
                    provider=self._provider(row),
                    provider_ref=attempt.provider_ref,
                )
            )
        except Exception as e:
            lost = isinstance(e, Conflict) and e.code == LOST_CLAIM
            tally.fault("mark_lost" if lost else "mark", row, e)
            return False
        level = logging.INFO if outcome in ("sent", "parked", "retry") else logging.WARNING
        fields = _fields("alerts.notice_marked", row, outcome=outcome, error=error, status=status)
        log.log(level, "notice marked", extra=fields)
        return True

    async def _retried[T](self, call: Callable[[], Awaitable[T]]) -> T:
        """Repeats `call` on a database error that says to retry, `mark_attempts` in all with `mark_backoff` doubling.
        Only for what the same claim may repeat safely: a mark of the same outcome, or a release."""
        for n in range(self.mark_attempts - 1):
            try:
                return await call()
            except RadaError as e:
                if not e.retryable:
                    raise
                await self.clock.sleep(self.mark_backoff * 2**n)
        return await call()


def max_claim(concurrency: int, send_deadline: float, lease_seconds: int) -> int:
    """The claim rule: `concurrency` sends at a time, each allowed `send_deadline`, so under a lease at least one send
    long the last row of a pass still begins with a full send's time left (`begin_send` refuses a lapsed lease). A
    pure function of the settings, so the worker refuses bad settings at start-up by the same rule."""
    return concurrency * max(1, lease_seconds // math.ceil(send_deadline))


def classify(e: AdapterError) -> Decision:
    """The port's error family onto `notification_mark`. A budget refusal, a meter that cannot be reached and an
    empty provider balance are the platform's conditions, so they park without spending one of the row's five
    attempts; any other temporary error retries; permanent fails; indeterminate, or anything unclassified, is
    `unknown` and never resent."""
    code = error_code(e)
    if isinstance(e, BudgetExceeded | MeterUnavailable) or code in PARKED_CODES:
        return "parked", code, e.retry_after
    if isinstance(e, Temporary):
        return "retry", code, e.retry_after
    if isinstance(e, Permanent):
        return "failed", code, None
    return "unknown", code, None


class _Tally:
    def __init__(self) -> None:
        self.outcomes: Counter[str] = Counter()
        self.reasons: Counter[str] = Counter()
        self.faults: Counter[str] = Counter()
        self.skipped = 0
        self.released = 0

    def skip(self, row: Claimed) -> None:
        self.skipped += 1
        log.info("notice claim lost before sending", extra=_fields("alerts.notice_skipped", row))

    def fault(self, step: FaultStep, row: Claimed, e: BaseException) -> None:
        self.faults[step] += 1
        log.warning("notice step failed", extra=_fields("alerts.notice_fault", row, step=step, error=error_code(e)))

    def result(self, claimed: int, *, more: bool) -> SendRun:
        return SendRun(
            claimed, more, dict(self.outcomes), dict(self.reasons), self.skipped, self.released, dict(self.faults)
        )


def _fields(event: str, row: Claimed, **extra: object) -> dict[str, object]:
    return {"event": event, "notification_id": row.id, "template": row.template, **extra}
