import re

import asyncpg

from rada.core.errors import DbUnavailable, error_from_pg

ACQUIRE_TIMEOUT_S = 5.0
# A connection opened to satisfy an acquire has only until the acquire's own deadline, so a connect bound beyond it
# can never be reached: the acquire gives up first and the half-opened connection is thrown away, which production
# logged as a run of "connection to client lost" while the pool tried to grow under load.
CONNECT_TIMEOUT_S = 4.0
COMMAND_MARGIN_S = 1.0
ROLE_LIMIT_COMMAND_TIMEOUT_S = 65.0


def command_timeout_s(statement_timeout_ms: int | None) -> float:
    """How long a call may take before the client gives up on it. A silent network never fires `statement_timeout`,
    because the server is running nothing, so the client needs its own bound: a second past the statement limit,
    or past the largest role limit (the worker's 60 s) when the role's own limit applies."""
    if statement_timeout_ms is None:
        return ROLE_LIMIT_COMMAND_TIMEOUT_S
    return statement_timeout_ms / 1000 + COMMAND_MARGIN_S


def _unavailable(e: BaseException, stage: str) -> DbUnavailable:
    """Which half of a call failed, so a log can tell a pool with no free connection (`acquire`) from a statement or
    a network that went quiet mid-call (`query`): both surface as the same `TimeoutError` a few seconds in. The
    stage is a fixed word and the cause is its type name, so the error still carries nothing from the failure."""
    return DbUnavailable(type(e).__name__, detail={"stage": stage})


class Db:
    def __init__(self, pool: asyncpg.Pool, acquire_timeout_s: float = ACQUIRE_TIMEOUT_S):
        self.pool = pool
        self.acquire_timeout_s = acquire_timeout_s

    @classmethod
    async def connect(
        cls,
        dsn: str,
        min_size: int = 1,
        max_size: int = 5,
        statement_timeout_ms: int | None = None,
        acquire_timeout_s: float = ACQUIRE_TIMEOUT_S,
        connect_timeout_s: float = CONNECT_TIMEOUT_S,
        read_only: bool = False,
    ):
        """`read_only` starts every transaction of the pool read only, security definer procs included, so a caller
        that must change nothing cannot, whatever a proc it calls comes to do."""
        server_settings = {}
        if statement_timeout_ms is not None:
            server_settings["statement_timeout"] = str(statement_timeout_ms)
        if read_only:
            server_settings["default_transaction_read_only"] = "on"
        pool = await asyncpg.create_pool(
            dsn,
            min_size=min_size,
            max_size=max_size,
            server_settings=server_settings,
            timeout=connect_timeout_s,
            command_timeout=command_timeout_s(statement_timeout_ms),
        )
        return cls(pool, acquire_timeout_s)

    async def close(self):
        await self.pool.close()

    async def call(self, fn: str, *args):
        return await self._run("fetch", fn, args)

    async def call_one(self, fn: str, *args):
        return await self._run("fetchrow", fn, args)

    async def call_value(self, fn: str, *args):
        value = await self._run("fetchval", fn, args)
        if isinstance(value, asyncpg.Record):
            raise TypeError(f"{fn} returns a composite; use call_one")
        return value

    async def _run(self, how: str, fn: str, args):
        if not fn_name_ok(fn):
            raise ValueError(f"not a schema.function identifier: {fn!r}")
        placeholders = ", ".join(f"${i + 1}" for i in range(len(args)))
        sql = f"select * from {fn}({placeholders})" if how != "fetchval" else f"select {fn}({placeholders})"  # noqa: S608
        try:
            con = await self.pool.acquire(timeout=self.acquire_timeout_s)
        except asyncpg.PostgresError as e:
            raise error_from_pg(e) from e
        except (asyncpg.InterfaceError, OSError, TimeoutError) as e:
            raise _unavailable(e, "acquire") from e
        try:
            return await getattr(con, how)(sql, *args)
        except asyncpg.PostgresError as e:
            raise error_from_pg(e) from e
        except (asyncpg.InterfaceError, OSError, TimeoutError) as e:
            con.terminate()
            raise _unavailable(e, "query") from e
        finally:
            await self.pool.release(con)


FN_NAME = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$")


def fn_name_ok(fn: str) -> bool:
    return FN_NAME.fullmatch(fn) is not None
