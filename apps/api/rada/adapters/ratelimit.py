from rada.adapters.clock.port import Clock
from rada.adapters.errors import Temporary


class RateLimited(Temporary):
    code = "rate_limited"


class TokenBucket:
    def __init__(self, rate_per_second: float, burst: int, clock: Clock, max_wait: float = 5.0):
        if rate_per_second <= 0 or burst < 1:
            raise ValueError("rate must be positive and burst at least 1")
        self.rate = rate_per_second
        self.burst = burst
        self.clock = clock
        self.max_wait = max_wait
        self._tokens = float(burst)
        self._last = clock.monotonic()

    def _refill(self) -> None:
        now = self.clock.monotonic()
        self._tokens = min(float(self.burst), self._tokens + (now - self._last) * self.rate)
        self._last = now

    def try_acquire(self) -> bool:
        self._refill()
        if self._tokens >= 1:
            self._tokens -= 1
            return True
        return False

    def reserve(self) -> float:
        self._refill()
        wait = max(0.0, (1 - self._tokens) / self.rate)
        if wait > self.max_wait:
            raise RateLimited(message=f"rate limit would wait {wait:.2f}s", retry_after=wait)
        self._tokens -= 1
        return wait

    async def acquire(self) -> None:
        wait = self.reserve()
        if wait > 0:
            await self.clock.sleep(wait)
