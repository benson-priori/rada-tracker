import asyncio
from collections.abc import Iterable
from typing import Protocol

from rada.adapters.errors import HealthResult, Permanent


class Checkable(Protocol):
    async def healthcheck(self) -> HealthResult: ...


class AdapterUnhealthy(Permanent):
    code = "adapter_unhealthy"


def adapter_name(adapter: object) -> str:
    return str(getattr(adapter, "name", type(adapter).__name__))


async def check_one(adapter: Checkable, timeout: float = 5.0) -> HealthResult:
    try:
        return await asyncio.wait_for(adapter.healthcheck(), timeout)
    except TimeoutError:
        return HealthResult(False, adapter_name(adapter), f"healthcheck exceeded {timeout:g}s")
    except Exception as e:
        return HealthResult(False, adapter_name(adapter), f"{type(e).__name__}: {e}")


async def check_all(adapters: Iterable[Checkable], timeout: float = 5.0) -> list[HealthResult]:
    return list(await asyncio.gather(*(check_one(a, timeout) for a in adapters)))


async def require_healthy(adapters: Iterable[Checkable], timeout: float = 5.0) -> list[HealthResult]:
    results = await check_all(adapters, timeout)
    failed = [r for r in results if not r.ok]
    if failed:
        summary = "; ".join(f"{r.adapter}: {r.detail or 'unhealthy'}" for r in failed)
        raise AdapterUnhealthy(
            message=f"refusing to start, unhealthy adapters: {summary}", detail={"failed": [r.adapter for r in failed]}
        )
    return results
