import logging
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from rada.core.errors import RateLimited
from rada.identity.ports import Clock
from rada.identity.store import RateHit
from rada.identity.tokens import key_hash

log = logging.getLogger("rada.api.security.ratelimit")

Dimension = Literal["ip", "user", "tenant", "session", "phone", "email", "device", "login_token", "link"]
Level = Literal["normal", "elevated", "high", "blocked"]


@dataclass(frozen=True, slots=True)
class Rule:
    name: str
    limit: int
    window_seconds: int
    dimension: Dimension


CLASSES: dict[str, tuple[Rule, ...]] = {
    "otp_send": (
        Rule("otp_send_gap", 1, 60, "email"),
        Rule("otp_send_email", 10, 3600, "email"),
        Rule("otp_send_ip", 20, 3600, "ip"),
    ),
    "pin_verify": (Rule("pin_verify_device", 10, 600, "device"), Rule("pin_verify_ip", 30, 600, "ip")),
    "pin_reset": (Rule("pin_reset_email", 10, 600, "email"), Rule("pin_reset_ip", 30, 600, "ip")),
    "otp_verify": (Rule("otp_verify_email", 10, 600, "email"), Rule("otp_verify_ip", 30, 600, "ip")),
    "login": (Rule("login_ip", 10, 60, "ip"), Rule("login_email", 5, 900, "email")),
    "staff_login_resend": (
        Rule("staff_login_resend_gap", 1, 60, "login_token"),
        Rule("staff_login_resend_ip", 20, 3600, "ip"),
    ),
    "totp": (Rule("totp_token", 5, 300, "login_token"), Rule("totp_ip", 30, 300, "ip")),
    "password_link": (Rule("password_link_token", 10, 600, "link"), Rule("password_link_ip", 30, 600, "ip")),
    "step_up": (Rule("step_up_session", 5, 300, "session"), Rule("step_up_ip", 30, 300, "ip")),
    "refresh": (Rule("refresh_session", 30, 3600, "session"), Rule("refresh_ip", 120, 3600, "ip")),
    "lockout": (Rule("lockout_device", 5, 3600, "device"), Rule("lockout_ip", 30, 3600, "ip")),
    "phone_change": (Rule("phone_change_user", 3, 3600, "user"), Rule("phone_change_ip", 20, 3600, "ip")),
    "phone_verify": (Rule("phone_verify_user", 10, 600, "user"), Rule("phone_verify_ip", 30, 600, "ip")),
    "webhook": (Rule("webhook_ip", 600, 60, "ip"),),
    "export": (Rule("export_user", 10, 3600, "user"), Rule("export_ip", 60, 3600, "ip")),
    "job_scan": (Rule("job_scan_user", 20, 600, "user"), Rule("job_scan_ip", 60, 600, "ip")),
    "job_identify": (Rule("job_identify_user", 10, 300, "user"), Rule("job_identify_ip", 30, 300, "ip")),
    "job_photo": (Rule("job_photo_user", 20, 600, "user"), Rule("job_photo_ip", 60, 600, "ip")),
    "transfer_start": (Rule("transfer_start_user", 3, 86400, "user"), Rule("transfer_start_ip", 10, 3600, "ip")),
    "phone_approve": (Rule("phone_approve_user", 10, 3600, "user"), Rule("phone_approve_ip", 30, 3600, "ip")),
    "phone_decline": (Rule("phone_decline_user", 30, 3600, "user"), Rule("phone_decline_ip", 60, 3600, "ip")),
    "phone_auto_approve": (
        Rule("phone_auto_approve_user", 10, 3600, "user"),
        Rule("phone_auto_approve_ip", 30, 3600, "ip"),
    ),
    "deletion_request": (Rule("deletion_request_user", 3, 3600, "user"), Rule("deletion_request_ip", 10, 3600, "ip")),
    "deletion_complete": (
        Rule("deletion_complete_user", 30, 3600, "user"),
        Rule("deletion_complete_ip", 60, 3600, "ip"),
    ),
    "deletion_decline": (Rule("deletion_decline_user", 30, 3600, "user"), Rule("deletion_decline_ip", 60, 3600, "ip")),
    "api": (Rule("api_ip", 600, 60, "ip"), Rule("api_user", 300, 60, "user"), Rule("api_tenant", 3000, 60, "tenant")),
    # An app sends its push token when it signs in and when the token changes, a handful of times a day. Its own small
    # budget keeps a client bug from spending the `api` budget that every screen draws on. Open on a store failure.
    "push_token": (Rule("push_token_user", 20, 600, "user"), Rule("push_token_ip", 60, 600, "ip")),
}
FAIL_CLOSED = frozenset(
    {
        "otp_send",
        "otp_verify",
        "pin_verify",
        "pin_reset",
        "login",
        "staff_login_resend",
        "totp",
        "password_link",
        "step_up",
        "refresh",
        "lockout",
        "webhook",
        "phone_change",
        "phone_verify",
        "job_scan",
        "job_photo",
        "job_identify",
        "export",
        "transfer_start",
        "phone_approve",
        "phone_decline",
        "phone_auto_approve",
        "deletion_request",
        "deletion_complete",
        "deletion_decline",
    }
)
REQUEST_DIMENSIONS = frozenset({"ip"})
PRINCIPAL_DIMENSIONS = frozenset({"user", "tenant", "session", "device"})

