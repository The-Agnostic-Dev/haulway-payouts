"""Hands payouts to a bank provider.

The attempt is saved before the call, in its own transaction. If the call or this process dies
halfway, the checker finds the attempt and asks the provider what became of it.
"""

import logging
from datetime import timedelta

from ..batches import holds
from ..core.clock import local_day, utcnow
from ..core.config import settings
from ..core.ids import bank_reference
from ..db.pool import many, transaction
from ..providers import registry
from ..providers.base import ProviderUnavailable, TransferRefused, TransferRequest
from . import apply, repository, states
from .models import Payout
from .transition import move

log = logging.getLogger(__name__)


def send_due(limit: int) -> int:
    with transaction() as conn:
        rows = many(
            conn,
            """SELECT p.id FROM payouts p JOIN batches b ON b.id = p.batch_id
                WHERE p.status = 'pending' AND b.status IN ('ready', 'sending')
                  AND (p.next_check_at IS NULL OR p.next_check_at <= now())
                  AND NOT EXISTS (
                      SELECT FROM payee_holds h
                      WHERE h.payee_type = p.payee_type AND h.payee_id = p.payee_id
                        AND h.lifted_at IS NULL
                  )
                ORDER BY p.created_at, p.id LIMIT %s""",
            [limit],
        )
    for row in rows:
        send(row["id"])
    return len(rows)


def send(payout_id: str) -> None:
    started = _start(payout_id)
    if started is None:
        return
    payout, request, provider_name = started
    provider = registry.get_provider(provider_name)
    try:
        transfer = provider.send(request)
    except TransferRefused as refusal:
        with transaction() as conn:
            current = repository.lock(conn, payout.id)
            apply.failed(conn, current, provider_name, request.reference, refusal.code)
        return
    except ProviderUnavailable as error:
        log.warning("no clear answer", extra={"payout": payout.id, "reason": str(error)})
        return
    with transaction() as conn:
        apply.apply_transfer(conn, provider_name, transfer)


def _start(payout_id: str) -> tuple[Payout, TransferRequest, str] | None:
    config = settings()
    with transaction() as conn:
        payout = repository.lock(conn, payout_id)
        if payout.status != states.PENDING:
            return None
        if holds.standing_hold(conn, payout.payee_type, payout.payee_id):
            return None
        if not payout.has_account:
            move(conn, payout, states.HELD, hold_reason="No verified bank account")
            return None
        number = payout.attempts + 1
        provider = registry.route(payout.currency, number, payout.failure_code)
        payout = move(
            conn,
            payout,
            states.PROCESSING,
            attempts=number,
            provider=provider,
            provider_ref=None,
            next_check_at=utcnow() + timedelta(seconds=config.first_check_after_seconds),
        )
        reference = bank_reference(payout.id, number)
        repository.start_attempt(conn, payout, provider, reference)
        conn.execute(
            "UPDATE batches SET status = 'sending' WHERE id = %s AND status = 'ready'",
            [payout.batch_id],
        )
    return (
        payout,
        TransferRequest(
            reference=reference,
            amount_minor=payout.net_minor,
            currency=payout.currency,
            bank_code=payout.bank_code or "",
            account_number=payout.account_number or "",
            account_name=payout.account_name or "",
            narration=f"Haulway {local_day(payout.currency):%d %b} {payout.payee_name}",
        ),
        provider,
    )
