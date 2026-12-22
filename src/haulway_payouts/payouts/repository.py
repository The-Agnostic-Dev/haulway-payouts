from datetime import date, datetime
from typing import Any

from psycopg import sql

from ..core.errors import NotFound
from ..core.ids import new_id
from ..db.pool import Conn, Row, many, must_one, one
from .models import Payout


def get(conn: Conn, payout_id: str) -> Payout:
    row = one(conn, "SELECT * FROM payouts WHERE id = %s", [payout_id])
    if row is None:
        raise NotFound("That payout does not exist")
    return Payout.of(row)


def lock(conn: Conn, payout_id: str) -> Payout:
    row = one(conn, "SELECT * FROM payouts WHERE id = %s FOR UPDATE", [payout_id])
    if row is None:
        raise NotFound("That payout does not exist")
    return Payout.of(row)


def update(conn: Conn, payout_id: str, **values: Any) -> Payout:
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(name), sql.Placeholder()) for name in values
    )
    statement = sql.SQL(
        "UPDATE payouts SET {}, updated_at = now() WHERE id = %s RETURNING *"
    ).format(assignments)
    row = conn.execute(statement, [*values.values(), payout_id]).fetchone()
    if row is None:
        raise NotFound("That payout does not exist")
    return Payout.of(row)


def lines(conn: Conn, payout_id: str) -> list[Row]:
    return many(
        conn,
        """SELECT line_id, order_id, kind, amount_minor FROM payout_lines
            WHERE payout_id = %s ORDER BY line_id""",
        [payout_id],
    )


def attempts(conn: Conn, payout_id: str) -> list[Row]:
    return many(conn, "SELECT * FROM attempts WHERE payout_id = %s ORDER BY number", [payout_id])


def note(
    conn: Conn, payout_id: str | None, actor: str, action: str, detail: str | None = None
) -> None:
    conn.execute(
        "INSERT INTO activity (payout_id, actor, action, detail) VALUES (%s, %s, %s, %s)",
        [payout_id, actor, action, detail],
    )


def activity(conn: Conn, payout_id: str) -> list[Row]:
    return many(
        conn,
        """SELECT actor, action, detail, created_at FROM activity
            WHERE payout_id = %s ORDER BY id""",
        [payout_id],
    )


def start_attempt(conn: Conn, payout: Payout, provider: str, reference: str) -> Row:
    return must_one(
        conn,
        """INSERT INTO attempts (id, payout_id, number, provider, reference)
           VALUES (%s, %s, %s, %s, %s) RETURNING *""",
        [new_id("att"), payout.id, payout.attempts, provider, reference],
    )


def last_attempt(conn: Conn, payout_id: str) -> Row | None:
    return one(
        conn,
        "SELECT * FROM attempts WHERE payout_id = %s ORDER BY number DESC LIMIT 1",
        [payout_id],
    )


def finish_attempt(
    conn: Conn,
    reference: str,
    status: str,
    *,
    provider_ref: str | None = None,
    error_code: str | None = None,
    error: str | None = None,
) -> None:
    conn.execute(
        """UPDATE attempts SET status = %s, provider_ref = COALESCE(%s, provider_ref),
                  error_code = %s, error = %s, updated_at = now() WHERE reference = %s""",
        [status, provider_ref, error_code, error, reference],
    )


def search(
    conn: Conn,
    *,
    status: str | None = None,
    currency: str | None = None,
    payee_id: str | None = None,
    business_date: date | None = None,
    text: str | None = None,
    before: tuple[datetime, str] | None = None,
    limit: int = 50,
) -> list[Payout]:
    where = ["TRUE"]
    params: list[Any] = []
    for column, value in (
        ("status", status),
        ("currency", currency),
        ("payee_id", payee_id),
        ("business_date", business_date),
    ):
        if value is not None:
            where.append(f"{column} = %s")
            params.append(value)
    if text:
        where.append("(payee_name ILIKE %s OR id = %s OR account_number = %s)")
        params += [f"%{text}%", text, text]
    if before:
        where.append("(created_at, id) < (%s, %s)")
        params += before
    query = f"""SELECT * FROM payouts WHERE {" AND ".join(where)}
                 ORDER BY created_at DESC, id DESC LIMIT %s"""
    return [Payout.of(r) for r in conn.execute(query.encode(), [*params, limit]).fetchall()]
