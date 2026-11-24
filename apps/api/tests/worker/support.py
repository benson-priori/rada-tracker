import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from rada.adapters.clock import FakeClock
from rada.adapters.geocoder.pg_store import PgPlaceStore
from rada.adapters.payments import FakePaymentSource
from rada.adapters.push import FakePushGateway
from rada.alerts.jobs import AlertsJobs
from rada.billing.jobs import BillingJobs
from rada.core.maintenance import CoreJobs
from rada.core.settings import Settings
from rada.devices.jobs import DeviceJobs
from rada.fleet.jobs import FleetJobs
from rada.identity.jobs import IdentityJobs
from rada.ops.metrics import Metrics
from rada.payments.inbox import PaymentsInbox
from rada.payments.intake import InboxSweeper, PaymentIntake
from rada.payments.jobs import PaymentsJobs
from rada.trips.engine_store import EngineStore
from rada.worker.jobs import Services, scheduled
from rada.worker.metrics import WorkerMetrics
from rada.worker.scheduler import Job

AT = datetime(2026, 10, 23, 0, 45, tzinfo=UTC)
PHONE = "+254712345678"


def metrics() -> tuple[Metrics, WorkerMetrics]:
    ops = Metrics("worker")
    return ops, WorkerMetrics(ops)


def table(db: Any, s: Settings | None = None) -> tuple[dict[str, Job], Metrics]:
    """The worker's scheduled jobs by name, over `db` (a `RecordingDb` or a real one) and a clock at `AT`."""
    ops, wm = metrics()
    svc = Services(
        payments=PaymentsJobs(db),
        sweeper=InboxSweeper(db, PaymentIntake(PaymentsInbox(db), {})),
        alerts=AlertsJobs(db),
        engine=EngineStore(db),
        core=CoreJobs(db),
        devices=DeviceJobs(db),
        places=PgPlaceStore(db),
        fleet=FleetJobs(db),
        billing=BillingJobs(db),
        statements=FakePaymentSource(),
        identity=IdentityJobs(db),
        push=FakePushGateway(),
    )
    return {j.name: j for j in scheduled(s or Settings(), svc, db, wm, FakeClock(AT))}, ops


def sample(ops: Metrics, metric: str, /, **labels: str) -> float | None:
    return ops.registry.get_sample_value(metric, labels)


def records(caplog: Any, event: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "event", None) == event]


def stop_after(n: int, stop: asyncio.Event, then: Callable[[int], Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
    """A step or job body that sets `stop` on its n-th call; `then(call)` gives its result or raises."""
    calls = 0

    async def body(*_: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls >= n:
            stop.set()
        return await then(calls)

    return body
