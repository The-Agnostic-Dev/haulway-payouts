from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from ..batches import builder, calendar, holds
from ..core.errors import Conflict
from ..db.pool import many, transaction
from ..reports import batch as report
from .deps import ApiDep, require_finance, require_service

router = APIRouter(dependencies=[Depends(require_service)])

Currency = Literal["NGN", "GHS", "KES"]


class Build(BaseModel):
    currency: Currency
    day: date


class NewHold(BaseModel):
    payee_type: Literal["merchant", "rider"]
    payee_id: str
    reason: str = Field(min_length=3, max_length=200)
    by: str | None = None


@router.get("/batches")
def list_batches(currency: Currency | None = None, limit: int = 30) -> dict[str, Any]:
    with transaction() as conn:
        rows = many(
            conn,
            """SELECT b.*, count(p.id)::int AS payouts,
                      COALESCE(sum(p.net_minor), 0)::bigint AS net_minor
                 FROM batches b LEFT JOIN payouts p ON p.batch_id = b.id
                WHERE %s::text IS NULL OR b.currency = %s
                GROUP BY b.id ORDER BY b.business_date DESC, b.currency LIMIT %s""",
            [currency, currency, min(limit, 200)],
        )
    return {"data": rows}


@router.post("/batches", status_code=201)
def build(body: Build, api: ApiDep) -> dict[str, Any]:
    """Usually the scheduler does this. By hand it helps after a long outage."""
    if not calendar.pays_on(body.currency, body.day):
        raise Conflict(f"{body.day} is not a working day for {body.currency}")
    batch = builder.build(api, body.currency, body.day)
    return {"data": report.batch_summary(batch["id"])}


@router.get("/batches/payouts.csv", dependencies=[Depends(require_finance)])
def download_payouts(currency: Currency, day: date) -> Response:
    name, text = report.payouts_csv(currency, day)
    return Response(
        text,
        media_type="text/csv; charset=utf-8",
        headers={"content-disposition": f'attachment; filename="{name}"'},
    )


@router.get("/batches/{batch_id}")
def show(batch_id: str) -> dict[str, Any]:
    return {"data": report.batch_summary(batch_id)}


@router.get("/batches/{batch_id}/payouts.csv")
def download(batch_id: str) -> Response:
    name, text = report.batch_csv(batch_id)
    return Response(
        text,
        media_type="text/csv; charset=utf-8",
        headers={"content-disposition": f'attachment; filename="{name}"'},
    )


@router.get("/holds")
def list_holds() -> dict[str, Any]:
    return {"data": holds.open_holds()}


@router.post("/holds", status_code=201)
def add_hold(body: NewHold) -> dict[str, Any]:
    return {"data": holds.put_on_hold(body.payee_type, body.payee_id, body.reason, body.by)}


@router.delete("/holds/{hold_id}")
def lift_hold(hold_id: str) -> dict[str, Any]:
    return {"data": holds.lift(hold_id)}
