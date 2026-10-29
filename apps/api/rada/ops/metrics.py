import platform
import time
from collections.abc import Iterator, Mapping, Sized
from contextlib import contextmanager
from typing import Any, Protocol

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, Metric
from prometheus_client.registry import Collector

ACK_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0)
HTTP_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)
LAG_BUCKETS = (1, 5, 15, 30, 60, 120, 300, 600, 1800, 3600)
JOB_BUCKETS = (0.1, 0.5, 1, 5, 15, 60, 300, 900, 3600)

STAT_NAMES: dict[str, tuple[str, str]] = {
    "records": ("rada_listener_records_total", "AVL records acknowledged"),
    "duplicates": ("rada_listener_duplicate_records_total", "AVL records the store had already seen"),
    "rejected_records": (
        "rada_listener_rejected_records_total",
        "AVL records the store refused (bad time or position)",
    ),
    "rejected_imei": ("rada_listener_rejected_imei_total", "Handshakes refused because the IMEI is not in inventory"),
    "duplicate_session": (
        "rada_listener_duplicate_sessions_total",
        "Sessions replaced by a newer connection for the same IMEI",
    ),
    "refused_limit": ("rada_listener_refused_connections_total", "Connections refused by the global or per-IP cap"),
    "dropped_bad_packet": ("rada_listener_parse_errors_total", "Connections dropped on a malformed frame"),
    "dropped_error": (
        "rada_listener_internal_errors_total",
        "Connections dropped after an internal error (no ACK sent)",
    ),
    "command_timeout": ("rada_listener_command_timeouts_total", "Codec 12 commands that got no answer in time"),
    "records_out_of_order": (
        "rada_listener_records_out_of_order_total",
        "Records older than the newest the same tracker sent in an earlier packet",
    ),
}


class ListenerLike(Protocol):
    stats: Mapping[str, int]
    active: int
    sessions: Sized
    per_ip: Sized


class ListenerHooks(Protocol):
    def on_packet(self, imei: str, records: int, seconds: float) -> None: ...


class ListenerCollector(Collector):
    def __init__(self, listener: ListenerLike):
        self.listener = listener

    def collect(self) -> Iterator[Metric]:
        lst = self.listener
        yield GaugeMetricFamily(
            "rada_listener_connections_active", "Open TCP connections from trackers", value=lst.active
        )
        yield GaugeMetricFamily("rada_listener_sessions", "Trackers with an accepted session", value=len(lst.sessions))
        yield GaugeMetricFamily("rada_listener_peers", "Distinct peer addresses connected", value=len(lst.per_ip))
        for key, (name, help_text) in STAT_NAMES.items():
            yield CounterMetricFamily(name, help_text, value=lst.stats.get(key, 0))
        other = CounterMetricFamily(
            "rada_listener_stat", "Listener counters without a dedicated metric", labels=["key"]
        )
        for key, value in lst.stats.items():
            if key not in STAT_NAMES:
                other.add_metric([key], value)
        yield other


class PoolLike(Protocol):
    def get_size(self) -> int: ...

    def get_idle_size(self) -> int: ...

    def get_max_size(self) -> int: ...


class DbPoolCollector(Collector):
    def __init__(self, db: Any):
        self.db = db

    def collect(self) -> Iterator[Metric]:
        pool: PoolLike = self.db.pool
        g = GaugeMetricFamily("rada_db_pool_connections", "Database pool connections by state", labels=["state"])
        g.add_metric(["open"], pool.get_size())
        g.add_metric(["idle"], pool.get_idle_size())
        yield g
        yield GaugeMetricFamily("rada_db_pool_max", "Database pool size limit", value=pool.get_max_size())


class _Hooks:
    def __init__(self, metrics: "Metrics"):
        self.metrics = metrics

    def on_packet(self, imei: str, records: int, seconds: float) -> None:
        self.metrics.packets.inc()
        self.metrics.ack_seconds.observe(seconds)


