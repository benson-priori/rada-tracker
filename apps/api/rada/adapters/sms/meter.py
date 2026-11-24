from typing import Literal, Protocol

from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock
from rada.adapters.errors import AdapterConfigError, HealthResult
from rada.adapters.sms.port import SmsPermanent, SmsTemporary
from rada.adapters.validation import IDEMPOTENCY_KEY_RULE, idempotency_key_ok
from rada.core.opday import operating_day, operating_day_bounds

Outcome = Literal["accepted", "rejected", "temporary", "permanent", "indeterminate"]
Purpose = Literal["otp", "notice", "security"]
PURPOSES: frozenset[str] = frozenset({"otp", "notice", "security"})
OUTCOMES: frozenset[str] = frozenset({"accepted", "rejected", "temporary", "permanent", "indeterminate"})
SPENT_OUTCOMES: frozenset[str] = frozenset({"accepted", "indeterminate"})
MAX_CENTS_PER_MESSAGE = 100_000
NOTICE_SHARE_PCT = range(10, 91)
OTP_SHARE_PCT = range(50, 91)
SECURITY_RESERVE_PCT = range(1, 21)


class BudgetExceeded(SmsTemporary):
    code = "sms_budget_exceeded"


class MeterUnavailable(SmsTemporary):
    code = "sms_budget_unavailable"


class CostMeter(Protocol):
    """The global SMS budget for one operating day, shared by every process that sends.

    One key is one logical message. `reserve` before the attempt and `settle` after it, once each:
    a repeated reserve of an open key is a no-op, a repeated settle of a settled key is a no-op,
    a key settled and then reserved again is a new attempt, and a settle with no reservation still
    counts spend, because over-counting only parks messages early while under-counting would let
    the budget never trip. `reserve` fails closed: it raises rather than allow a send it cannot count.

    `purpose` keeps each class from starving the other. A `notice` may use only its share of the
    budget and of the message cap, so an alert storm cannot lock anyone out of login; the share is
    measured on notices' own use, the day's total less OTP, so spend that arrived with no reservation
    counts as notices and never eats the OTP reserve. An `otp` may use only its own share, so a login
    flood cannot silence every notice for the day. Both are checked after the budget and the cap.

    A `security` text (the warning to an old number, a security alert) may use the whole notice share, while a
    `notice` stops at the share less the security reserve, both measured on the same non-OTP use, so an owner-alert
    storm always leaves room for a warning and a warning never eats OTP's reserve. Only the worker's composition
    sends as `security`; the purpose is never read from a payload, a request or a setting.
    """

    async def reserve(self, key: str, estimated_cents: int, purpose: Purpose) -> None: ...

    async def settle(self, key: str, actual_cents: int | None, outcome: Outcome) -> None: ...

    async def healthcheck(self) -> HealthResult: ...


def check_reserve(key: object, estimated_cents: object, purpose: object) -> None:
    if not idempotency_key_ok(key):
        raise SmsPermanent("invalid_idempotency_key", IDEMPOTENCY_KEY_RULE)
    if not _cents_ok(estimated_cents):
        raise SmsPermanent("invalid_estimate", f"estimate must be an integer in 0..{MAX_CENTS_PER_MESSAGE}")
    if purpose not in PURPOSES:
        raise SmsPermanent("invalid_purpose", f"purpose must be one of {', '.join(sorted(PURPOSES))}")


def check_settle(key: object, actual_cents: object, outcome: object) -> None:
    if not idempotency_key_ok(key):
        raise SmsPermanent("invalid_idempotency_key", IDEMPOTENCY_KEY_RULE)
    if actual_cents is not None and not _cents_ok(actual_cents):
        raise SmsPermanent(
            "invalid_actual_cost", f"actual cost must be null or an integer in 0..{MAX_CENTS_PER_MESSAGE}"
        )
    if outcome not in OUTCOMES:
        raise SmsPermanent("invalid_outcome", f"outcome must be one of {', '.join(sorted(OUTCOMES))}")


