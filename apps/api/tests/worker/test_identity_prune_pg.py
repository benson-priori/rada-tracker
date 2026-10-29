"""The identity prunes on the real procedures, as the worker. A keep the setting accepts but the database refuses
would stop the job every night, so the setting's bounds are called here as they are written."""

from datetime import timedelta

import pytest

from rada.core.errors import Invalid
from rada.core.settings import Settings
from rada.identity.jobs import IdentityJobs
from rada.worker.jobs import PRUNE_PAGE, RATE_LIMITS_KEEP


def bounds(field: str) -> tuple[int, int]:
    meta = Settings.model_fields[field].metadata
    return next(m.ge for m in meta if hasattr(m, "ge")), next(m.le for m in meta if hasattr(m, "le"))


async def test_the_login_events_keep_is_accepted_at_each_bound_of_the_setting_and_refused_past_them(worker_db):
    jobs = IdentityJobs(worker_db)
    low, high = bounds("worker_login_events_keep_days")
    for days in (low, Settings().worker_login_events_keep_days, high):
        assert await jobs.prune_login_events(keep=timedelta(days=days), limit=PRUNE_PAGE) >= 0
    for days in (low - 1, high + 1):
        with pytest.raises(Invalid) as e:
            await jobs.prune_login_events(keep=timedelta(days=days), limit=PRUNE_PAGE)
        assert e.value.code == "window_invalid"


async def test_the_rate_limit_keep_and_page_are_ones_the_database_takes(worker_db):
    run = await IdentityJobs(worker_db).prune_rate_limits(keep=RATE_LIMITS_KEEP, limit=PRUNE_PAGE)
    assert run.hits >= 0
    assert run.budgets >= 0
