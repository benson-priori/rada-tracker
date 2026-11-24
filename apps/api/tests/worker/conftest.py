from datetime import time

import pytest

from rada.alerts.store import AlertsStore
from tests.fleet.test_fleet_pg import BOOTSTRAP


@pytest.fixture
async def no_quiet_hours(admin, api_db):
    """Quiet hours are one platform-wide window read at claim time: off for the test and restored after, so a send
    never depends on the hour the suite runs."""
    start, end = await admin.fetchrow("select quiet_start, quiet_end from alerts.settings")
    store = AlertsStore(api_db)
    await store.quiet_hours_set(BOOTSTRAP, time(0), time(0))
    try:
        yield
    finally:
        await store.quiet_hours_set(BOOTSTRAP, start, end)
