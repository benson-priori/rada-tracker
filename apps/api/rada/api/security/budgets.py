from datetime import datetime
from typing import Protocol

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

    def limit_for(self, actor: Actor) -> int:
        return self.limits[actor.kind]

    async def charge(self, actor: Actor) -> BudgetHit:
        now = self.clock.now()
        day = operating_day(now)
        limit = self.limit_for(actor)
        hit = await self.store.budget_hit(actor.user_id, day, limit)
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
                    "count": hit.count,
                    "limit": limit,
                    "day": day,
                },
            )
        return hit