def _cents_ok(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_CENTS_PER_MESSAGE


class MemoryCostMeter:
    """In-process meter for development and tests; `sms.select` refuses it in production."""

    name = "memory_meter"

    def __init__(
        self,
        daily_budget_cents: int | None = None,
        daily_message_cap: int | None = None,
        clock: Clock | None = None,
        notice_share_pct: int = 70,
        otp_share_pct: int = 80,
        security_reserve_pct: int = 5,
    ):
        if type(notice_share_pct) is not int or notice_share_pct not in NOTICE_SHARE_PCT:
            raise AdapterConfigError(
                "invalid_notice_share",
                "the notice share must be a whole percent from 10 to 90, so OTP always keeps a reserve",
                detail={"notice_share_pct": notice_share_pct},
            )
        if type(otp_share_pct) is not int or otp_share_pct not in OTP_SHARE_PCT:
            raise AdapterConfigError(
                "invalid_otp_share",
                "the OTP share must be a whole percent from 50 to 90, so notices always keep a reserve",
                detail={"otp_share_pct": otp_share_pct},
            )
        if (
            type(security_reserve_pct) is not int
            or security_reserve_pct not in SECURITY_RESERVE_PCT
            or security_reserve_pct >= notice_share_pct
        ):
            raise AdapterConfigError(
                "invalid_security_reserve",
                "the security reserve must be a whole percent from 1 to 20 and below the notice share, so notices "
                "keep a share of their own",
                detail={"security_reserve_pct": security_reserve_pct, "notice_share_pct": notice_share_pct},
            )
        self.security_reserve_pct = security_reserve_pct
        self.daily_budget_cents = daily_budget_cents
        self.daily_message_cap = daily_message_cap
        self.notice_share_pct = notice_share_pct
        self.otp_share_pct = otp_share_pct
        self.clock = clock or SystemClock()
        self.day = operating_day(self.clock.now())
        self.spent_cents = 0
        self.messages = 0
        self.otp_spent_cents = 0
        self.otp_messages = 0
        self.reserved: dict[str, tuple[int, Purpose]] = {}
        self.carried: dict[str, tuple[int, Purpose]] = {}
        self.settled: set[str] = set()
        self.refused = 0
        self.history: list[tuple[str, int | None, str]] = []

    def _roll(self) -> None:
        today = operating_day(self.clock.now())
        if today != self.day:
            self.day = today
            self.spent_cents = 0
            self.messages = 0
            self.otp_spent_cents = 0
            self.otp_messages = 0
            self.carried = self.reserved
            self.reserved = {}
            self.settled.clear()

    def _until_next_day(self) -> float:
        _, end = operating_day_bounds(self.day)
        return max(1.0, (end - self.clock.now()).total_seconds())

    def _refusal(self, estimated_cents: int, purpose: Purpose) -> str | None:
        cents = self.spent_cents + sum(c for c, _ in self.reserved.values()) + estimated_cents
        count = self.messages + len(self.reserved) + 1
        budget, cap = self.daily_budget_cents, self.daily_message_cap
        if budget is not None and cents > budget:
            return "budget"
        if cap is not None and count > cap:
            return "message_cap"
        open_otp = [c for c, p in self.reserved.values() if p == "otp"]
        otp_cents = self.otp_spent_cents + sum(open_otp)
        otp_count = self.otp_messages + len(open_otp)
        if purpose == "otp":
            refusal, share = "otp_share", self.otp_share_pct
            own_cents, own_count = otp_cents + estimated_cents, otp_count + 1
        else:
            refusal, share = "notice_share", self.notice_share_pct
            if purpose == "notice":
                share -= self.security_reserve_pct
            own_cents, own_count = cents - otp_cents, count - otp_count
        if (budget is not None and own_cents > budget * share // 100) or (
            cap is not None and own_count > cap * share // 100
        ):
            return refusal
        return None

    async def reserve(self, key: str, estimated_cents: int, purpose: Purpose) -> None:
        check_reserve(key, estimated_cents, purpose)
        self._roll()
        if key in self.reserved:
            return
        refusal = self._refusal(estimated_cents, purpose)
        if refusal is not None:
            self.refused += 1
            raise BudgetExceeded(
                message="SMS budget for the operating day is exhausted",
                retry_after=self._until_next_day(),
                detail={"spent_cents": self.spent_cents, "messages": self.messages, "refusal": refusal},
            )
        self.reserved[key] = (estimated_cents, purpose)

    async def settle(self, key: str, actual_cents: int | None, outcome: Outcome) -> None:
        check_settle(key, actual_cents, outcome)
        self._roll()
        if key in self.reserved:
            estimated, purpose = self.reserved.pop(key)
        elif key in self.settled:
            return
        else:
            estimated, purpose = self.carried.pop(key, (0, None))
        self.settled.add(key)
        self.history.append((key, actual_cents, outcome))
        if outcome in SPENT_OUTCOMES:
            cost = estimated if actual_cents is None else actual_cents
            self.spent_cents += cost
            self.messages += 1
            if purpose == "otp":
                self.otp_spent_cents += cost
                self.otp_messages += 1

    async def healthcheck(self) -> HealthResult:
        self._roll()
        return HealthResult(True, self.name, f"spent {self.spent_cents} cents, {self.messages} messages today")
