"""Asks the provider about transfers we have not heard of for a while."""

import logging
from datetime import timedelta

from ..core.clock import utcnow
from ..core.config import settings
from ..core.retry import next_try
from ..db.pool import many, transaction
from ..providers import registry
from ..providers.base import ProviderUnavailable, TransferState
from . import apply, repository, states
from .transition import move

log = logging.getLogger(__name__)


def check_due(limit: int) -> int:
    with transaction() as conn:
        rows = many(
            conn,
            """SELECT id FROM payouts WHERE status IN ('processing', 'sent')
                  AND next_check_at <= now() ORDER BY next_check_at LIMIT %s""",
            [limit],
        )
    for row in rows:
        check(row["id"])
    return len(rows)


def check(payout_id: str) -> None:
    with transaction() as conn:
        payout = repository.get(conn, payout_id)
        attempt = repository.last_attempt(conn, payout_id)
    if attempt is None or payout.status not in (states.PROCESSING, states.SENT):
        return
    try:
        transfer = registry.get_provider(attempt["provider"]).find(attempt["reference"])
    except ProviderUnavailable as error:
        log.warning("look-up failed", extra={"payout": payout_id, "reason": str(error)})
        _look_again(payout_id)
        return
    if transfer is None:
        _never_arrived(payout_id, attempt["reference"])
        return
    with transaction() as conn:
        apply.apply_transfer(conn, attempt["provider"], transfer)
    if transfer.state is TransferState.ACCEPTED:
        _look_again(payout_id)


def _look_again(payout_id: str) -> None:
    config = settings()
    with transaction() as conn:
        payout = repository.lock(conn, payout_id)
        if payout.status not in (states.PROCESSING, states.SENT):
            return
        now = utcnow()
        attempt = repository.last_attempt(conn, payout_id)
        started = attempt["created_at"] if attempt else payout.updated_at
        waited = now - started
        if waited > timedelta(hours=config.give_up_checking_after_hours):
            repository.update(conn, payout_id, next_check_at=None)
            repository.note(conn, payout_id, "system", "needs_a_person", "No answer from the bank")
            log.error("no final answer from the bank", extra={"payout": payout_id})
            return
        # Wait as long as we have waited already: 1, 2, 4, 8 minutes, up to an hour.
        looks = max(1, int(waited.total_seconds() // config.first_check_after_seconds))
        repository.update(
            conn,
            payout_id,
            next_check_at=next_try(now, looks.bit_length(), first=config.first_check_after_seconds),
        )


def _never_arrived(payout_id: str, reference: str) -> None:
    """The provider does not know our reference, so no money moved and a new attempt is safe."""
    with transaction() as conn:
        payout = repository.lock(conn, payout_id)
        if payout.status != states.PROCESSING:
            log.error("the bank lost a transfer", extra={"payout": payout_id})
            return
        repository.finish_attempt(
            conn, reference, "failed", error_code="provider_unavailable", error="Not received"
        )
        if payout.attempts >= settings().max_attempts:
            move(
                conn,
                payout,
                states.FAILED,
                failure_code="provider_unavailable",
                failure_reason="The bank was not reachable.",
                next_check_at=None,
            )
            return
        move(
            conn,
            payout,
            states.PENDING,
            detail="The transfer never reached the bank",
            failure_code="provider_unavailable",
            next_check_at=None,
        )
