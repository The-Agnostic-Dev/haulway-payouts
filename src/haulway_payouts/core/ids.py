import secrets
import time

ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def new_id(prefix: str) -> str:
    """Ids sort by creation time: ten characters of milliseconds, then randomness."""
    stamp = int(time.time() * 1000)
    head = ""
    for _ in range(10):
        stamp, digit = divmod(stamp, 32)
        head = ALPHABET[digit] + head
    tail = "".join(secrets.choice(ALPHABET) for _ in range(12))
    return f"{prefix}_{head}{tail}"


def bank_reference(payout_id: str, attempt: int) -> str:
    """What the bank prints on the statement. Banks cut references at 20 characters."""
    return f"HW{payout_id.split('_', 1)[1][-14:].upper()}A{attempt}"
