import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

from rada.adapters.clock.port import Clock
from rada.adapters.errors import Temporary

T = TypeVar("T")


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3
    base_delay: float = 0.2
    multiplier: float = 2.0
    max_delay: float = 2.0
    jitter: float = 0.5
    max_retry_after: float = 5.0

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError("attempts must be at least 1")

    def delay(self, attempt: int, rng: random.Random) -> float:
        base = min(self.max_delay, self.base_delay * (self.multiplier ** (attempt - 1)))
        if self.jitter <= 0:
            return base
        return base * (1 - self.jitter + rng.random() * 2 * self.jitter)


NO_RETRY = RetryPolicy(attempts=1)


async def retrying[T](
    fn: Callable[[], Awaitable[T]],
    policy: RetryPolicy,
    clock: Clock,
    *,
    rng: random.Random | None = None,
    on_retry: Callable[[int, Temporary, float], None] | None = None,
) -> T:
    rng = rng or random.Random()
    for attempt in range(1, policy.attempts + 1):
        try:
            return await fn()
        except Temporary as e:
            if attempt == policy.attempts:
                raise
            if e.retry_after is not None:
                if e.retry_after > policy.max_retry_after:
                    raise
                delay = e.retry_after
            else:
                delay = policy.delay(attempt, rng)
            if on_retry is not None:
                on_retry(attempt, e, delay)
            await clock.sleep(delay)
    raise AssertionError("unreachable")
