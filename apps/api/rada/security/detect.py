from __future__ import annotations

import statistics
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Protocol

from rada.core.opday import operating_day

BRUTE_FORCE_FAILURES, BRUTE_FORCE_WINDOW = 10, 600
SPRAY_PRINCIPALS, SPRAY_MAX_PER_PRINCIPAL, SPRAY_WINDOW = 10, 3, 1800
NEW_COUNTRY_DAYS = 30
ENUM_WINDOW, ENUM_DISTINCT_IDS, ENUM_MIN_REQUESTS, ENUM_404_RATIO = 300, 15, 20, 0.5
ENUM_SEQUENTIAL_MIN, ENUM_SEQUENTIAL_RATIO = 5, 0.7
FANOUT_WINDOW, FANOUT_TEMPLATES, FANOUT_4XX_RATIO = 300, 20, 0.3
UNMATCHED_FACTOR, UNMATCHED_MIN_RATIO, UNMATCHED_MIN_TOTAL, UNMATCHED_HISTORY_DAYS = 3.0, 0.3, 20, 7
SMS_FACTOR, SMS_MIN, SMS_HISTORY_DAYS = 10.0, 50, 7
ACTION_FACTOR, ACTION_MIN, ACTION_HISTORY_HOURS, ACTION_MIN_HISTORY = 5.0, 100, 168, 24
MAX_KEYS = 100000


@dataclass(frozen=True, slots=True)
class AuthEvent:
    at: datetime
    kind: str
    outcome: str
    principal: str | None
    ip: str
    country: str | None = None


@dataclass(frozen=True, slots=True)
class RequestEvent:
    at: datetime
    principal: str | None
    ip: str
    route: str
    status: int
    object_id: str | None = None


@dataclass(frozen=True, slots=True)
class PaymentEvent:
    at: datetime
    trans_id: str
    shortcode: str
    secret_ok: bool = True
    source_ip_allowed: bool = True


@dataclass(frozen=True, slots=True)
class MatchStats:
    at: datetime
    tenant: str
    day: str
    matched: int
    unmatched: int
    assigned: int = 0


@dataclass(frozen=True, slots=True)
class SmsHour:
    at: datetime
    hour: int
    count: int


@dataclass(frozen=True, slots=True)
class ActionHour:
    at: datetime
    principal: str
    count: int


Event = AuthEvent | RequestEvent | PaymentEvent | MatchStats | SmsHour | ActionHour


@dataclass(frozen=True, slots=True)
class Alert:
    rule: str
    severity: str
    subject: str
    at: datetime
    evidence: dict


class AlertSink(Protocol):
    def emit(self, alert: Alert) -> None: ...


class ListSink:
    def __init__(self) -> None:
        self.alerts: list[Alert] = []

    def emit(self, alert: Alert) -> None:
        self.alerts.append(alert)


class AlertStore(Protocol):
    async def security_alert(self, rule: str, severity: str, subject: str, payload: dict) -> int: ...


class OutboxSink:
    """Buffers alerts from the pure detector, then writes them to `core.security_alert` so the worker routes
    one `security.alert` event per alert. `emit` stays synchronous; the caller awaits `flush`."""

    def __init__(self, store: AlertStore, max_pending: int = 1000) -> None:
        self.store = store
        self.max_pending = max_pending
        self.pending: deque[Alert] = deque(maxlen=max_pending)
        self.dropped = 0

    def emit(self, alert: Alert) -> None:
        if len(self.pending) == self.max_pending:
            self.dropped += 1
        self.pending.append(alert)

    async def flush(self) -> int:
        written = 0
        while self.pending:
            alert = self.pending.popleft()
            await self.store.security_alert(
                alert.rule,
                alert.severity,
                alert.subject,
                {"at": alert.at.isoformat(), **alert.evidence},
            )
            written += 1
        return written


class _Keyed:
    def __init__(self, max_keys: int):
        self.max_keys = max_keys
        self.items: OrderedDict[str, deque] = OrderedDict()

    def get(self, key: str) -> deque:
        q = self.items.get(key)
        if q is None:
            if len(self.items) >= self.max_keys:
                self.items.popitem(last=False)
            q = self.items[key] = deque()
        else:
            self.items.move_to_end(key)
        return q


def _prune(q: deque, cutoff: datetime) -> None:
    while q and q[0][0] <= cutoff:
        q.popleft()


def _sequential_ratio(ids: list[int]) -> float:
    if len(ids) < 2:
        return 0.0
    ordered = sorted(set(ids))
    close = sum(1 for a, b in pairwise(ordered) if b - a <= 2)
    return close / (len(ordered) - 1) if len(ordered) > 1 else 0.0


