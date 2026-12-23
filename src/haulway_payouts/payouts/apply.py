"""What to do with news about a transfer. Webhooks and our own look-ups both end here."""

import logging
from datetime import timedelta

from ..core.clock import utcnow
from ..core.config import settings
from ..core.retry import next_try
from ..db.pool import Conn, one
from ..providers.base import Transfer, TransferState
from ..providers.reasons import explain
from . import repository, states
from .models import Payout
from .transition import move

log = logging.getLogger(__name__)


def apply_transfer(conn: Conn, provider: str, transfer: Transfer) -> Payout | None:
    attempt = one(
        conn,
        "SELECT * FROM attempts WHERE provider = %s AND reference = %s",
        [provider, transfer.reference],
    )
    if attempt is None:
        log.warning("news about an unknown transfer", extra={"reference": transfer.reference})
        return None
    payout = repository.lock(conn, attempt["payout_id"])
    if attempt["number"] < payout.attempts:
        log.info(
            "news about an older attempt",
            extra={
                "reference": transfer.reference,
                "payout": payout.id,
                "attempt": attempt["number"],
            },
        )
        return payout
    match transfer.state:
        case TransferState.ACCEPTED:
            return _accepted(conn, payout, provider, transfer)
        case TransferState.PAID:
            return _paid(conn, payout, provider, transfer)
        case TransferState.FAILED:
            return failed(conn, payout, provider, transfer.reference, transfer.error_code)
        case TransferState.REVERSED:
            return _reversed(conn, payout, provider, transfer)


def _accepted(conn: Conn, payout: Payout, provider: str, transfer: Transfer) -> Payout:
    if payout.status != states.PROCESSING:
        return payout
    repository.finish_attempt(
        conn, transfer.reference, "accepted", provider_ref=transfer.provider_ref
    )
    now = utcnow()
    return move(
        conn,
        payout,
        states.SENT,
        provider=provider,
        provider_ref=transfer.provider_ref,
        sent_at=now,
        next_check_at=now + timedelta(seconds=settings().first_check_after_seconds),
    )


def _paid(conn: Conn, payout: Payout, provider: str, transfer: Transfer) -> Payout:
    if payout.status not in (states.PROCESSING, states.SENT):
        return payout
    repository.finish_attempt(conn, transfer.reference, "paid", provider_ref=transfer.provider_ref)
    now = utcnow()
    return move(
        conn,
        payout,
        states.PAID,
        provider=provider,
        provider_ref=transfer.provider_ref,
        sent_at=payout.sent_at or now,
        paid_at=now,
        next_check_at=None,
        failure_code=None,
        failure_reason=None,
    )


def failed(conn: Conn, payout: Payout, provider: str, reference: str, code: str | None) -> Payout:
    """Tries again when the reason is likely to go away, and gives up otherwise."""
    if payout.status not in (states.PROCESSING, states.SENT):
        return payout
    config = settings()
    reason = explain(provider, code, payout.currency)
    repository.finish_attempt(conn, reference, "failed", error_code=code, error=reason.text)
    if reason.can_retry and payout.attempts < config.max_attempts:
        return move(
            conn,
            payout,
            states.PENDING,
            detail=reason.text,
            failure_code=code,
            failure_reason=None,
            next_check_at=next_try(utcnow(), payout.attempts, first=900, cap=14_400),
        )
    return move(
        conn,
        payout,
        states.FAILED,
        detail=reason.text,
        failure_code=code,
        failure_reason=reason.text,
        next_check_at=None,
    )


def _reversed(conn: Conn, payout: Payout, provider: str, transfer: Transfer) -> Payout:
    if payout.status not in (states.SENT, states.PAID):
        return payout
    repository.finish_attempt(
        conn, transfer.reference, "reversed", error_code=transfer.error_code, error=transfer.error
    )
    return move(
        conn,
        payout,
        states.REVERSED,
        detail=transfer.error,
        failure_code=transfer.error_code,
        failure_reason=transfer.error or "The receiving bank sent the money back.",
        next_check_at=None,
    )
