import base64
import binascii
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from ..core.errors import PayoutsError
from ..db.pool import transaction
from ..payouts import actions, repository
from . import present
from .deps import ApiDep, require_service

router = APIRouter(prefix="/payouts", dependencies=[Depends(require_service)])

Status = Literal["pending", "processing", "sent", "paid", "failed", "reversed", "held"]


class Action(BaseModel):
    reason: str | None = Field(default=None, max_length=200)
    by: str = Field(default="unknown", max_length=80)


def encode_cursor(at: datetime, payout_id: str) -> str:
    return base64.urlsafe_b64encode(f"{at.isoformat()}|{payout_id}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        at, payout_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        return datetime.fromisoformat(at), payout_id
    except (ValueError, binascii.Error) as error:
        raise PayoutsError("The cursor is not valid") from error


@router.get("")
def list_payouts(
    status: Status | None = None,
    currency: str | None = None,
    payee_id: str | None = None,
    business_date: date | None = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    with transaction() as conn:
        rows = repository.search(
            conn,
            status=status,
            currency=currency,
            payee_id=payee_id,
            business_date=business_date,
            text=q,
            before=decode_cursor(cursor) if cursor else None,
            limit=limit + 1,
        )
    page = rows[:limit]
    more = len(rows) > limit
    return {
        "data": [present.payout(p) for p in page],
        "page": {"next_cursor": encode_cursor(page[-1].created_at, page[-1].id) if more else None},
    }


@router.get("/{payout_id}")
def show(payout_id: str) -> dict[str, Any]:
    with transaction() as conn:
        payout = repository.get(conn, payout_id)
        return {
            "data": {
                **present.payout(payout),
                "lines": repository.lines(conn, payout_id),
                "attempts": repository.attempts(conn, payout_id),
                "activity": repository.activity(conn, payout_id),
            }
        }


@router.post("/{payout_id}/hold", status_code=202)
def hold(payout_id: str, body: Action) -> dict[str, Any]:
    return present.payout(actions.hold(payout_id, body.reason, body.by))


@router.post("/{payout_id}/release", status_code=202)
def release(payout_id: str, body: Action, api: ApiDep) -> dict[str, Any]:
    return present.payout(actions.release(payout_id, api, body.by))


@router.post("/{payout_id}/retry", status_code=202)
def retry(payout_id: str, body: Action, api: ApiDep) -> dict[str, Any]:
    return present.payout(actions.retry(payout_id, api, body.by))
