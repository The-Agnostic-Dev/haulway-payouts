"""Stand-in for Kudabridge."""

import json
from datetime import date
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ..core.config import settings
from ..core.signing import sign
from ..db.pool import Row
from . import bank

router = APIRouter(prefix="/_dev/kudabridge", include_in_schema=False)

STATUS = {
    "moving": "PROCESSING",
    "paid": "SUCCESSFUL",
    "failed": "FAILED",
    "returned": "REVERSED",
}
FAILURES = {
    "no_account": ("invalid_account", "Account not found"),
    "offline": ("bank_offline", "Destination bank unavailable"),
    "closed": ("account_blocked", "Returned by destination bank"),
}


def present(row: Row) -> dict[str, Any]:
    state = bank.state_of(row)
    code, reason = (
        FAILURES[row["reason"]]
        if state in ("failed", "returned") and row["reason"]
        else (None, None)
    )
    return {
        "id": row["bank_ref"],
        "reference": row["reference"],
        "status": STATUS[state],
        "amount": row["amount_minor"],
        "currency": row["currency"],
        "failureCode": code,
        "failureReason": reason,
    }


def problem(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


@router.post("/v3/transfers", status_code=201)
def create(body: dict[str, Any]) -> Any:
    to = body["destination"]
    if to["accountNumber"].endswith("0005"):
        return problem(503, "unavailable", "Try again later")
    if body["currency"] != "NGN":
        return problem(422, "unsupported_currency", "Only NGN")
    try:
        row = bank.accept(
            "kudabridge",
            body["reference"],
            body["amount"],
            body["currency"],
            to["accountNumber"],
            to["accountName"],
            body["narration"],
        )
    except bank.AlreadyThere:
        return problem(409, "duplicate_reference", "This reference was used before")
    if to["accountNumber"].endswith("0004"):
        return problem(504, "timeout", "Upstream timeout")
    return {"transfer": present(row)}


@router.get("/v3/transfers/{reference}")
def show(reference: str) -> Any:
    row = bank.find("kudabridge", reference)
    return {"transfer": present(row)} if row else problem(404, "not_found", "No such transfer")


@router.get("/v3/statements")
def statement(currency: str, date: date) -> dict[str, Any]:
    opening, closing, rows = bank.movements("kudabridge", currency, date)
    entries: list[dict[str, Any]] = []
    for row, amount in rows:
        entries.append(
            {
                "type": "CREDIT" if amount > 0 else "DEBIT",
                "amount": abs(amount),
                "reference": row["reference"],
                "narration": ("RVSL " if amount > 0 else "TRF ") + row["narration"],
            }
        )
        if amount < 0:
            entries.append(
                {"type": "DEBIT", "amount": bank.CHARGE, "narration": "NIP transfer charge"}
            )
    return {"openingBalance": opening, "closingBalance": closing, "entries": entries}


def callback(row: Row, event_id: str) -> tuple[bytes, dict[str, str]]:
    body = json.dumps({"id": event_id, "type": "transfer.updated", "data": present(row)}).encode()
    signature = sign(settings().kudabridge_webhook_secret, body, "sha512")
    return body, {"content-type": "application/json", "x-kudabridge-signature": signature}
