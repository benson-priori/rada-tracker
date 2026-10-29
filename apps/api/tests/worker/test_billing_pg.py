"""The billing gauge on the real procedure, as the worker. Its label is bounded by the worker's constant, and a name
the database returns outside it is only logged, so this is where a rename made on one side alone turns red."""

from rada.billing.jobs import BillingJobs
from rada.worker.jobs import BILLING_CHECKS, export_billing_checks
from tests.worker.support import metrics, sample


async def test_the_worker_names_are_the_checks_billing_returns_in_its_order(worker_db):
    rows = await BillingJobs(worker_db).invariants()
    assert tuple(r.check_name for r in rows) == BILLING_CHECKS


async def test_every_check_is_exported_from_the_real_procedure(worker_db):
    ops, wm = metrics()
    out = await export_billing_checks(BillingJobs(worker_db), wm)
    assert out["checked"] == len(BILLING_CHECKS)
    for name in BILLING_CHECKS:
        assert sample(ops, "rada_billing_invariant_failing", check=name) is not None, name
