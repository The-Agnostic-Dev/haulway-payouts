"""Stand-in for Stanline."""

import csv
import io
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from ..core.config import settings
from ..core.money import from_major, to_major
from ..db.pool import Row
from ..providers.stanline import callback_hash
from . import bank

router = APIRouter(prefix="/_dev/stanline", include_in_schema=False)

STATE = {"moving": "SENT", "paid": "SETTLED", "failed": "REJECTED", "returned": "RETURNED"}
REJECTS = {
    "no_account": ("14", "INVALID ACCOUNT"),
    "offline": ("91", "ISSUER INOPERATIVE"),
    "closed": ("57", "CREDIT NOT PERMITTED"),
}


def present(row: Row) -> dict[str, str]:
    state = bank.state_of(row)
    code, text = (
        REJECTS[row["reason"]] if state in ("failed", "returned") and row["reason"] else ("", "")
    )
    return {
        "client_ref": row["reference"],
        "trace_no": row["bank_ref"],
        "state": STATE[state],
        "amount": to_major(row["amount_minor"]),
        "reject_code": code,
        "reject_text": text,
    }


@router.post("/api/payments/credit")
def credit(body: dict[str, Any]) -> Any:
    account = body["beneficiary_account"]
    if account.endswith("0005"):
        return {"response_code": "96", "response_text": "SYSTEM MALFUNCTION"}
    try:
        row = bank.accept(
            "stanline",
            body["client_ref"],
            from_major(body["amount"]),
            body["ccy"],
            account,
            body["beneficiary_name"],
            body["remarks"],
        )
    except bank.AlreadyThere:
        return {"response_code": "26", "response_text": "DUPLICATE REFERENCE"}
    if account.endswith("0004"):
        return JSONResponse({"response_text": "TIMEOUT"}, status_code=504)
    return {"response_code": "00", "response_text": "APPROVED", "trace_no": row["bank_ref"]}


@router.get("/api/payments/status")
def status(client_ref: str) -> Any:
    row = bank.find("stanline", client_ref)
    return present(row) if row else JSONResponse({"response_code": "25"}, status_code=404)


@router.get("/api/statements.csv")
def statement(ccy: str, day: str) -> Response:
    opening, closing, rows = bank.movements(
        "stanline", ccy, datetime.strptime(day, "%d%m%Y").date()
    )
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["OPENING", to_major(opening)])
    writer.writerow(["TRACE", "CLIENT REF", "REMARKS", "DEBIT", "CREDIT"])
    for row, amount in rows:
        # Like the real one: the reference column is only filled for money going out.
        if amount < 0:
            writer.writerow(
                [row["bank_ref"], row["reference"], row["narration"], to_major(-amount), ""]
            )
            writer.writerow([row["bank_ref"], "", "TRANSFER CHARGES", to_major(bank.CHARGE), ""])
        else:
            writer.writerow([row["bank_ref"], "", f"RTN {row['reference']}", "", to_major(amount)])
    writer.writerow(["CLOSING", to_major(closing)])
    return PlainTextResponse(out.getvalue(), media_type="text/csv")


def callback(row: Row, event_id: str) -> tuple[bytes, dict[str, str]]:
    fields = {"event_ref": event_id, **present(row)}
    fields["hash"] = callback_hash(settings().stanline_secret, fields)
    return urlencode(fields).encode(), {"content-type": "application/x-www-form-urlencoded"}