ESCALATION_WINDOW = 300
ELEVATED_FAILURES, ELEVATED_TEMPLATES = 20, 15
HIGH_FAILURES, HIGH_TEMPLATES = 50, 30
BLOCK_FAILURES, BLOCK_SECONDS = 200, 900
FACTORS = {"normal": 1, "elevated": 2, "high": 5}


class RateLimitStore(Protocol):
    async def rate_limit_hit(self, key: str, window_seconds: int, limit: int) -> RateHit: ...

    async def rate_limit_clear(self, key: str) -> None: ...


class AlertSink(Protocol):
    async def security_alert(self, rule: str, severity: str, subject: str, payload: dict) -> int: ...


class MemoryRateLimitStore:
    def __init__(self, clock: Clock, max_keys: int = 200000):
        self.clock = clock
        self.max_keys = max_keys
        self.keys: OrderedDict[str, deque[datetime]] = OrderedDict()

    async def rate_limit_hit(self, key: str, window_seconds: int, limit: int) -> RateHit:
        now = self.clock.now()
        q = self.keys.get(key)
        if q is None:
            if len(self.keys) >= self.max_keys:
                self.keys.popitem(last=False)
            q = self.keys[key] = deque()
        else:
            self.keys.move_to_end(key)
        cutoff = now - timedelta(seconds=window_seconds)
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= limit:
            return RateHit(False, len(q), max(int((q[0] - cutoff).total_seconds()) + 1, 1))
        q.append(now)
        return RateHit(True, len(q), 0)

    async def rate_limit_clear(self, key: str) -> None:
        self.keys.pop(key, None)


@dataclass
class _Signals:
    failures: deque[datetime]
    templates: dict[str, datetime]
    blocked_until: datetime | None = None
    alerted_at: datetime | None = None


class Escalator:
    def __init__(self, clock: Clock, max_keys: int = 200000, sink: AlertSink | None = None):
        self.clock = clock
        self.max_keys = max_keys
        self.sink = sink
        self.signals: OrderedDict[str, _Signals] = OrderedDict()

    def _get(self, key: str) -> _Signals:
        s = self.signals.get(key)
        if s is None:
            if len(self.signals) >= self.max_keys:
                self.signals.popitem(last=False)
            s = self.signals[key] = _Signals(deque(), {})
        else:
            self.signals.move_to_end(key)
        now = self.clock.now()
        if s.blocked_until is not None and now >= s.blocked_until:
            # A block that has run its course starts a clean slate. Without this the failures that earned the block
            # are still inside the window when it ends, so the key is blocked again at once with nothing left to
            # wait for (`Retry-After: 1`) and a client that keeps retrying is never let back in.
            s.blocked_until = None
            s.failures.clear()
            s.templates.clear()
        cutoff = now - timedelta(seconds=ESCALATION_WINDOW)
        while s.failures and s.failures[0] <= cutoff:
            s.failures.popleft()
        s.templates = {t: at for t, at in s.templates.items() if at > cutoff}
        return s

    async def record(self, key: str, status: int, template: str) -> None:
        s = self._get(key)
        now = self.clock.now()
        s.templates[template] = now
        if status in (401, 403, 404):
            # A 429 is this limiter's own refusal, not evidence of probing. Counting it made every retry of a refused
            # client a new failure, so a phone that was merely rate limited escalated itself to a 15 minute block.
            s.failures.append(now)
        level = self._level(s)
        if level == "blocked" and s.blocked_until is None:
            s.blocked_until = now + timedelta(seconds=BLOCK_SECONDS)
        if (
            level in ("high", "blocked")
            and self.sink is not None
            and (s.alerted_at is None or now - s.alerted_at > timedelta(seconds=ESCALATION_WINDOW))
        ):
            s.alerted_at = now
            await self.sink.security_alert(
                "escalation",
                "high",
                key,
                {
                    "level": level,
                    "failures": len(s.failures),
                    "templates": len(s.templates),
                },
            )

    def _level(self, s: _Signals) -> Level:
        if s.blocked_until and self.clock.now() < s.blocked_until:
            return "blocked"
        failures, templates = len(s.failures), len(s.templates)
        if failures >= BLOCK_FAILURES:
            return "blocked"
        if failures >= HIGH_FAILURES or templates >= HIGH_TEMPLATES:
            return "high"
        if failures >= ELEVATED_FAILURES or templates >= ELEVATED_TEMPLATES:
            return "elevated"
        return "normal"

    def level(self, key: str) -> Level:
        if key not in self.signals:
            return "normal"
        return self._level(self._get(key))

    def blocked_for(self, key: str) -> int:
        s = self.signals.get(key)
        if s is None or s.blocked_until is None:
            return 0
        return max(int((s.blocked_until - self.clock.now()).total_seconds()), 0)


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    retry_after: int = 0
    rule: str | None = None


