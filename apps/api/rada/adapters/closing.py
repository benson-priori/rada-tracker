import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable

log = logging.getLogger("rada.adapters")

CLOSE_SECONDS = 3.0
"""The one bound on closing a process's adapters: they close at once, beside its ops server and pool (4 s), so the
stop's tail after the grace stays inside the unit's TimeoutStopSec."""

Closer = Callable[[], Awaitable[None]]
Drain = Callable[[float], Awaitable[None]]
"""Work a process finishes before its adapters close, given the seconds it may take."""
DRAIN_SLACK = 0.5


async def close_all(closers: Iterable[Closer], process: str, bound: float = CLOSE_SECONDS) -> None:
    """Closes every adapter at once, so the whole close ends within `bound`. One that fails or hangs is logged as
    `<process>.close_failed` with only its error type, and the rest still close."""
    await asyncio.gather(*(_close_within(close, process, bound) for close in closers))


async def drain_all(drains: Iterable[Drain], process: str, within: float) -> None:
    """Gives every drain `within` seconds at once. One that fails or overruns is logged as `<process>.drain_failed`
    with only its error type, and the rest still finish."""
    await asyncio.gather(*(_drain_within(drain, process, within) for drain in drains))


async def _drain_within(drain: Drain, process: str, within: float) -> None:
    try:
        await asyncio.wait_for(drain(within), within + DRAIN_SLACK)
    except Exception as e:
        log.warning("work was not drained", extra={"event": f"{process}.drain_failed", "error": type(e).__name__})


async def _close_within(close: Closer, process: str, bound: float) -> None:
    try:
        await asyncio.wait_for(close(), bound)
    except Exception as e:
        log.warning("an adapter did not close", extra={"event": f"{process}.close_failed", "error": type(e).__name__})
