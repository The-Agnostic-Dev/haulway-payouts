"""Compares a day at the bank with our own books."""

from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from ..core.clock import TIMEZONES
from ..core.errors import Conflict, NotFound
from ..db.pool import Conn, Row, many, one, transaction


@dataclass(frozen=True)
class DayReport:
    provider: str
    currency: str
    day: date
    opening_minor: int
    closing_minor: int
    paid_minor: int
    returned_minor: int
    charges_minor: int
    unexplained_minor: int
    open_rows: int
    missing: list[dict[str, Any]]

    @property
    def is_clean(self) -> bool:
        return self.open_rows == 0 and not self.missing

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "is_clean": self.is_clean}


def day_report(provider: str, currency: str, day: date) -> DayReport:
    with transaction() as conn:
        statement = one(
            conn,
            "SELECT * FROM statements WHERE provider = %s AND currency = %s AND day = %s",
            [provider, currency, day],
        )
        if statement is None:
            raise NotFound("There is no statement for that day")
        rows = many(conn, "SELECT * FROM statement_rows WHERE statement_id = %s", [statement["id"]])
        missing = _paid_but_not_on_statement(conn, provider, currency, day)

    def total(*statuses: str) -> int:
        return sum(r["amount_minor"] for r in rows if r["status"] in statuses)

    return DayReport(
        provider=provider,
        currency=currency,
        day=day,
        opening_minor=statement["opening_minor"],
        closing_minor=statement["closing_minor"],
        paid_minor=-total("matched"),
        returned_minor=total("returned"),
        charges_minor=-total("bank_charge"),
        unexplained_minor=total("unmatched", "amount_differs"),
        open_rows=sum(r["status"] in ("unmatched", "amount_differs") for r in rows),
        missing=missing,
    )


def _paid_but_not_on_statement(
    conn: Conn, provider: str, currency: str, day: date
) -> list[dict[str, Any]]:
    return many(
        conn,
        """SELECT p.id, p.payee_name, p.net_minor, p.paid_at FROM payouts p
            WHERE p.status = 'paid' AND p.provider = %s AND p.currency = %s
              AND (p.paid_at AT TIME ZONE %s)::date = %s
              AND NOT EXISTS (SELECT 1 FROM statement_rows r WHERE r.payout_id = p.id
                                 AND r.amount_minor < 0)
            ORDER BY p.paid_at""",
        [provider, currency, TIMEZONES[currency].key, day],
    )


def open_rows(limit: int = 200) -> list[Row]:
    with transaction() as conn:
        return many(
            conn,
            """SELECT r.*, s.provider, s.currency, s.day FROM statement_rows r
                 JOIN statements s ON s.id = r.statement_id
                WHERE r.status IN ('unmatched', 'amount_differs')
                ORDER BY s.day, r.position LIMIT %s""",
            [limit],
        )


def ignore_row(row_id: str, note: str) -> Row:
    with transaction() as conn:
        row = one(conn, "SELECT * FROM statement_rows WHERE id = %s FOR UPDATE", [row_id])
        if row is None:
            raise NotFound("That statement line does not exist")
        if row["status"] not in ("unmatched", "amount_differs"):
            raise Conflict(f"That line is {row['status']}")
        updated = one(
            conn,
            "UPDATE statement_rows SET status = 'ignored', note = %s WHERE id = %s RETURNING *",
            [note, row_id],
        )
        assert updated is not None
        return updated