@dataclass
class Detector:
    sink: AlertSink | None = None
    max_keys: int = MAX_KEYS
    _brute: _Keyed = field(init=False)
    _spray: _Keyed = field(init=False)
    _countries: _Keyed = field(init=False)
    _enum: _Keyed = field(init=False)
    _fanout: _Keyed = field(init=False)
    _trans: _Keyed = field(init=False)
    _unmatched: _Keyed = field(init=False)
    _sms: _Keyed = field(init=False)
    _actions: _Keyed = field(init=False)
    _alerted: OrderedDict[tuple[str, str], datetime] = field(init=False)

    def __post_init__(self) -> None:
        for name in ("_brute", "_spray", "_countries", "_enum", "_fanout", "_trans", "_unmatched", "_sms", "_actions"):
            setattr(self, name, _Keyed(self.max_keys))
        self._alerted = OrderedDict()

    def observe(self, event: Event) -> list[Alert]:
        if isinstance(event, AuthEvent):
            alerts = self._auth(event)
        elif isinstance(event, RequestEvent):
            alerts = self._request(event)
        elif isinstance(event, PaymentEvent):
            alerts = self._payment(event)
        elif isinstance(event, MatchStats):
            alerts = self._match(event)
        elif isinstance(event, SmsHour):
            alerts = self._sms_hour(event)
        elif isinstance(event, ActionHour):
            alerts = self._action(event)
        else:
            raise TypeError(f"unknown event: {type(event).__name__}")
        if self.sink is not None:
            for a in alerts:
                self.sink.emit(a)
        return alerts

    def _fire(self, rule: str, severity: str, subject: str, at: datetime, evidence: dict, cooldown: int) -> list[Alert]:
        key = (rule, subject)
        last = self._alerted.get(key)
        if last is not None and at - last < timedelta(seconds=cooldown):
            return []
        if len(self._alerted) >= self.max_keys:
            self._alerted.popitem(last=False)
        self._alerted[key] = at
        return [Alert(rule, severity, subject, at, evidence)]

    def _auth(self, e: AuthEvent) -> list[Alert]:
        alerts: list[Alert] = []
        success = e.outcome in ("ok", "sent", "rotated")
        if e.kind == "refresh" and e.outcome == "reused":
            alerts += self._fire("D10_refresh_reuse", "high", e.principal or e.ip, e.at, {"ip": e.ip}, 0)
        if not success and e.principal:
            q = self._brute.get(f"p:{e.principal}")
            q.append((e.at, e.ip))
            _prune(q, e.at - timedelta(seconds=BRUTE_FORCE_WINDOW))
            if len(q) >= BRUTE_FORCE_FAILURES:
                ips = {ip for _, ip in q}
                alerts += self._fire(
                    "D1_brute_force",
                    "high",
                    e.principal,
                    e.at,
                    {"failures": len(q), "ips": len(ips), "distributed": len(ips) > 1},
                    BRUTE_FORCE_WINDOW,
                )
        if not success:
            q = self._spray.get(f"ip:{e.ip}")
            q.append((e.at, e.principal or "?"))
            _prune(q, e.at - timedelta(seconds=SPRAY_WINDOW))
            per: dict[str, int] = {}
            for _, p in q:
                per[p] = per.get(p, 0) + 1
            if len(per) >= SPRAY_PRINCIPALS and max(per.values()) <= SPRAY_MAX_PER_PRINCIPAL:
                alerts += self._fire(
                    "D2_spraying", "critical", e.ip, e.at, {"principals": len(per), "attempts": len(q)}, SPRAY_WINDOW
                )
        if e.outcome == "ok" and e.principal and e.country:
            q = self._countries.get(f"p:{e.principal}")
            _prune(q, e.at - timedelta(days=NEW_COUNTRY_DAYS))
            known = {c for _, c in q}
            if known and e.country not in known:
                alerts += self._fire(
                    "D3_new_country",
                    "high",
                    e.principal,
                    e.at,
                    {"country": e.country, "known": sorted(known), "ip": e.ip},
                    0,
                )
            q.append((e.at, e.country))
        return alerts

    def _request(self, e: RequestEvent) -> list[Alert]:
        alerts: list[Alert] = []
        subject = e.principal or e.ip
        if e.object_id is not None:
            q = self._enum.get(f"{subject}|{e.route}")
            q.append((e.at, e.status, e.object_id))
            _prune(q, e.at - timedelta(seconds=ENUM_WINDOW))
            ids = {oid for _, _, oid in q}
            n = len(q)
            not_found = sum(1 for _, s, _ in q if s == 404)
            numeric = [int(oid) for oid in ids if oid.isdigit()]
            sequential = len(numeric) >= ENUM_SEQUENTIAL_MIN and _sequential_ratio(numeric) > ENUM_SEQUENTIAL_RATIO
            many = len(ids) >= ENUM_DISTINCT_IDS
            misses = n >= ENUM_MIN_REQUESTS and not_found / n >= ENUM_404_RATIO
            if many or misses or sequential:
                alerts += self._fire(
                    "D4_enumeration",
                    "high",
                    subject,
                    e.at,
                    {
                        "route": e.route,
                        "distinct_ids": len(ids),
                        "requests": n,
                        "not_found_ratio": round(not_found / n, 2),
                        "attack_type": "sequential" if sequential else "random",
                    },
                    ENUM_WINDOW,
                )
        q = self._fanout.get(f"s:{subject}")
        q.append((e.at, e.route, e.status))
        _prune(q, e.at - timedelta(seconds=FANOUT_WINDOW))
        routes = {r for _, r, _ in q}
        client_errors = sum(1 for _, _, s in q if 400 <= s < 500)
        if len(routes) >= FANOUT_TEMPLATES and client_errors / len(q) >= FANOUT_4XX_RATIO:
            alerts += self._fire(
                "D5_fan_out",
                "medium",
                subject,
                e.at,
                {"templates": len(routes), "requests": len(q), "client_error_ratio": round(client_errors / len(q), 2)},
                FANOUT_WINDOW,
            )
        return alerts

    def _payment(self, e: PaymentEvent) -> list[Alert]:
        alerts: list[Alert] = []
        if not e.secret_ok or not e.source_ip_allowed:
            alerts += self._fire(
                "D6_forged_callback",
                "critical",
                e.shortcode,
                e.at,
                {"secret_ok": e.secret_ok, "source_ip_allowed": e.source_ip_allowed},
                0,
            )
            return alerts
        day = operating_day(e.at).isoformat()
        q = self._trans.get(f"day:{day}")
        if any(t == e.trans_id for _, t in q):
            alerts += self._fire(
                "D6_duplicate_transid", "medium", e.trans_id, e.at, {"shortcode": e.shortcode, "day": day}, 0
            )
        else:
            q.append((e.at, e.trans_id))
        return alerts

    def _match(self, e: MatchStats) -> list[Alert]:
        alerts: list[Alert] = []
        total = e.matched + e.unmatched + e.assigned
        ratio = e.unmatched / total if total else 0.0
        q = self._unmatched.get(f"t:{e.tenant}")
        history = [r for _, r in q]
        if len(history) >= 3 and total >= UNMATCHED_MIN_TOTAL and ratio > UNMATCHED_MIN_RATIO:
            median = statistics.median(history)
            if ratio > UNMATCHED_FACTOR * median:
                alerts += self._fire(
                    "D7_unmatched_spike",
                    "medium",
                    e.tenant,
                    e.at,
                    {"day": e.day, "ratio": round(ratio, 2), "median": round(median, 2), "total": total},
                    0,
                )
        q.append((e.at, ratio))
        while len(q) > UNMATCHED_HISTORY_DAYS:
            q.popleft()
        return alerts

    def _sms_hour(self, e: SmsHour) -> list[Alert]:
        alerts: list[Alert] = []
        q = self._sms.get(f"h:{e.hour}")
        history = [c for _, c in q]
        if len(history) >= 3 and e.count > SMS_MIN and e.count > SMS_FACTOR * statistics.median(history):
            alerts += self._fire(
                "D8_sms_volume",
                "critical",
                f"hour:{e.hour}",
                e.at,
                {"count": e.count, "median": statistics.median(history), "action": "pause"},
                0,
            )
        q.append((e.at, e.count))
        while len(q) > SMS_HISTORY_DAYS:
            q.popleft()
        return alerts

    def _action(self, e: ActionHour) -> list[Alert]:
        alerts: list[Alert] = []
        q = self._actions.get(f"p:{e.principal}")
        history = sorted(c for _, c in q)
        if len(history) >= ACTION_MIN_HISTORY:
            p95 = history[int(0.95 * (len(history) - 1))]
            if e.count > ACTION_MIN and e.count > ACTION_FACTOR * max(p95, 1):
                alerts += self._fire("D9_action_rate", "high", e.principal, e.at, {"count": e.count, "p95": p95}, 3600)
        q.append((e.at, e.count))
        while len(q) > ACTION_HISTORY_HOURS:
            q.popleft()
        return alerts
