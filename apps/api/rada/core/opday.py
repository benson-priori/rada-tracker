from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

NAIROBI = ZoneInfo("Africa/Nairobi")
DAY_STARTS_AT = time(3, 0)


def operating_day(at: datetime) -> date:
    if at.tzinfo is None:
        raise ValueError("operating_day needs an aware datetime")
    return (at.astimezone(NAIROBI) - timedelta(hours=DAY_STARTS_AT.hour)).date()


def operating_day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, DAY_STARTS_AT, tzinfo=NAIROBI)
    end = datetime.combine(day + timedelta(days=1), DAY_STARTS_AT, tzinfo=NAIROBI)
    return start.astimezone(UTC), end.astimezone(UTC)
