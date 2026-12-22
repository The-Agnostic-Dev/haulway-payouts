from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from ..upstream.models import SettlementLine
from .fees import minimum, payout_fee

PayeeKey = tuple[str, str]


@dataclass
class Draft:
    payee_type: str
    payee_id: str
    currency: str
    lines: list[SettlementLine] = field(default_factory=list)

    @property
    def gross_minor(self) -> int:
        return sum(line.amount_minor for line in self.lines)

    @property
    def fee_minor(self) -> int:
        return payout_fee(self.payee_type, self.currency, self.gross_minor)

    @property
    def net_minor(self) -> int:
        return self.gross_minor - self.fee_minor

    @property
    def worth_paying(self) -> bool:
        """Small amounts wait. So does a negative balance, for example after a clawback."""
        return self.gross_minor >= minimum(self.payee_type, self.currency)


def group(lines: Iterable[SettlementLine], currency: str) -> list[Draft]:
    drafts: dict[PayeeKey, Draft] = {}
    seen: dict[PayeeKey, set[str]] = defaultdict(set)
    for line in lines:
        key = (line.payee_type, line.payee_id)
        if line.id in seen[key]:
            continue
        seen[key].add(line.id)
        draft = drafts.setdefault(key, Draft(line.payee_type, line.payee_id, currency))
        draft.lines.append(line)
    return [drafts[key] for key in sorted(drafts)]
