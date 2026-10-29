from datetime import UTC, date, datetime, timedelta

import pytest

from rada.core import opday


def test_day_boundary_is_0300_nairobi():
    assert opday.operating_day(datetime(2026, 10, 14, 23, 59, tzinfo=UTC)) == date(2026, 10, 14)
    assert opday.operating_day(datetime(2026, 10, 15, 0, 0, tzinfo=UTC)) == date(2026, 10, 15)


def test_naive_datetime_refused():
    with pytest.raises(ValueError):
        opday.operating_day(datetime(2026, 10, 15))


def test_bounds_are_half_open_in_utc():
    start, end = opday.operating_day_bounds(date(2026, 10, 15))
    assert start == datetime(2026, 10, 15, 0, 0, tzinfo=UTC)
    assert end == datetime(2026, 10, 16, 0, 0, tzinfo=UTC)
    assert opday.operating_day(start) == date(2026, 10, 15)
    assert opday.operating_day(end - timedelta(microseconds=1)) == date(2026, 10, 15)


async def test_python_twin_agrees_with_sql(api_db):
    at = datetime(2026, 3, 28, 20, 0, tzinfo=UTC)
    for _ in range(80):
        assert await api_db.call_value("core.operating_day", at) == opday.operating_day(at), at
        at += timedelta(minutes=37)
    for day in (date(2026, 1, 1), date(2026, 6, 30), date(2026, 12, 31)):
        row = await api_db.call_one("core.operating_day_bounds", day)
        assert (row["start_at"], row["end_at"]) == opday.operating_day_bounds(day)
