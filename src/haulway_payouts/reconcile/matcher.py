"""Finds the payout behind each line of a bank statement."""

import re
from collections import Counter

from ..db.pool import Conn, Row, many, one

REFERENCE = re.compile(r"\bHW[0-9A-Z]{14}A\d+\b")
CHARGES = re.compile(r"\b(charge|charges|fee|levy|stamp duty|vat on)\b", re.IGNORECASE)


def match_statement(conn: Conn, statement_id: str, provider: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    rows = many(
        conn,
        "SELECT * FROM statement_rows WHERE statement_id = %s ORDER BY position",
        [statement_id],
    )
    for row in rows:
        status, payout_id, note = match_row(conn, provider, row)
        conn.execute(
            "UPDATE statement_rows SET status = %s, payout_id = %s, note = %s WHERE id = %s",
            [status, payout_id, note, row["id"]],
        )
        counts[status] += 1
    return counts


def find_reference(row: Row) -> str | None:
    """Some banks drop the reference field and leave it in the narration."""
    if row["reference"]:
        return str(row["reference"]).strip().upper()
    found = REFERENCE.search(row["narration"].upper())
    return found.group(0) if found else None


def match_row(conn: Conn, provider: str, row: Row) -> tuple[str, str | None, str | None]:
    reference = find_reference(row)
    if reference is None:
        if row["amount_minor"] < 0 and CHARGES.search(row["narration"]):
            return "bank_charge", None, None
        return "unmatched", None, None
    attempt = one(
        conn,
        """SELECT a.payout_id, p.net_minor, p.status AS payout_status
             FROM attempts a JOIN payouts p ON p.id = a.payout_id
            WHERE a.provider = %s AND a.reference = %s""",
        [provider, reference],
    )
    if attempt is None:
        return "unmatched", None, "We never sent this reference"
    if row["amount_minor"] > 0:
        if row["amount_minor"] != attempt["net_minor"]:
            return "amount_differs", attempt["payout_id"], "Returned with a different amount"
        return "returned", attempt["payout_id"], None
    if -row["amount_minor"] != attempt["net_minor"]:
        return "amount_differs", attempt["payout_id"], "Paid with a different amount"
    return "matched", attempt["payout_id"], None
