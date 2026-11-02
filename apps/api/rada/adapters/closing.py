import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable

log = logging.getLogger("rada.adapters")

CLOSE_SECONDS = 3.0
"""The one bound on closing a process's adapters: they close at once, beside its ops server and pool (4 s), so the
stop's tail after the grace stays inside the unit's TimeoutStopSec."""

Closer = Callable[[], Awaitable[None]]


async def close_all(closers: Iterable[Closer], process: str, bound: float = CLOSE_SECONDS) -> None:
    """Closes every adapter at once, so the whole close ends within `bound`. One that fails or hangs is logged as
    `<process>.close_failed` with only its error type, and the rest still close."""
    await asyncio.gather(*(_close_within(close, process, bound) for close in closers))


async def _close_within(close: Closer, process: str, bound: float) -> None:
    try:
        await asyncio.wait_for(close(), bound)
    except Exception as e:
        log.warning("an adapter did not close", extra={"event": f"{process}.close_failed", "error": type(e).__name__})
