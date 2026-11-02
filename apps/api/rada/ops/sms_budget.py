"""OTP's share of the day's SMS budget, read as `rada_worker` and reported to healthchecks (DB-15).

The day has two limits, cents and messages, and either can run out first: at the seeded 50000 cents, 500
messages and 80 cents a message, the message cap does. So the check pages when OTP has used half of either.

The ping also names the security reserve, the slice of the notice share that only security texts may use. It never
pages: at a small cap the integer floors can leave the reserve holding no message, and the summary says so.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date

from rada.alerts.models import BudgetStatus
from rada.alerts.store import AlertsStore
from rada.core.db import Db
from rada.core.settings import Settings, settings
from rada.ops import health

SLUG = "sms-budget"
PAGE_AT_PCT = 50

Ping = Callable[..., Awaitable[bool]]


def pct(part: int, whole: int) -> int:
    return 100 * part // whole if whole > 0 else 0


@dataclass(frozen=True)
class SecurityReserve:
    pct: int
    cents: int
    messages: int

    @classmethod
    def of(cls, status: BudgetStatus) -> "SecurityReserve":
        return cls(status.security_reserve_pct, status.security_reserve_cents, status.security_reserve_messages)

    @property
    def holds_none(self) -> bool:
        return self.cents <= 0 or self.messages <= 0

    def summary(self) -> str:
        held = ", which holds no message at today's limits" if self.holds_none else ""
        return f"security texts keep {self.pct} % of the day ({self.cents} cents, {self.messages} messages){held}"


@dataclass(frozen=True)
class OtpShare:
    day: date
    budget_cents: int
    message_cap: int
    otp_cents: int
    otp_messages: int
    reserve: SecurityReserve

    @classmethod
    def of(cls, status: BudgetStatus) -> "OtpShare":
        return cls(
            status.day,
            status.budget_cents,
            status.message_cap,
            status.otp_spent_cents + status.otp_reserved_cents,
            status.otp_messages + status.otp_reserved_count,
            SecurityReserve.of(status),
        )

    @property
    def cents_pct(self) -> int:
        return pct(self.otp_cents, self.budget_cents)

    @property
    def messages_pct(self) -> int:
        return pct(self.otp_messages, self.message_cap)

    @property
    def paging(self) -> bool:
        return max(self.cents_pct, self.messages_pct) >= PAGE_AT_PCT

    def summary(self) -> str:
        verdict = "PAGE" if self.paging else "ok"
        return (
            f"sms budget {verdict}: on {self.day} OTP has used {self.cents_pct} % of {self.budget_cents} cents "
            f"and {self.messages_pct} % of {self.message_cap} messages (page at {PAGE_AT_PCT} %); "
            f"{self.reserve.summary()}"
        )


async def read(db: Db) -> OtpShare:
    status = await AlertsStore(db).sms_budget_status()
    if status is None:
        raise RuntimeError("alerts.sms_budget_status returned no row")
    return OtpShare.of(status)


async def check(s: Settings | None = None, *, db: Db | None = None, ping: Ping = health.aping) -> OtpShare:
    """Read the share and ping `sms-budget`: success below the threshold, fail at it or when it cannot be read."""
    s = s or settings()
    try:
        if db is not None:
            share = await read(db)
        else:
            own = await asyncio.wait_for(
                Db.connect(
                    s.db_worker_dsn, min_size=1, max_size=1, statement_timeout_ms=s.db_worker_statement_timeout_ms
                ),
                10,
            )
            try:
                share = await read(own)
            finally:
                await own.close()
    except Exception as e:
        await ping(SLUG, "fail", s=s, body=f"sms budget unreadable: {health.failure_reason(e)}")
        raise
    await ping(SLUG, "fail" if share.paging else "success", s=s, body=share.summary())
    return share
