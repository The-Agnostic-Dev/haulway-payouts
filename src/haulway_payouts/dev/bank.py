"""The shared part of the two stand-in banks.

The last digits of the account number decide what happens:
  ...0001 the account does not exist        ...0002 the bank is offline
  ...0003 paid first, sent back later       ...0004 the call times out, but the money moves
  ...0005 the call fails and nothing moves  anything else is paid
"""

import secrets
from datetime import date, datetime, timedelta

from ..core.clock import TIMEZONES, utcnow
from ..core.config import settings
from ..db.pool import Row, many, one, transaction

OPENING_BALANCE = 5_000_000_000
CHARGE = 1_000


class AlreadyThere(Exception):
    pass


def outcome_for(account_number: str) -> tuple[str, str | None]:
    match account_number[-4:]:
        case "0001":
            return "failed", "no_account"
        case "0002":
            return "failed", "offline"
        case "0003":
            return "returned", "closed"
    return "paid", None


def accept(
    bank: str,
    reference: str,
    amount_minor: int,
    currency: str,
    account_number: str,
    account_name: str,
    narration: str,
) -> Row:
    outcome, reason = outcome_for(account_number)
    delay = timedelta(seconds=settings().dev_bank_delay_seconds)
    with transaction() as conn:
        row = one(
            conn,
            """INSERT INTO dev_transfers (bank, reference, bank_ref, currency, amount_minor,
                                          account_number, account_name, narration, outcome, reason,
                                          settles_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT DO NOTHING RETURNING *""",
            [
                bank,
                reference,
                f"{bank[:2]}{secrets.token_hex(8)}",
                currency,
                amount_minor,
                account_number,
                account_name,
                narration,
                outcome,
                reason,
                utcnow() + delay,
            ],
        )
    if row is None:
        raise AlreadyThere
    return row


def find(bank: str, reference: str) -> Row | None:
    with transaction() as conn:
        return one(
            conn,
            "SELECT * FROM dev_transfers WHERE bank = %s AND reference = %s",
            [bank, reference],
        )


def state_of(row: Row, now: datetime | None = None) -> str:
    """One of moving, paid, failed, returned."""
    now = now or utcnow()
    if row["returned_at"]:
        return "returned"
    if now < row["settles_at"]:
        return "moving"
    return "failed" if row["outcome"] == "failed" else "paid"


def movements(bank: str, currency: str, day: date) -> tuple[int, int, list[tuple[Row, int]]]:
    """Opening and closing balance of a day with the transfers between them."""
    zone = TIMEZONES[currency]
    with transaction() as conn:
        rows = many(
            conn,
            """SELECT * FROM dev_transfers
                WHERE bank = %s AND currency = %s AND settles_at <= now() AND outcome <> 'failed'
                ORDER BY settles_at, reference""",
            [bank, currency],
        )
    entries: list[tuple[datetime, Row, int]] = []
    for row in rows:
        entries.append((row["settles_at"], row, -row["amount_minor"]))
        if row["returned_at"]:
            entries.append((row["returned_at"], row, row["amount_minor"]))
    opening = OPENING_BALANCE
    moved: list[tuple[Row, int]] = []
    for at, row, amount in sorted(entries, key=lambda entry: entry[0]):
        local = at.astimezone(zone).date()
        if local < day:
            opening += amount - (CHARGE if amount < 0 else 0)
        elif local == day:
            moved.append((row, amount))
    charges = CHARGE * sum(amount < 0 for _, amount in moved)
    return opening, opening + sum(amount for _, amount in moved) - charges, moved
