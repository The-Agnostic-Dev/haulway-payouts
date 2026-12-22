"""Tells haulway-api about every change, in order, through the outbox table."""

from psycopg.types.json import Jsonb

from ..core.ids import new_id
from ..db.pool import Conn, must_one
from .models import Payout


def record(conn: Conn, payout: Payout) -> None:
    sequence = must_one(
        conn,
        """UPDATE payouts SET event_sequence = event_sequence + 1 WHERE id = %s
           RETURNING event_sequence""",
        [payout.id],
    )["event_sequence"]
    event_id = new_id("evt")
    body = {
        "event_id": event_id,
        "sequence": sequence,
        "payout": {
            "id": payout.id,
            "payee_type": payout.payee_type,
            "payee_id": payout.payee_id,
            "currency": payout.currency,
            "gross_minor": payout.gross_minor,
            "fee_minor": payout.fee_minor,
            "net_minor": payout.net_minor,
            "status": payout.status,
            "provider": payout.provider,
            "provider_ref": payout.provider_ref,
            "bank_name": payout.bank_name,
            "account_last4": payout.last4,
            "failure_reason": payout.failure_reason or payout.hold_reason,
            "business_date": payout.business_date.isoformat(),
            "paid_at": payout.paid_at.isoformat() if payout.paid_at else None,
        },
    }
    conn.execute(
        "INSERT INTO outbox (id, payout_id, sequence, body) VALUES (%s, %s, %s, %s)",
        [event_id, payout.id, sequence, Jsonb(body)],
    )
