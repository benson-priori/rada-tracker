import asyncio
from typing import Any


class StubDb:
    """Stands in for `rada.core.db.Db`: canned rows per procedure, or the error the core wrapper raises."""

    def __init__(self, rows: dict[str, Any] | None = None, error: Exception | None = None, delay: float = 0.0):
        self.rows = rows or {}
        self.error = error
        self.delay = delay
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.closed = False

    async def close(self) -> None:
        self.closed = True

    async def call_one(self, fn: str, *args: Any) -> Any:
        await asyncio.sleep(self.delay)
        return self._answer(fn, args)

    async def call_value(self, fn: str, *args: Any) -> Any:
        await asyncio.sleep(self.delay)
        return self._answer(fn, args)

    def _answer(self, fn: str, args: tuple[Any, ...]) -> Any:
        self.calls.append((fn, args))
        if self.error is not None:
            raise self.error
        return self.rows.get(fn)
