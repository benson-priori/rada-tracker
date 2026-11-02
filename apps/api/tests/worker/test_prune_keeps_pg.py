"""Every daily prune on the real procedures, as the worker, through its own job rows. A keep its setting accepts but
the database refuses would stop the job every night (an interval compare counts a month as 30 days, so '2 years' is
720 days), so each setting's bounds and default are run here as they are written."""

import asyncio

import pytest

from rada.core.errors import Invalid
from rada.core.settings import Settings
from tests.contract import RecordingDb
from tests.worker.support import table

KEEPS = {
    "alerts.job_prune": "worker_alerts_keep_days",
    "core.job_prune_events": "worker_events_keep_days",
    "devices.job_prune_rejected": "worker_rejected_keep_days",
    "telemetry.job_prune_device_events": "worker_positions_keep_months",
    "fleet.job_prune_learned_visits": "worker_learned_visits_keep_days",
    "identity.job_prune_login_events": "worker_login_events_keep_days",
}
FIXED = ("fleet.job_prune_place_cache", "identity.job_prune_rate_limits")
GUARDED = ("alerts.job_prune", "identity.job_prune_login_events")


def bounds(field: str) -> tuple[int, int]:
    meta = Settings.model_fields[field].metadata
    return next(m.ge for m in meta if hasattr(m, "ge")), next(m.le for m in meta if hasattr(m, "le"))


def settings(**values: int) -> Settings:
    return Settings(_env_file=None, **values)


async def run(db, name: str, s: Settings) -> object:
    jobs, _ = table(db, s)
    return await jobs[name].run(asyncio.Event())


def test_every_prune_the_worker_schedules_is_run_here():
    jobs, _ = table(RecordingDb("rada_worker"))
    assert {n for n in jobs if ".job_prune" in n} == set(KEEPS) | set(FIXED)


@pytest.mark.parametrize(("name", "field"), KEEPS.items())
async def test_a_prune_runs_at_each_bound_and_the_default_of_its_keep_setting(worker_db, name, field):
    low, high = bounds(field)
    for value in (low, Settings.model_fields[field].default, high):
        await run(worker_db, name, settings(**{field: value}))


@pytest.mark.parametrize("name", FIXED)
async def test_a_prune_with_a_fixed_keep_runs_with_its_page(worker_db, name):
    await run(worker_db, name, settings())


@pytest.mark.parametrize("name", GUARDED)
async def test_the_database_refuses_a_keep_one_day_past_either_bound_of_the_setting(worker_db, name):
    field = KEEPS[name]
    low, high = bounds(field)
    for value in (low - 1, high + 1):
        with pytest.raises(Invalid) as e:
            await run(worker_db, name, settings().model_copy(update={field: value}))
        assert e.value.code == "window_invalid"
