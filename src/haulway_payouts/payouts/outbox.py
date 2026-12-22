import logging

from ..core.clock import utcnow
from ..core.errors import PayoutsError
from ..core.retry import next_try
from ..db.pool import many, one, transaction
from ..upstream.client import Api

log = logging.getLogger(__name__)


def deliver(api: Api, limit: int) -> int:
    """Sends waiting events. For one payout, an event waits until the earlier ones have arrived."""
    with transaction() as conn:
        waiting = many(
            conn,
            """SELECT o.id FROM outbox o
                WHERE o.sent_at IS NULL AND o.run_at <= now()
                  AND NOT EXISTS (SELECT 1 FROM outbox e WHERE e.payout_id = o.payout_id
                                     AND e.sent_at IS NULL AND e.sequence < o.sequence)
                ORDER BY o.created_at, o.id LIMIT %s""",
            [limit],
        )
    sent = 0
    for row in waiting:
        sent += _deliver_one(api, row["id"])
    return sent


def _deliver_one(api: Api, event_id: str) -> bool:
    with transaction() as conn:
        event = one(
            conn,
            "SELECT * FROM outbox WHERE id = %s AND sent_at IS NULL FOR UPDATE SKIP LOCKED",
            [event_id],
        )
        if event is None:
            return False
        try:
            api.send_event(event["body"])
        except PayoutsError as error:
            tries = event["attempts"] + 1
            conn.execute(
                "UPDATE outbox SET attempts = %s, last_error = %s, run_at = %s WHERE id = %s",
                [tries, error.detail[:300], next_try(utcnow(), tries, first=5), event_id],
            )
            log.warning("event not delivered", extra={"event": event_id, "tries": tries})
            return False
        conn.execute(
            "UPDATE outbox SET sent_at = now(), attempts = attempts + 1 WHERE id = %s", [event_id]
        )
        return True


def waiting_for(payout_id: str) -> int:
    with transaction() as conn:
        row = one(
            conn,
            "SELECT count(*) AS n FROM outbox WHERE payout_id = %s AND sent_at IS NULL",
            [payout_id],
        )
        return int(row["n"]) if row else 0
