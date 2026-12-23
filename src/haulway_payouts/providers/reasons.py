"""What a refusal means for us and for the person who waits for the money."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Reason:
    text: str
    can_retry: bool


UNKNOWN = Reason("The bank refused the transfer.", can_retry=False)

REASONS: dict[tuple[str, str], Reason] = {
    ("kudabridge", "invalid_account"): Reason("The account number does not exist.", False),
    ("kudabridge", "name_mismatch"): Reason("The account name does not match.", False),
    ("kudabridge", "account_blocked"): Reason("The account cannot receive money.", False),
    ("kudabridge", "bank_offline"): Reason("The bank was not reachable.", True),
    ("kudabridge", "limit_exceeded"): Reason("The account has reached its limit for today.", True),
    ("kudabridge", "insufficient_balance"): Reason("Our transfer account needs a top-up.", True),
    ("stanline", "14"): Reason("The account number does not exist.", False),
    ("stanline", "57"): Reason("The account cannot receive money.", False),
    ("stanline", "61"): Reason("The account has reached its limit for today.", True),
    ("stanline", "51"): Reason("Our transfer account needs a top-up.", True),
    ("stanline", "91"): Reason("The bank was not reachable.", False),
}


def explain(provider: str, code: str | None, currency: str | None = None) -> Reason:
    reason = REASONS.get((provider, code or ""), UNKNOWN)
    if provider == "stanline" and code == "91" and currency in ("GHS", "KES"):
        return Reason(reason.text, True)
    return reason
