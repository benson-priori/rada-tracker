"""How a route that commits and then sends an SMS says, in its answer, how that SMS went. The route waits on the send
up to `SMS_WAIT_S`, inside Caddy's 10 s read timeout, and then answers `pending`; the send goes on. A send that raises
is answered `failed` rather than failing a request whose change has already committed, and one that raises after the
answer is logged here, since no request is left to fail. When the API stops, `drain` lets the sends still on their
way finish before the gateways close, so a text staff were told is coming is not cut short."""

import asyncio
import logging
import weakref
from collections.abc import Awaitable
from typing import Literal

from rada.identity.delivery import Outcome

SMS_WAIT_S = 8.0

SmsStatus = Outcome | Literal["pending"]

_WAITS: "weakref.WeakSet[SmsWait]" = weakref.WeakSet()


class SmsWait:
    """One per route. `event` names the failure in the log, with the subject's ids after it; `sending` holds the
    sends still running after their answer, each with its subject, so a test or the stop can wait for them."""

    def __init__(self, log: logging.Logger, event: str, wait_s: float = SMS_WAIT_S):
        self.log = log
        self.event = event
        self.wait_s = wait_s
        self.sending: dict[asyncio.Task, dict[str, object]] = {}
        _WAITS.add(self)

    async def status(self, send: Awaitable[Outcome], **subject: object) -> SmsStatus:
        task = asyncio.ensure_future(send)
        self.sending[task] = subject
        task.add_done_callback(lambda done: self.sending.pop(done, None))
        try:
            return await asyncio.wait_for(asyncio.shield(task), self.wait_s)
        except TimeoutError:
            task.add_done_callback(lambda done: self._late(done, subject))
            return "pending"
        except Exception as e:
            self._failed(subject, e)
            return "failed"

    def _late(self, task: asyncio.Task, subject: dict[str, object]) -> None:
        if not task.cancelled() and task.exception() is not None:
            self._failed(subject, task.exception())

    def _failed(self, subject: dict[str, object], error: BaseException | None) -> None:
        self.log.error("%s %s", self.event, _ids(subject), exc_info=error)

    def _abandon(self) -> None:
        for task, subject in list(self.sending.items()):
            self.log.error("%s %s reason=stopped", self.event, _ids(subject))
            task.cancel()


async def drain(within: float) -> None:
    """Waits up to `within` seconds for every send still on its way once the API has stopped serving. Each one left
    after that is logged as its route's failure with `reason=stopped`, so the office can be told which text did not
    go, and is cancelled, so it cannot fail again on a closed gateway."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + within
    while (running := [t for w in list(_WAITS) for t in w.sending]) and (left := deadline - loop.time()) > 0:
        await asyncio.wait(running, timeout=left)
    for w in list(_WAITS):
        w._abandon()


def _ids(subject: dict[str, object]) -> str:
    return " ".join(f"{k}={v}" for k, v in subject.items())
