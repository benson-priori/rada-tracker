from collections import OrderedDict
from collections.abc import Hashable
from typing import Any

from rada.adapters.clock.port import Clock


class MemoryCacheStore:
    """Bounded in-process cache with a time to live, oldest entry evicted first."""

    def __init__(self, clock: Clock, max_entries: int = 10_000):
        self.clock = clock
        self.max_entries = max_entries
        self._items: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()
        self.hits = 0
        self.misses = 0

    async def get(self, key: Hashable) -> Any | None:
        item = self._items.get(key)
        if item is None:
            self.misses += 1
            return None
        expires_at, value = item
        if expires_at <= self.clock.monotonic():
            del self._items[key]
            self.misses += 1
            return None
        self.hits += 1
        return value

    async def set(self, key: Hashable, value: Any, ttl_seconds: float) -> None:
        if ttl_seconds <= 0:
            return
        self._items.pop(key, None)
        self._items[key] = (self.clock.monotonic() + ttl_seconds, value)
        while len(self._items) > self.max_entries:
            self._items.popitem(last=False)

    def __len__(self) -> int:
        return len(self._items)
