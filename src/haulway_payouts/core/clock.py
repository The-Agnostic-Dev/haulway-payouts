"""Business days. A payout day is the local day of the city whose currency is paid."""

from collections.abc import Set as AbstractSet
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

TIMEZONES = {
    "NGN": ZoneInfo("Africa/Lagos"),
    "GHS": ZoneInfo("Africa/Accra"),
    "KES": ZoneInfo("Africa/Nairobi"),
}


def utcnow() -> datetime:
    return datetime.now(UTC)


def local_now(currency: str, now: datetime | None = None) -> datetime:
    return (now or utcnow()).astimezone(TIMEZONES[currency])


def local_day(currency: str, now: datetime | None = None) -> date:
    return local_now(currency, now).date()


def is_working_day(day: date, holidays: AbstractSet[date]) -> bool:
    return day.weekday() < 5 and day not in holidays


def next_working_day(day: date, holidays: AbstractSet[date]) -> date:
    day += timedelta(days=1)
    while not is_working_day(day, holidays):
        day += timedelta(days=1)
    return day


def previous_working_day(day: date, holidays: AbstractSet[date]) -> date:
    day -= timedelta(days=1)
    while not is_working_day(day, holidays):
        day -= timedelta(days=1)
    return day


def working_days_between(start: date, end: date, holidays: AbstractSet[date]) -> int:
    """Working days after start, up to and including end."""
    count = 0
    day = start
    while day < end:
        day += timedelta(days=1)
        if is_working_day(day, holidays):
            count += 1
    return count
