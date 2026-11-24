from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Protocol

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

JOB_OK, JOB_FAIL = "ok", "fail"


def replace(gauge: Gauge, values: Mapping[str, float]) -> None:
    """Makes a one-label gauge's series exactly `values`: sets each, then removes the labels not in it. It never
    clears first, so a scrape between the two steps never sees the series missing, which would resolve a firing
    alert and fire it again."""
    for label, value in values.items():
        gauge.labels(label).set(value)
    for sample in gauge.collect()[0].samples:
        (label,) = sample.labels.values()
        if label not in values:
            gauge.remove(label)


class OpsMetrics(Protocol):
    """What the worker needs of ops' `Metrics`, which it cannot import (ops sits above the worker)."""

    registry: CollectorRegistry
    job_runs: Counter
    job_seconds: Histogram
    outbox_backlog: Gauge
    outbox_oldest: Gauge
    outbox_parked: Gauge


class WorkerMetrics:
    """The worker's series, on the process registry beside ops' own. Labels are names from code (job, loop,
    consumer, outcome, invariant, check, relation), never data, so their number is bounded."""

    def __init__(self, ops: OpsMetrics):
        r = ops.registry
        self.ops = ops
        self.interval = Gauge(
            "rada_job_interval_seconds", "Each scheduled job's period: its interval, or a day", ["job"], registry=r
        )
        self.last_success = Gauge(
            "rada_job_last_success_timestamp_seconds", "When each scheduled job last succeeded", ["job"], registry=r
        )
        self.loop_failures = Counter(
            "rada_worker_loop_failures_total", "Loop steps that raised, by loop", ["loop"], registry=r
        )
        self.loop_alive = Gauge(
            "rada_worker_loop_alive", "1 while a loop or job task runs and is on time", ["loop"], registry=r
        )
        self.items = Counter(
            "rada_worker_items_total", "Items a loop step finished, by outcome", ["loop", "outcome"], registry=r
        )
        self.outbox_parked = Counter(
            "rada_worker_outbox_parked_total", "Outbox events parked as poison, by consumer", ["consumer"], registry=r
        )
        self.invariant_ok = Gauge(
            "rada_payments_invariant_ok", "1 while a payments invariant holds, 0 when it fails", ["name"], registry=r
        )
        self.billing_failing = Gauge(
            "rada_billing_invariant_failing", "Rows failing each billing check, 0 while it holds", ["check"], registry=r
        )
        self.partition_months_ahead = Gauge(
            "rada_telemetry_partition_months_ahead",
            "Monthly partitions in place past this month",
            ["relation"],
            registry=r,
        )
        self.partition_default_rows = Gauge(
            "rada_telemetry_default_partition_rows",
            "Rows that fell into the default partition",
            ["relation"],
            registry=r,
        )

    def job_started(self, job: str, period: float) -> None:
        """Creates the job's series at start-up, so `increase()` sees its first failure."""
        self.interval.labels(job).set(period)
        self.ops.job_runs.labels(job, JOB_OK)
        self.ops.job_runs.labels(job, JOB_FAIL)

    def loop_started(self, loop: str, outcomes: Sequence[str] = ()) -> None:
        self.loop_failures.labels(loop)
        self.items_started(loop, outcomes)

    def items_started(self, loop: str, outcomes: Sequence[str]) -> None:
        """Creates the outcomes' series at 0, so `increase()` sees the first one."""
        for outcome in outcomes:
            self.items.labels(loop, outcome)

    def tally(self, loop: str, outcomes: Sequence[str]) -> Callable[[str], None]:
        """Counts one item a call, for a service that counts as it handles each item rather than a loop a step. The
        outcomes' series start at 0, so `increase()` sees the first one."""
        self.items_started(loop, outcomes)
        return lambda outcome: self.items.labels(loop, outcome).inc()

    def consumer_started(self, consumer: str) -> None:
        self.outbox_parked.labels(consumer)

    def job_ran(self, job: str, seconds: float, at: datetime | None) -> None:
        """`at` is the success time, None for a failure."""
        self.ops.job_runs.labels(job, JOB_OK if at else JOB_FAIL).inc()
        self.ops.job_seconds.labels(job).observe(seconds)
        if at is not None:
            self.last_success.labels(job).set(at.timestamp())

    def loop_failed(self, loop: str) -> None:
        self.loop_failures.labels(loop).inc()

    def counted(self, loop: str, counts: Mapping[str, int]) -> None:
        for outcome, n in counts.items():
            if n:
                self.items.labels(loop, outcome).inc(n)

    def watch(self, name: str, alive: Callable[[], bool]) -> None:
        self.loop_alive.labels(name).set_function(lambda: 1.0 if alive() else 0.0)
