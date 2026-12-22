from typing import Any

from ..payouts.models import Payout


def payout(p: Payout) -> dict[str, Any]:
    return {
        "id": p.id,
        "batch_id": p.batch_id,
        "payee": {"type": p.payee_type, "id": p.payee_id, "name": p.payee_name},
        "currency": p.currency,
        "gross_minor": p.gross_minor,
        "fee_minor": p.fee_minor,
        "net_minor": p.net_minor,
        "status": p.status,
        "bank_name": p.bank_name,
        "account_last4": p.last4,
        "provider": p.provider,
        "provider_ref": p.provider_ref,
        "attempts": p.attempts,
        "hold_reason": p.hold_reason,
        "failure_reason": p.failure_reason,
        "business_date": p.business_date,
        "created_at": p.created_at,
        "sent_at": p.sent_at,
        "paid_at": p.paid_at,
    }
