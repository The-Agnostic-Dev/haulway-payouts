from ..core.errors import Conflict

PENDING = "pending"
PROCESSING = "processing"
SENT = "sent"
PAID = "paid"
FAILED = "failed"
REVERSED = "reversed"
HELD = "held"

TRANSITIONS: dict[str, set[str]] = {
    PENDING: {PROCESSING, HELD, FAILED},
    HELD: {PENDING, FAILED},
    PROCESSING: {SENT, PENDING, FAILED, PAID},
    SENT: {PAID, FAILED, PENDING, REVERSED},
    PAID: {REVERSED},
    FAILED: {PENDING},
    REVERSED: {PENDING},
}
FINAL = {PAID, FAILED, REVERSED}


def check(before: str, after: str) -> None:
    if after not in TRANSITIONS[before]:
        raise Conflict(f"A payout that is {before} cannot become {after}")
