import random

from prometheus_client import CollectorRegistry, Gauge

from rada.adapters.clock import FakeClock
from rada.core.outbox import Event, Outbox
from rada.worker.consumer import Consumer
from rada.worker.loop import Loop
from rada.worker.metrics import replace
from rada.worker.scheduler import Job, JobRunner
from rada.worker.timing import Daily, Every
from tests.contract import RecordingDb
from tests.worker.support import AT, metrics, sample


async def noop(*_: object) -> None: ...


def test_each_jobs_series_exist_at_zero_from_start_so_an_alert_sees_the_first_failure():
    ops, wm = metrics()
    for job in (Job("t.every", noop, Every(60)), Job("t.daily", noop, Daily(0, 40))):
        JobRunner(job, FakeClock(AT), wm, random.Random(0))
    for result in ("ok", "fail"):
        assert sample(ops, "rada_job_runs_total", job="t.every", result=result) == 0
    assert sample(ops, "rada_job_interval_seconds", job="t.every") == 60
    assert sample(ops, "rada_job_interval_seconds", job="t.daily") == 86400
    assert sample(ops, "rada_job_last_success_timestamp_seconds", job="t.every") is None


def test_a_loops_failures_and_a_consumers_parks_exist_at_zero_from_start():
    ops, wm = metrics()
    Loop("sender", noop, interval=5, timeout=60, clock=FakeClock(AT), metrics=wm, rng=random.Random(0))

    async def handler(e: Event) -> None: ...

    box = Outbox(RecordingDb("rada_worker"), "worker.billing", {"install.job_activated": handler})
    Consumer(box, batch=10, clock=FakeClock(AT), metrics=wm)
    assert sample(ops, "rada_worker_loop_failures_total", loop="sender") == 0
    assert sample(ops, "rada_worker_outbox_parked_total", consumer="worker.billing") == 0


def test_a_replaced_gauge_keeps_its_series_present_while_the_stale_ones_are_removed():
    gauge = Gauge("t_failing", "t", ["check"], registry=CollectorRegistry())
    gauge.labels("kept").set(1)
    gauge.labels("stale").set(2)
    seen = []
    remove = gauge.remove

    def removing(label):
        seen.append({s.labels["check"]: s.value for s in gauge.collect()[0].samples})
        remove(label)

    gauge.remove = removing
    replace(gauge, {"kept": 5, "new": 0})
    assert seen == [{"kept": 5, "stale": 2, "new": 0}]
    assert {s.labels["check"]: s.value for s in gauge.collect()[0].samples} == {"kept": 5, "new": 0}
