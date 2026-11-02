from datetime import UTC, datetime, timedelta
from uuid import uuid4

from rada.trips.models import Trip, TripsPage

AT = datetime(2026, 10, 20, 5, tzinfo=UTC)
TENANT, VEHICLE = uuid4(), uuid4()


def trip(minute: int) -> Trip:
    return Trip(
        uuid4(), TENANT, VEHICLE, "KDA 001A", None, "done", AT + timedelta(minutes=minute), None, None,
        None, [], None, 0, 0, 0, 0, "a-b", None, 1, False, None, None, "arrived", [], None, None, None, None, None,
        None,
    )  # fmt: skip


def test_a_probe_beyond_the_limit_keeps_the_read_order_and_names_the_last_kept_trip():
    read = [trip(m) for m in (9, 5, 5, 0)]
    page = TripsPage.probed(read, 3)
    assert page.trips == tuple(read[:3]) and page.before == read[2].id


def test_a_probe_that_fits_is_the_last_page():
    read = [trip(m) for m in (9, 5)]
    assert TripsPage.probed(read, 2) == TripsPage(tuple(read), None)
    assert TripsPage.probed(read, 5) == TripsPage(tuple(read), None)
    assert TripsPage.probed([], 2) == TripsPage((), None)
