import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock
from rada.adapters.errors import HealthResult
from rada.adapters.sms.meter import BudgetExceeded, MeterUnavailable, Outcome, Purpose, check_reserve, check_settle
from rada.adapters.sms.port import SmsPermanent
from rada.core.db import Db
from rada.core.errors import Invalid, RadaError


class PgCostMeter:
    """The production meter: the database is the arbiter, one conditional update per call.

    The budget and the message cap live in the database, set by staff, so the API and the worker
    always agree on them and a restart cannot reset the day's spend. A notice reserves through
    `alerts.sms_budget_reserve_notice` and a security text through `alerts.sms_budget_reserve_security`,
    whose classes are fixed, so the worker's role needs no grant that could spend OTP's reserve, and the
    API's role holds no grant that could reserve as `security`.
    """

    FIXED_CLASS = {"notice": "alerts.sms_budget_reserve_notice", "security": "alerts.sms_budget_reserve_security"}

    name = "pg_meter"

    def __init__(self, db: Db, clock: Clock | None = None, unavailable_retry_after: float = 30.0, timeout: float = 3.0):
        self.db = db
        self.clock = clock or SystemClock()
        self.unavailable_retry_after = unavailable_retry_after
        self.timeout = timeout

    async def reserve(self, key: str, estimated_cents: int, purpose: Purpose) -> None:
        check_reserve(key, estimated_cents, purpose)
        if purpose in self.FIXED_CLASS:
            row = await self._call(self.db.call_one, self.FIXED_CLASS[purpose], key, estimated_cents)
        else:
            row = await self._call(self.db.call_one, "alerts.sms_budget_reserve", key, estimated_cents, purpose)
        if row is None:
            raise MeterUnavailable(
                "sms_budget_unavailable", "reserve returned no row", retry_after=self.unavailable_retry_after
            )
        if not row["allowed"]:
            raise BudgetExceeded(
                message="SMS budget for the operating day is exhausted",
                retry_after=row["retry_after"] or 1,
                detail={"spent_cents": row["spent_cents"], "messages": row["messages"], "refusal": row["refusal"]},
            )

    async def settle(self, key: str, actual_cents: int | None, outcome: Outcome) -> None:
        check_settle(key, actual_cents, outcome)
        await self._call(self.db.call_value, "alerts.sms_budget_settle", key, actual_cents, outcome)

    async def healthcheck(self) -> HealthResult:
        started = self.clock.monotonic()
        try:
            async with asyncio.timeout(self.timeout):
                row = await self.db.call_one("alerts.sms_budget_status")
        except RadaError as e:
            return HealthResult(False, self.name, e.code, self._ms(started))
        except TimeoutError:
            return HealthResult(False, self.name, "timeout", self._ms(started))
        if row is None:
            return HealthResult(False, self.name, "no_budget_row", self._ms(started))
        detail = (
            f"spent {row['spent_cents']} of {row['budget_cents']} cents (OTP {row['otp_spent_cents']}), "
            f"{row['messages']} of {row['message_cap']} messages (OTP {row['otp_messages']}), "
            f"{row['refused']} refused, notices up to {row['notice_share_pct']}%, OTP up to {row['otp_share_pct']}%, "
            f"security reserve {row['security_reserve_pct']}% ({row['security_reserve_messages']} messages)"
        )
        return HealthResult(True, self.name, detail, self._ms(started))

    async def _call(self, call: Callable[..., Awaitable[Any]], fn: str, *args: Any) -> Any:
        try:
            async with asyncio.timeout(self.timeout):
                return await call(fn, *args)
        except RadaError as e:
            raise self._translate(e) from e
        except TimeoutError as e:
            raise MeterUnavailable(
                "sms_budget_unavailable",
                "the SMS budget did not answer in time",
                retry_after=self.unavailable_retry_after,
                detail={"code": "timeout"},
            ) from e
        except Exception as e:
            raise MeterUnavailable(
                "sms_budget_unavailable",
                "the SMS budget failed unexpectedly",
                retry_after=self.unavailable_retry_after,
                detail={"code": type(e).__name__},
            ) from e

    def _translate(self, e: RadaError) -> Exception:
        if isinstance(e, Invalid):
            return SmsPermanent(
                "sms_budget_rejected", "the budget procedure rejected the input", detail={"code": e.code}
            )
        return MeterUnavailable(
            "sms_budget_unavailable",
            "the SMS budget could not be reached",
            retry_after=self.unavailable_retry_after,
            detail={"code": e.code},
        )

    def _ms(self, started: float) -> int:
        return int((self.clock.monotonic() - started) * 1000)
