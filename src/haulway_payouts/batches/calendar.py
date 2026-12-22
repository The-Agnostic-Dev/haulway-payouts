from datetime import date, timedelta

from ..core.clock import is_working_day, previous_working_day
from ..core.errors import UpstreamError
from ..db.pool import transaction
from ..upstream.client import Api


def refresh(api: Api, year: int) -> int:
    """Copies the public holidays from the API. The copy is used when the API is down."""
    cities = api.calendar(year)
    if not cities:
        raise UpstreamError("haulway-api sent an empty calendar")
    count = 0
    with transaction() as conn:
        conn.execute("DELETE FROM holidays WHERE extract(year FROM day) = %s", [year])
        for city in cities:
            for holiday in city.holidays:
                conn.execute(
                    """INSERT INTO holidays (currency, day, name) VALUES (%s, %s, %s)
                       ON CONFLICT (currency, day) DO UPDATE SET name = EXCLUDED.name""",
                    [city.currency, holiday.day, holiday.name],
                )
                count += 1
    return count


def holidays(currency: str) -> set[date]:
    with transaction() as conn:
        rows = conn.execute("SELECT day FROM holidays WHERE currency = %s", [currency]).fetchall()
    return {row["day"] for row in rows}


def pays_on(currency: str, day: date) -> bool:
    return is_working_day(day, holidays(currency))


def weekly_payout_day(currency: str, day: date) -> date:
    friday = day - timedelta(days=day.weekday()) + timedelta(days=4)
    off_days = holidays(currency)
    if is_working_day(friday, off_days):
        return friday
    return previous_working_day(friday, off_days)


def pays_for(payout_day: date) -> date:
    """The last business date in a batch. On a Monday that is Sunday, so the weekend is in it."""
    return payout_day - timedelta(days=1)
