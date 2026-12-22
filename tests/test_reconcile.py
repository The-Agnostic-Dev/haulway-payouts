from datetime import date

from haulway_payouts.db.pool import many, transaction
from haulway_payouts.providers.base import Statement, StatementRow
from haulway_payouts.reconcile.importer import save
from haulway_payouts.reconcile.report import ignore_row, open_rows


def _rows(statement_id: str):
    with transaction() as conn:
        return many(
            conn,
            "SELECT * FROM statement_rows WHERE statement_id = %s ORDER BY position",
            [statement_id],
        )


def _statement(rows: list[StatementRow], closing_minor: int) -> Statement:
    return Statement(
        currency="NGN",
        day=date(2024, 1, 1),
        opening_minor=10_000,
        closing_minor=closing_minor,
        rows=rows,
    )


def test_reimport_keeps_ignored_status_and_note(clean: None) -> None:
    statement = _statement(
        [
            StatementRow(None, "Alice transfer", -1_000),
            StatementRow(None, "Bob transfer", -500),
        ],
        8_500,
    )
    saved = save("access", statement)
    alice = next(row for row in _rows(saved["id"]) if row["narration"] == "Alice transfer")
    ignore_row(alice["id"], "not ours")

    saved_again = save("access", statement)
    rows = _rows(saved_again["id"])
    alice = next(row for row in rows if row["narration"] == "Alice transfer")
    bob = next(row for row in rows if row["narration"] == "Bob transfer")

    assert alice["status"] == "ignored"
    assert alice["note"] == "not ours"
    assert bob["status"] == "unmatched"


def test_corrected_statement_keeps_ignored_status_and_note(clean: None) -> None:
    original = _statement(
        [
            StatementRow(None, "Alice transfer", -1_000),
            StatementRow(None, "Bob transfer", -500),
        ],
        8_500,
    )
    saved = save("access", original)
    alice = next(row for row in _rows(saved["id"]) if row["narration"] == "Alice transfer")
    ignore_row(alice["id"], "not ours")

    corrected = _statement(
        [
            StatementRow(None, "Alice transfer", -1_000),
            StatementRow(None, "Bob transfer", -1_500),
            StatementRow(None, "Carol transfer", -500),
        ],
        7_000,
    )
    saved_corrected = save("access", corrected)
    alice = next(
        row for row in _rows(saved_corrected["id"]) if row["narration"] == "Alice transfer"
    )

    assert alice["status"] == "ignored"
    assert alice["note"] == "not ours"
    assert all(row["id"] != alice["id"] for row in open_rows())
