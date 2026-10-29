import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal

from rada.core.db import Db
from rada.core.errors import BUSY_SQLSTATES, error_code
from rada.core.event_types import EVENT_TYPES
from rada.core.records import from_rows

Start = Literal["head", "tail"]
HANDLER_TIMEOUT_S = 30.0
PARK_ATTEMPTS_MAX = 1000
"""The most failures `core.events_park` records."""
SUSPECT_SQLSTATES = BUSY_SQLSTATES | {"57014"}
"""The database answered about the statement itself: a deadlock, a serialization failure, a lock or statement
timeout. Unlike a lost connection, the event can be the cause."""


@dataclass(frozen=True, slots=True)
class Event:
    id: int
    aggregate: str
    type: str
    payload: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Backlog:
    consumer: str
    last_id: int
    backlog: int
    oldest_pending: datetime | None
    parked: int


@dataclass(frozen=True, slots=True)
class Parked:
    consumer: str
    event_id: int
    aggregate: str
    type: str
    attempts: int
    error: str
    state: str
    parked_at: datetime
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Drained:
    claimed: int
    handled: int
    skipped: int
    acked_to: int | None
    failed: Event | None = None
    error: BaseException | None = None
    attempts: int = 0
    poisoned: bool = False
    transient: bool = False
    suspect: int = 0


@dataclass(frozen=True, slots=True)
class Retried:
    claimed: int
    done: int
    parked_again: int
    kept: int = 0


Handler = Callable[[Event], Awaitable[None]]
Transient = Callable[[BaseException], bool]


def retryable(exc: BaseException) -> bool:
    return getattr(exc, "retryable", False) is True


def suspect(exc: BaseException) -> bool:
    detail = getattr(exc, "detail", None)
    return isinstance(detail, Mapping) and detail.get("sqlstate") in SUSPECT_SQLSTATES


@dataclass(frozen=True, slots=True)
class _Failing:
    event_id: int
    attempts: int = 0
    suspect: int = 0

    def failed(self, *, suspect: bool) -> "_Failing":
        if suspect:
            return replace(self, suspect=self.suspect + 1)
        return replace(self, attempts=self.attempts + 1)


async def backlog(db: Db) -> list[Backlog]:
    """Every consumer's row of `core.events_backlog`."""
    return from_rows(Backlog, await db.call("core.events_backlog"))