class RateLimiter:
    def __init__(
        self, store: RateLimitStore, escalator: Escalator, *, enabled: bool = True, sink: AlertSink | None = None
    ):
        self.store = store
        self.escalator = escalator
        self.enabled = enabled
        self.sink = sink

    @staticmethod
    def rules(class_name: str, dimensions: frozenset[str] | None = None) -> tuple[Rule, ...]:
        if class_name not in CLASSES:
            raise ValueError(f"unknown rate class: {class_name}")
        rules = CLASSES[class_name]
        return rules if dimensions is None else tuple(r for r in rules if r.dimension in dimensions)

    async def check(
        self, class_name: str, values: dict[str, str], *, dimensions: frozenset[str] | None = None
    ) -> Decision:
        if not self.enabled:
            return Decision(True)
        for rule in self.rules(class_name, dimensions):
            value = values.get(rule.dimension)
            if value is None:
                continue
            escalation_key = f"{rule.dimension}:{value}" if rule.dimension in ("ip", "user") else None
            level = self.escalator.level(escalation_key) if escalation_key else "normal"
            if level == "blocked":
                return Decision(False, max(self.escalator.blocked_for(escalation_key or ""), 1), rule.name)
            limit = max(1, rule.limit // FACTORS[level])
            key = f"{rule.name}:{key_hash(value)}"
            try:
                hit = await self.store.rate_limit_hit(key, rule.window_seconds, limit)
            except Exception:
                log.exception("rate limit store failed for class %s", class_name)
                await self._alert_store_down(class_name)
                if class_name in FAIL_CLOSED:
                    return Decision(False, 30, rule.name)
                continue
            if not hit.allowed:
                return Decision(False, max(hit.retry_after, 1), rule.name)
        return Decision(True)

    async def _alert_store_down(self, class_name: str) -> None:
        """A failing sink must not turn a fail-closed refusal into a 500, nor stop a fail-open class serving."""
        if self.sink is None:
            return
        try:
            await self.sink.security_alert("rate_limit_store_down", "high", class_name, {})
        except Exception:
            log.exception("rate limit store-down alert failed for class %s", class_name)

    async def enforce(
        self, class_name: str, values: dict[str, str], *, dimensions: frozenset[str] | None = None
    ) -> None:
        decision = await self.check(class_name, values, dimensions=dimensions)
        if not decision.allowed:
            raise RateLimited("", "rate_limited", {"retry_after": decision.retry_after, "rule": decision.rule})

    async def forget(self, class_name: str, rule_name: str, values: dict[str, str]) -> None:
        """Ends one rule's wait early, as when a correct code ends the wait before the next code to that phone. A
        store failure is logged and leaves the wait in place, which only delays the user."""
        for rule in self.rules(class_name):
            value = values.get(rule.dimension)
            if rule.name != rule_name or value is None:
                continue
            try:
                await self.store.rate_limit_clear(f"{rule.name}:{key_hash(value)}")
            except Exception:
                log.exception("rate limit clear failed for rule %s", rule.name)

    async def observe(self, ip: str, user_id: str | None, status: int, template: str) -> None:
        await self.escalator.record(f"ip:{ip}", status, template)
        if user_id:
            await self.escalator.record(f"user:{user_id}", status, template)
