"""Route norms on the real database: the worker reads the settings and the window's trips and replaces a tenant's
norms whole, and the owner's read hides a band under `norm_min_trips`."""

from datetime import UTC, datetime, timedelta

import pytest

from rada.core.errors import Invalid
from rada.trips.norms import GPS, Norm
from rada.trips.store import PgNorms, TripsStore
from tests.fleet.test_fleet_pg import owner_and_tenant

NOW = datetime(2026, 11, 12, 6, 0, tzinfo=UTC)


async def test_a_tenants_norms_are_replaced_whole_and_the_read_hides_a_thin_band(api_db, worker_db):
    owner, tenant = await owner_and_tenant(api_db)
    norms, read = PgNorms(worker_db), TripsStore(api_db)
    config = await norms.config()
    assert config.min_trips >= 2
    first, *rest = config.band_hours
    usual = Norm("alpha-bravo", first, config.min_trips, 1500, 1800, 2100, 11000, 12000, 13000, GPS)
    thin = Norm("bravo-alpha", first, config.min_trips - 1, 900, 900, 900, 5000, 5000, 5000, GPS)

    assert await norms.trips(tenant, NOW - timedelta(days=28), NOW) == []
    assert await norms.apply(tenant, [usual.row(), thin.row()]) == 2

    [shown] = await read.route_norms(owner, tenant)
    assert (shown.route_key, shown.band_start_hour, shown.band_end_hour, shown.trips) == (
        "alpha-bravo",
        first,
        rest[0] if rest else first,
        config.min_trips,
    )
    assert (shown.duration_p50_s, shown.distance_p75_m, shown.distance_source) == (1800, 13000, GPS)
    assert await read.route_norms(owner, tenant, "bravo-alpha") == []

    assert await norms.apply(tenant, []) == 0
    assert await read.route_norms(owner, tenant) == []


async def test_the_trip_read_refuses_a_span_over_92_days(api_db, worker_db):
    _, tenant = await owner_and_tenant(api_db)

    with pytest.raises(Invalid) as refused:
        await PgNorms(worker_db).trips(tenant, NOW - timedelta(days=93), NOW)
    assert refused.value.code == "range_invalid"


async def test_a_norm_row_out_of_shape_is_refused(api_db, worker_db):
    _, tenant = await owner_and_tenant(api_db)

    with pytest.raises(Invalid) as refused:
        await PgNorms(worker_db).apply(tenant, [{"route_key": "alpha-bravo", "band": 5}])
    assert refused.value.code == "norms_invalid"