class Outbox:
    """One consumer's view of `core.events`: at-least-once, the cursor moving only on ack or park. Order is exact
    within a transaction; across transactions it is the order they began writing (ADR-0032), so a handler acts on one
    event or reads current state and never infers state from the order of events of different transactions. A parked
    event comes back through the retry channel, out of stream order, under the same rule.

    One claimer per consumer: a claim while another transaction holds the cursor returns no rows at once."""

    def __init__(
        self,
        db: Db,
        consumer: str,
        handlers: Mapping[str, Handler] | None = None,
        max_attempts: int = 5,
        handler_timeout_s: float = HANDLER_TIMEOUT_S,
        transient: Transient = retryable,
        max_suspect: int = 50,
    ):
        if handlers is not None:
            if not handlers:
                raise ValueError("no_handlers")
            if unknown := sorted(set(handlers) - EVENT_TYPES):
                raise ValueError(f"unknown_event_type: {', '.join(unknown)}")
        if not 1 <= max_attempts <= PARK_ATTEMPTS_MAX:
            raise ValueError("max_attempts_invalid")
        if not 1 <= max_suspect <= PARK_ATTEMPTS_MAX:
            raise ValueError("max_suspect_invalid")
        self.db = db
        self.consumer = consumer
        self.handlers = handlers
        self.max_attempts = max_attempts
        self.handler_timeout_s = handler_timeout_s
        self.transient = transient
        self.max_suspect = max_suspect
        self._failing: _Failing | None = None

    async def register(self, start: Start) -> None:
        """Before the first claim. `head` for every business consumer: its handlers are idempotent, and `tail` would
        skip whatever was appended before it first started. A repeat is a no-op and never moves the cursor."""
        await self.db.call_value("core.events_register", self.consumer, start)

    async def claim(self, limit: int = 100) -> list[Event]:
        return from_rows(Event, await self.db.call("core.events_claim", self.consumer, limit))

    async def ack(self, last_id: int) -> None:
        await self.db.call_value("core.events_ack", self.consumer, last_id)

    async def backlog(self) -> list[Backlog]:
        return [b for b in await backlog(self.db) if b.consumer == self.consumer]

    async def park(self, event_id: int, attempts: int, error: str) -> None:
        await self.db.call_value("core.events_park", self.consumer, event_id, attempts, error)

    async def parked(self, limit: int = 100) -> list[Parked]:
        return from_rows(Parked, await self.db.call("core.events_parked_list", self.consumer, limit))

    async def unpark(self, event_id: int) -> None:
        await self.db.call_value("core.events_unpark", self.consumer, event_id)

    async def claim_unparked(self, limit: int = 100) -> list[Event]:
        return from_rows(Event, await self.db.call("core.events_claim_unparked", self.consumer, limit))

    async def parked_done(self, event_id: int) -> None:
        await self.db.call_value("core.events_parked_done", self.consumer, event_id)

    async def drain_once(self, limit: int = 100, stop: asyncio.Event | None = None) -> Drained:
        """Hand each claimed event to the handler for its type, in order; types with no handler are passed over.
        A failing handler (or one past `handler_timeout_s`) stops the batch and the cursor stays before that event,
        so it is retried next time and nothing after it runs first. The same event failing `max_attempts` times in a
        row is parked, which moves the cursor past it, and reported `poisoned` for the caller to alert on. A parked
        event is kept, never lost, until an operator releases it to the retry channel.

        A `transient` failure (a dependency down or busy, not the event at fault) counts no attempt and is reported
        `transient`, so an outage holds the stream until it ends instead of parking every event it touches. Only the
        head event is ever tried, so a bound on every transient failure would park one event per bound for as long as
        an outage lasts. A `suspect` one, where the database answered about the statement (a statement or lock
        timeout, a deadlock), can come from the event itself: `max_suspect` of them in a row park it, so a slow event
        cannot hold the stream for ever.

        A set `stop` ends the batch before the next event, and what was handled is acked, so a graceful stop delivers
        nothing twice."""
        handlers = self._handlers()
        events = await self.claim(limit)
        handled = skipped = 0
        done: int | None = None
        failed: Event | None = None
        error: BaseException | None = None
        for e in events:
            if stop is not None and stop.is_set():
                break
            handler = handlers.get(e.type)
            if handler is None:
                skipped += 1
                done = e.id
                continue
            try:
                await self._handle(handler, e)
            except Exception as exc:
                failed, error = e, exc
                break
            handled += 1
            done = e.id
        if done is not None:
            await self.ack(done)
        if failed is None or error is None:
            self._failing = None
            return Drained(len(events), handled, skipped, done)
        failing, poisoned = await self._count(failed, error)
        return Drained(
            len(events),
            handled,
            skipped,
            done,
            failed,
            error,
            failing.attempts,
            poisoned,
            transient=self.transient(error) and not poisoned,
            suspect=failing.suspect,
        )

    async def _count(self, e: Event, error: BaseException) -> tuple["_Failing", bool]:
        """The head event's failures in a row after this one, and whether this one parked it."""
        prior = self._failing if self._failing and self._failing.event_id == e.id else _Failing(e.id)
        transient = self.transient(error)
        if transient and not suspect(error):
            self._failing = prior
            return prior, False
        now = prior.failed(suspect=transient)
        if now.attempts < self.max_attempts and now.suspect < self.max_suspect:
            self._failing = now
            return now, False
        await self.park(e.id, min(now.attempts + now.suspect, PARK_ATTEMPTS_MAX), error_code(error))
        self._failing = None
        return now, True

    async def retry_parked(self, limit: int = 100) -> Retried:
        """One pass over the events an operator released: each handled one ends its park, each failing one is parked
        again with its error. A type with no handler any more has nothing left to do, so its park ends. A transient
        failure ends the pass and leaves that event and the rest in the retry channel for the next one, unless it is
        `suspect`: then the event is the likely cause, and it is parked again rather than block the channel."""
        handlers = self._handlers()
        events = await self.claim_unparked(limit)
        done = again = 0
        for i, e in enumerate(events):
            handler = handlers.get(e.type)
            try:
                if handler is not None:
                    await self._handle(handler, e)
            except Exception as exc:
                if self.transient(exc) and not suspect(exc):
                    return Retried(len(events), done, again, kept=len(events) - i)
                await self.park(e.id, self.max_attempts, error_code(exc))
                again += 1
                continue
            await self.parked_done(e.id)
            done += 1
        return Retried(len(events), done, again)

    def _handlers(self) -> Mapping[str, Handler]:
        if self.handlers is None:
            raise ValueError("no_handlers")
        return self.handlers

    async def _handle(self, handler: Handler, e: Event) -> None:
        async with asyncio.timeout(self.handler_timeout_s):
            await handler(e)
