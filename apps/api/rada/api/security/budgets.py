from datetime import datetime
from typing import Protocol
from uuid import uuid5

from rada.core.errors import RateLimited
from rada.core.opday import operating_day as _operating_day, operating_day_bounds
from rada.core.settings import Settings
from rada.identity.actor import Actor
from rada.identity.ports import Clock
from rada.identity.store import BudgetHit

WARN_FRACTION = 0.8


class BudgetStore(Protocol):
    async def budget_hit(self, principal, day: str, limit: int) -> BudgetHit: ...

    async def security_alert(self, rule: str, severity: str, subject: str, payload: dict) -> int: ...


def operating_day(at: datetime) -> str:
    return _operating_day(at).isoformat()


def next_operating_day_start(at: datetime) -> datetime:
    return operating_day_bounds(_operating_day(at))[1]


class BudgetExhausted(RateLimited):
    code = "budget_exhausted"


POOL_SETTINGS = {"live": "api_daily_budget_live_reads"}
"""Reads a screen repeats on a timer, counted apart from the actor's own allowance so that a map left open can never
use up the calls sign-in and every other screen need. Each pool still has its own daily cap per user."""


def known_pool(name: str) -> str:
    if name not in POOL_SETTINGS:
        raise ValueError(f"unknown budget pool: {name}")
    return name


class Budgets:
    def __init__(self, store: BudgetStore, settings: Settings, clock: Clock):
        self.store = store
        self.clock = clock
        self.limits = {
            "owner_user": settings.api_daily_budget_owner_user,
            "technician": settings.api_daily_budget_technician,
            "staff": settings.api_daily_budget_staff,
            "support_grant": settings.api_daily_budget_support_grant,
            "super_admin": settings.api_daily_budget_staff,
        }
        self.pool_limits = {name: getattr(settings, field) for name, field in POOL_SETTINGS.items()}

    def limit_for(self, actor: Actor, pool: str | None = None) -> int:
        return self.limits[actor.kind] if pool is None else self.pool_limits[pool]

    async def charge(self, actor: Actor, pool: str | None = None) -> BudgetHit:
        now = self.clock.now()
        day = operating_day(now)
        limit = self.limit_for(actor, pool)
        principal = actor.user_id if pool is None else uuid5(actor.user_id, pool)
        hit = await self.store.budget_hit(principal, day, limit)
        if not hit.allowed:
            retry = int((next_operating_day_start(now) - now).total_seconds())
            raise BudgetExhausted("", None, {"retry_after": max(retry, 1)})
        if hit.count == int(limit * WARN_FRACTION):
            await self.store.security_alert(
                "budget_warning",
                "medium",
                str(actor.user_id),
                {
                    "kind": actor.kind,
                    "pool": pool or "actor",
                    "count": hit.count,
                    "limit": limit,
                    "day": day,
                },
            )
        return hit
