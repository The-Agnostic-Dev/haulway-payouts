"""Buttons for the finance team. They press them in haulway-web, which calls us through the API."""

from ..core.errors import Conflict
from ..db.pool import Conn, transaction
from ..upstream.client import Api
from . import repository, states
from .models import Payout
from .outbox import waiting_for
from .transition import move


def hold(payout_id: str, reason: str | None, by: str) -> Payout:
    with transaction() as conn:
        payout = repository.lock(conn, payout_id)
        return move(
            conn,
            payout,
            states.HELD,
            actor=by,
            detail=reason,
            hold_reason=reason or "Held by finance",
        )


def _reopen_batch(conn: Conn, payout: Payout) -> None:
    """The batch may be done by now, and the sender skips those."""
    conn.execute(
        "UPDATE batches SET status = 'sending', finished_at = NULL WHERE id = %s", [payout.batch_id]
    )


def release(payout_id: str, api: Api, by: str) -> Payout:
    """Looks the bank account up again, because a missing account is the usual reason for a hold."""
    with transaction() as conn:
        payout = repository.get(conn, payout_id)
    states.check(payout.status, states.PENDING)
    account = api.payee(payout.payee_type, payout.payee_id, payout.currency).bank_account
    if account is None or not account.verified:
        raise Conflict("There is no verified bank account to pay to")
    with transaction() as conn:
        payout = repository.lock(conn, payout_id)
        _reopen_batch(conn, payout)
        return move(
            conn,
            payout,
            states.PENDING,
            actor=by,
            hold_reason=None,
            next_check_at=None,
            bank_code=account.bank_code,
            bank_name=account.bank_name,
            account_number=account.account_number,
            account_name=account.account_name,
        )


def retry(payout_id: str, api: Api, by: str) -> Payout:
    """Sends a failed payout again. The API gave its lines back, so they are claimed once more."""
    with transaction() as conn:
        payout = repository.get(conn, payout_id)
        line_ids = [line["line_id"] for line in repository.lines(conn, payout_id)]
    if payout.status != states.FAILED:
        raise Conflict(f"Only a failed payout can be sent again, this one is {payout.status}")
    if waiting_for(payout_id):
        raise Conflict("The failure is still being recorded, try again in a minute")
    account = api.payee(payout.payee_type, payout.payee_id, payout.currency).bank_account
    if account is None or not account.verified:
        raise Conflict("There is no verified bank account to pay to")
    api.claim(payout_id, line_ids)
    with transaction() as conn:
        payout = repository.lock(conn, payout_id)
        _reopen_batch(conn, payout)
        return move(
            conn,
            payout,
            states.PENDING,
            actor=by,
            failure_code=None,
            failure_reason=None,
            next_check_at=None,
            bank_code=account.bank_code,
            bank_name=account.bank_name,
            account_number=account.account_number,
            account_name=account.account_name,
        )
