from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from ..reports import overview
from .batches import Currency
from .deps import require_service

router = APIRouter(prefix="/reports", dependencies=[Depends(require_service)])

Days = Annotated[int, Query(ge=1, le=120)]


@router.get("/overview")
def show_overview() -> dict[str, Any]:
    return {"data": overview.overview()}


@router.get("/daily")
def show_daily(currency: Currency, days: Days = 30) -> dict[str, Any]:
    return {"data": overview.daily_totals(currency, days)}


@router.get("/providers")
def show_providers(days: Days = 30) -> dict[str, Any]:
    return {"data": overview.success_rates(days)}
