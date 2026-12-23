"""Brings in a day's bank statement. Re-importing keeps ignore decisions and notes."""

import logging
from datetime import date

from ..core.errors import Conflict
from ..core.ids import new_id
from ..db.pool import Row, many, must_one, transaction
from ..providers import registry
from ..providers.base import Statement
from .matcher import match_statement

log = logging.getLogger(__name__)


def import_day(provider: str, currency: str, day: date) -> Row:
    return save(provider, registry.get_provider(provider).statement(currency, day))


def save(provider: str, statement: Statement) -> Row:
    moved = sum(row.amount_minor for row in statement.rows)
    if statement.opening_minor + moved != statement.closing_minor:
        raise Conflict(
            f"The statement of {statement.day} does not add up: "
            f"{statement.opening_minor} and {moved} is not {statement.closing_minor}"
        )
    with transaction() as conn:
        ignored = many(
            conn,
            """SELECT reference, narration, amount_minor, note
                 FROM statement_rows
                WHERE statement_id IN (
                        SELECT id FROM statements
                         WHERE provider = %s AND currency = %s AND day = %s
                      )
                  AND status = 'ignored'""",
            [provider, statement.currency, statement.day],
        )
        conn.execute(
            "DELETE FROM statements WHERE provider = %s AND currency = %s AND day = %s",
            [provider, statement.currency, statement.day],
        )
        saved = must_one(
            conn,
            """INSERT INTO statements (id, provider, currency, day, opening_minor, closing_minor)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING *""",
            [
                new_id("stm"),
                provider,
                statement.currency,
                statement.day,
                statement.opening_minor,
                statement.closing_minor,
            ],
        )
        for position, row in enumerate(statement.rows, start=1):
            conn.execute(
                """INSERT INTO statement_rows
                     (id, statement_id, position, reference, narration, amount_minor)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                [
                    new_id("row"),
                    saved["id"],
                    position,
                    row.reference,
                    row.narration,
                    row.amount_minor,
                ],
            )
        counts = match_statement(conn, saved["id"], provider)
        for kept in ignored:
            conn.execute(
                """UPDATE statement_rows
                      SET status = 'ignored', note = %s
                    WHERE id = (
                            SELECT id
                              FROM statement_rows
                             WHERE statement_id = %s
                               AND reference IS NOT DISTINCT FROM %s
                               AND narration = %s
                               AND amount_minor = %s
                               AND status IN ('unmatched', 'amount_differs')
                             ORDER BY position
                             LIMIT 1
                          )""",
                [
                    kept["note"],
                    saved["id"],
                    kept["reference"],
                    kept["narration"],
                    kept["amount_minor"],
                ],
            )
    log.info("statement imported", extra={"provider": provider, "day": statement.day, **counts})
    return saved
