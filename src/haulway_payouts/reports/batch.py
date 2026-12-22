from collections import defaultdict
from datetime import date
from typing import Any

from ..core.errors import NotFound
from ..core.money import add_up, to_major
from ..db.pool import Row, many, one, transaction
from .csvfile import to_csv


def batch_summary(batch_id: str) -> dict[str, Any]:
    batch, payouts = _load(batch_id)
    by_status: dict[str, list[Row]] = defaultdict(list)
    for payout in payouts:
        by_status[payout["status"]].append(payout)
    totals = add_up((p["gross_minor"], p["fee_minor"], p["net_minor"]) for p in payouts)
    return {
        **batch,
        "payouts": totals.count,
        "gross_minor": totals.gross,
        "fee_minor": totals.fee,
        "net_minor": totals.net,
        "by_status": {
            status: {"count": len(rows), "net_minor": sum(r["net_minor"] for r in rows)}
            for status, rows in sorted(by_status.items())
        },
    }


def batch_csv(batch_id: str) -> tuple[str, str]:
    batch, payouts = _load(batch_id)
    return f"payouts-{batch['currency']}-{batch['business_date']}.csv", _csv(payouts)


def payouts_csv(currency: str, day: date) -> tuple[str, str]:
    with transaction() as conn:
        batch = one(
            conn,
            "SELECT * FROM batches WHERE currency = %s AND business_date = %s",
            [currency, day],
        )
        if batch is None:
            raise NotFound("There is no batch for that day and currency")
        payouts = many(
            conn,
            "SELECT * FROM payouts WHERE batch_id = %s ORDER BY payee_name, id",
            [batch["id"]],
        )
    return f"payouts_{day}_{currency}.csv", _csv(payouts)


def _csv(payouts: list[Row]) -> str:
    return to_csv(
        ["Payout", "Payee", "Type", "Bank", "Account", "Gross", "Fee", "Net", "Status", "Reason"],
        (
            [
                p["id"],
                p["payee_name"],
                p["payee_type"],
                p["bank_name"],
                p["account_number"],
                to_major(p["gross_minor"]),
                to_major(p["fee_minor"]),
                to_major(p["net_minor"]),
                p["status"],
                p["failure_reason"] or p["hold_reason"],
            ]
            for p in payouts
        ),
    )


def _load(batch_id: str) -> tuple[Row, list[Row]]:
    with transaction() as conn:
        batch = one(conn, "SELECT * FROM batches WHERE id = %s", [batch_id])
        if batch is None:
            raise NotFound("That batch does not exist")
        payouts = many(
            conn, "SELECT * FROM payouts WHERE batch_id = %s ORDER BY payee_name, id", [batch_id]
        )
    return batch, payouts
