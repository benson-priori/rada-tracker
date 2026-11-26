"""Asks the push gateway for the receipts of tickets sent a while ago and keeps each one.

A ticket only says the gateway took the message; the receipt says whether it reached the phone service. A
`device_not_registered` receipt disables the token in the same call that keeps it.
"""

import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

from rada.adapters.push.port import MAX_RECEIPTS, PushGateway, PushReceipt
from rada.alerts.jobs import AlertsJobs
from rada.core.errors import error_code

log = logging.getLogger(__name__)

AskReceipts = Callable[[Sequence[str]], Awaitable[list[PushReceipt]]]


@dataclass(frozen=True, slots=True)
class PushReceiptsRun:
    skipped: bool
    due: int = 0
    answered: int = 0
    results: dict[str, int] = field(default_factory=dict)
    tokens_disabled: int = 0
    faults: dict[str, int] = field(default_factory=dict)
    more: bool = False


class PushReceiptsJob:
    def __init__(self, store: AlertsJobs, gateway: PushGateway | None, *, limit: int, chunk: int = MAX_RECEIPTS):
        for name, value in (("limit", limit), ("chunk", chunk)):
            if not 1 <= value <= MAX_RECEIPTS:
                raise ValueError(f"{name} must be 1 to {MAX_RECEIPTS}")
        self.store = store
        self.limit = limit
        self.chunk = chunk
        ask = getattr(gateway, "receipts", None)
        self._ask: AskReceipts | None = ask if callable(ask) else None

    async def run_once(self, stop: asyncio.Event) -> PushReceiptsRun:
        """Gateway errors propagate so the job runner retries a passing one early; a receipt the store refuses is
        counted in `faults` and the run goes on. No ticket or token is logged."""
        if self._ask is None:
            return PushReceiptsRun(skipped=True)
        due = await self.store.push_receipts_due(limit=self.limit)
        tickets = [d.ticket for d in due]
        answered = disabled = 0
        results: Counter[str] = Counter()
        faults: Counter[str] = Counter()
        for start in range(0, len(tickets), self.chunk):
            if stop.is_set():
                break
            receipts = await self._ask(tickets[start : start + self.chunk])
            answered += len(receipts)
            for receipt in receipts:
                reason = receipt.failure_reason if receipt.state == "failed" else None
                try:
                    kept = await self.store.push_receipt_record(receipt.ticket, receipt.state, reason)
                except Exception as e:
                    faults[error_code(e)] += 1
                    log.warning("alerts.push_receipt_record_failed", extra={"code": error_code(e)})
                    continue
                results[kept.result] += 1
                disabled += kept.token_disabled
        return PushReceiptsRun(
            skipped=False,
            due=len(due),
            answered=answered,
            results=dict(results),
            tokens_disabled=disabled,
            faults=dict(faults),
            more=len(due) == self.limit and sum(results.values()) > 0,
        )
