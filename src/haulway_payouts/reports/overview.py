from datetime import date, timedelta
from typing import Any

from ..core.clock import TIMEZONES, local_day
from ..db.pool import many, must_one, transaction


def overview() -> dict[str, Any]:
    with transaction() as conn:
        waiting = many(
            conn,
            """SELECT currency, status, count(*)::int AS count, sum(net_minor)::bigint AS net_minor
                 FROM payouts WHERE status IN ('pending', 'processing', 'sent', 'held')
                GROUP BY currency, status ORDER BY currency, status""",
        )
        outbox = must_one(
            conn,
            """SELECT count(*)::int AS count, min(created_at) AS oldest
                 FROM outbox WHERE sent_at IS NULL""",
        )
        stuck = must_one(
            conn,
            """SELECT count(*)::int AS count FROM payouts
                WHERE status IN ('processing', 'sent') AND next_check_at IS NULL""",
        )
        open_rows = must_one(
            conn,
            """SELECT count(*)::int AS count FROM statement_rows
                WHERE status IN ('unmatched', 'amount_differs')""",
        )
    return {
        "waiting": waiting,
        "outbox": outbox,
        "needs_a_person": stuck["count"],
        "open_statement_rows": open_rows["count"],
    }


def daily_totals(currency: str, days: int = 30) -> list[dict[str, Any]]:
    """What was paid per day of the city, with zero for days without payouts."""
    end = local_day(currency)
    start = end - timedelta(days=days - 1)
    with transaction() as conn:
        rows = many(
            conn,
            """SELECT (paid_at AT TIME ZONE %(tz)s)::date AS day, count(*)::int AS count,
                      sum(net_minor)::bigint AS net_minor, sum(fee_minor)::bigint AS fee_minor
                 FROM payouts WHERE currency = %(currency)s AND status = 'paid'
                  AND (paid_at AT TIME ZONE %(tz)s)::date >= %(start)s
                GROUP BY 1""",
            {"tz": TIMEZONES[currency].key, "currency": currency, "start": start},  # type: ignore[arg-type]
        )
    by_day: dict[date, dict[str, Any]] = {row["day"]: row for row in rows}
    return [
        by_day.get(day, {"day": day, "count": 0, "net_minor": 0, "fee_minor": 0})
        for day in (start + timedelta(days=n) for n in range(days - 1))
    ]


def success_rates(days: int = 30) -> list[dict[str, Any]]:
    with transaction() as conn:
        rows = many(
            conn,
            """SELECT a.provider, p.currency, count(*)::int AS attempts,
                      count(*) FILTER (WHERE a.status = 'paid')::int AS paid,
                      count(*) FILTER (WHERE a.status = 'failed')::int AS failed
                 FROM attempts a JOIN payouts p ON p.id = a.payout_id
                WHERE a.created_at > now() - make_interval(days => %s)
                GROUP BY 1, 2 ORDER BY 1, 2""",
            [days],
        )
    for row in rows:
        finished = row["paid"] + row["failed"]
        row["success_percent"] = round(100 * row["paid"] / finished, 1) if finished else None
    return rows
