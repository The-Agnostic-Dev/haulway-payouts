from datetime import date
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..reconcile import importer, report
from .batches import Currency
from .deps import require_service

router = APIRouter(prefix="/statements", dependencies=[Depends(require_service)])


class Import(BaseModel):
    provider: str
    currency: Currency
    day: date


class Ignore(BaseModel):
    note: str = Field(min_length=3, max_length=200)


@router.post("/import", status_code=201)
def import_statement(body: Import) -> dict[str, Any]:
    importer.import_day(body.provider, body.currency, body.day)
    return {"data": report.day_report(body.provider, body.currency, body.day).as_dict()}


@router.get("/report")
def show_report(provider: str, currency: Currency, day: date) -> dict[str, Any]:
    return {"data": report.day_report(provider, currency, day).as_dict()}


@router.get("/open-rows")
def list_open_rows() -> dict[str, Any]:
    return {"data": report.open_rows()}


@router.post("/rows/{row_id}/ignore")
def ignore(row_id: str, body: Ignore) -> dict[str, Any]:
    return {"data": report.ignore_row(row_id, body.note)}