class Metrics:
    content_type = CONTENT_TYPE_LATEST

    def __init__(self, process: str, release: str = "dev", registry: CollectorRegistry | None = None):
        self.process = process
        self.release = release
        r = self.registry = registry or CollectorRegistry()
        self.build_info = Gauge(
            "rada_build_info", "Process identity; always 1", ["process", "release", "python"], registry=r
        )
        self.build_info.labels(process, release, platform.python_version()).set(1)
        self.db_errors = Counter("rada_db_errors_total", "Database errors by SQLSTATE", ["sqlstate"], registry=r)
        self.job_runs = Counter("rada_job_runs_total", "Scheduled job runs by result", ["job", "result"], registry=r)
        self.job_seconds = Histogram(
            "rada_job_seconds", "Scheduled job duration", ["job"], buckets=JOB_BUCKETS, registry=r
        )

        self.packets = Counter("rada_listener_packets_total", "AVL packets acknowledged", registry=r)
        self.ack_seconds = Histogram(
            "rada_listener_ack_seconds", "Complete AVL frame to ACK write", buckets=ACK_BUCKETS, registry=r
        )

        self.outbox_backlog = Gauge(
            "rada_outbox_backlog_events", "Unacked outbox events per consumer", ["consumer"], registry=r
        )
        self.outbox_oldest = Gauge(
            "rada_outbox_oldest_pending_seconds",
            "Age of the oldest unacked event per consumer",
            ["consumer"],
            registry=r,
        )
        self.outbox_parked = Gauge(
            "rada_outbox_parked_events",
            "Outbox events parked and waiting for an operator per consumer",
            ["consumer"],
            registry=r,
        )
        self.events_processed = Counter(
            "rada_worker_events_total", "Outbox events handled by type and result", ["type", "result"], registry=r
        )
        self.positions_lag = Gauge(
            "rada_positions_lag_seconds", "Now minus the newest position time per vehicle", ["vehicle_id"], registry=r
        )
        self.inbox_to_matched = Histogram(
            "rada_payment_inbox_to_matched_seconds",
            "Payment callback received to matched",
            buckets=LAG_BUCKETS,
            registry=r,
        )
        self.payment_feed_lag = Gauge(
            "rada_payment_feed_lag_seconds", "Time since the last confirmation per shortcode", ["shortcode"], registry=r
        )
        self.sms = Counter("rada_sms_total", "SMS attempts by gateway and result", ["gateway", "result"], registry=r)
        self.sms_cost = Counter(
            "rada_sms_cost_cents_total", "SMS cost reported by the gateway, in cents", ["gateway"], registry=r
        )

        self.http_requests = Counter(
            "rada_http_requests_total",
            "HTTP requests by method, route template and status",
            ["method", "route", "status"],
            registry=r,
        )
        self.http_seconds = Histogram(
            "rada_http_request_seconds",
            "HTTP request duration by route template",
            ["method", "route"],
            buckets=HTTP_BUCKETS,
            registry=r,
        )
        self.auth_failures = Counter(
            "rada_auth_failures_total", "Authentication failures by kind", ["kind"], registry=r
        )
        self.denied = Counter("rada_http_denied_total", "Responses with status 403, 404 or 429", ["status"], registry=r)
        self.rls_denials = Counter(
            "rada_rls_denials_total", "Procedure calls refused by tenancy or row level security", registry=r
        )

    def render(self) -> bytes:
        return generate_latest(self.registry)

    def listener_hooks(self) -> ListenerHooks:
        return _Hooks(self)

    @contextmanager
    def time_job(self, name: str) -> Iterator[None]:
        t0 = time.monotonic()
        result = "ok"
        try:
            yield
        except BaseException:
            result = "fail"
            raise
        finally:
            self.job_runs.labels(name, result).inc()
            self.job_seconds.labels(name).observe(time.monotonic() - t0)
