import asyncio
import logging
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from rada.adapters.errors import RequestMeta
from rada.adapters.payments import PaymentPermanent, PaymentSource
from rada.adapters.payments.port import decode_json
from rada.core.db import Db
from rada.core.errors import Conflict, error_code
from rada.core.records import from_rows
from rada.payments.inbox import PaymentsInbox

log = logging.getLogger("rada.payments.intake")

PARSED, UNPARSEABLE, MISMATCH = "parsed", "unparseable", "mismatch"
ALREADY, UNSUPPORTED, FAILED = "already_judged", "source_unsupported", "failed"
VERDICTS = frozenset({PARSED, UNPARSEABLE, MISMATCH, ALREADY})
NO_VERDICT = frozenset({UNSUPPORTED, FAILED})


@dataclass(frozen=True, slots=True)
class Stored:
    """An inbox row still waiting for a verdict, as `payments.inbox_stuck_list` returns it."""

    id: int
    source: str
    raw: bytes
    headers: dict[str, Any]
    peer: str | None
    received_at: datetime


class PaymentIntake:
    """Judges a stored body: is it from the provider, and does it parse? Then it records the verdict. The webhook
    runs it right after `inbox_append` and the sweeper runs it for rows that waited too long, so a body is judged
    by one code path whenever it arrives. `sources` maps an inbox source (`daraja_c2b`) to the adapter that reads
    it; a row of a source with no adapter is left for a process that has one."""

    def __init__(self, inbox: PaymentsInbox, sources: Mapping[str, PaymentSource]):
        self.inbox = inbox
        self.sources = dict(sources)

    async def judge(self, row: Stored) -> str:
        """The database has the last word: a body paid to another shortcode than the door the row was stored with
        means a leaked secret or a misregistered URL, so `inbox_mark_parsed` keeps it as a mismatch, never credited,
        for the webhook and the sweeper alike."""
        source = self.sources.get(row.source)
        if source is None:
            return UNSUPPORTED
        try:
            if not source.verify_origin(RequestMeta(row.peer or "", headers=row.headers)):
                await self.inbox.mark_mismatch(row.id, "origin_rejected")
                return MISMATCH
            try:
                message = source.parse(decode_json(row.raw))
            except PaymentPermanent as e:
                await self.inbox.mark_unparseable(row.id, e.code)
                return UNPARSEABLE
            return await self.inbox.mark_parsed(row.id, message)
        except Conflict as e:
            if e.code == "inbox_state":
                return ALREADY
            raise


@dataclass(frozen=True, slots=True)
class SweepRun:
    looked: int
    outcomes: dict[str, int] = field(default_factory=dict)
    more: bool = False


class InboxSweeper:
    """Judges inbox rows left in `new` past `payments.inbox_stuck_after()`: the process that stored them died before
    judging them. One failing row is counted and logged, never raised; only a failure to list the rows raises.

    The list's `skip locked` holds only while the list runs, so two sweepers can take the same row; the second mark
    is refused (`inbox_state`) and counted as `already_judged`, so a row still gets one verdict. A row that gets no
    verdict (its judging failed, or no adapter reads its source) goes to the back of the list
    (`payments.inbox_sweep_failed`), so rows that never get one take a slot each per pass over the stuck rows and
    cannot hold newer ones back; it stays `new`, so `inbox_stuck` keeps showing it. A page in which no row got a
    verdict is not `more`, so such rows cannot keep the loop hot; they are logged once per run."""

    def __init__(self, db: Db, intake: PaymentIntake):
        self.db = db
        self.intake = intake

    async def run_once(self, limit: int, stop: asyncio.Event) -> SweepRun:
        rows = from_rows(Stored, await self.db.call("payments.inbox_stuck_list", limit))
        outcomes: Counter[str] = Counter()
        looked = 0
        for row in rows:
            if stop.is_set():
                break
            looked += 1
            try:
                outcome = await self.intake.judge(row)
            except Exception as e:
                outcome = FAILED
                log.warning("payments.sweep_failed", extra={"inbox_id": row.id, "error": error_code(e)})
            if outcome in NO_VERDICT:
                await self._set_aside(row.id)
            outcomes[outcome] += 1
        if outcomes[UNSUPPORTED]:
            log.warning("payments.sweep_unsupported", extra={"rows": outcomes[UNSUPPORTED]})
        judged = sum(outcomes[v] for v in VERDICTS)
        return SweepRun(looked, dict(outcomes), more=len(rows) >= limit and looked == len(rows) and judged > 0)

    async def _set_aside(self, inbox_id: int) -> None:
        try:
            await self.db.call_value("payments.inbox_sweep_failed", inbox_id)
        except Exception as e:
            log.warning("payments.sweep_set_aside_failed", extra={"inbox_id": inbox_id, "error": error_code(e)})
