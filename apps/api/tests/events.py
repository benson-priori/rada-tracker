"""A claim on the real outbox sees an event only once every older writer on the cluster has finished (ADR-0032), and
the test server is shared, so another session's open transaction can hold delivery for a moment. A test that
appends and then claims polls until the events it wants arrive, with a deadline, instead of claiming once. Every helper
registers its consumer at the head first (ADR-0032 third amendment), so it sees every event still kept."""

import asyncio
import time
from collections.abc import Callable

from rada.core.db import Db
from rada.core.outbox import Event, Outbox

DEADLINE_S = 10.0
PAUSE_S = 0.05


async def claim_until(db: Db, consumer: str, want: set[int], limit: int = 1000) -> list:
    await db.call_value("core.events_register", consumer, "head")
    deadline = time.monotonic() + DEADLINE_S
    while True:
        rows = await db.call("core.events_claim", consumer, limit)
        if want <= {r["id"] for r in rows} or time.monotonic() > deadline:
            return rows
        await asyncio.sleep(PAUSE_S)


async def drain(box: Outbox) -> list[int]:
    await box.register("head")
    ids: list[int] = []
    while batch := await box.claim(1000):
        ids += [e.id for e in batch]
        await box.ack(batch[-1].id)
    return ids


async def collect_until(box: Outbox, keep: Callable[[Event], bool], n: int) -> list[Event]:
    await box.register("head")
    deadline = time.monotonic() + DEADLINE_S
    kept: list[Event] = []
    while True:
        while batch := await box.claim(1000):
            kept += [e for e in batch if keep(e)]
            await box.ack(batch[-1].id)
        if len(kept) >= n or time.monotonic() > deadline:
            return kept
        await asyncio.sleep(PAUSE_S)


async def drain_until(box: Outbox, want: set[int]) -> list[int]:
    deadline = time.monotonic() + DEADLINE_S
    ids: list[int] = []
    while True:
        ids += await drain(box)
        if want <= set(ids) or time.monotonic() > deadline:
            return ids
        await asyncio.sleep(PAUSE_S)
