import asyncio
import logging
import time

from rada.adapters.closing import close_all


def failures(caplog, process: str) -> list[str]:
    return [r.error for r in caplog.records if getattr(r, "event", None) == f"{process}.close_failed"]


async def test_every_adapter_closes_at_once_so_two_that_hang_cost_one_bound(caplog):
    caplog.set_level(logging.WARNING, logger="rada.adapters")

    async def hang() -> None:
        await asyncio.Event().wait()

    started = time.monotonic()
    await close_all([hang, hang], "api", bound=0.2)
    assert time.monotonic() - started < 0.4
    assert failures(caplog, "api") == ["TimeoutError", "TimeoutError"]


async def test_an_adapter_that_fails_to_close_is_logged_by_type_and_the_rest_still_close(caplog):
    caplog.set_level(logging.WARNING, logger="rada.adapters")
    closed: list[str] = []

    async def fails() -> None:
        raise ConnectionError("the secret host said no")

    async def closes() -> None:
        closed.append("sms")

    await close_all([fails, closes], "api")
    assert closed == ["sms"]
    assert failures(caplog, "api") == ["ConnectionError"]
    assert "secret host" not in caplog.text
