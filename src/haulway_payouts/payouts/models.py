from dataclasses import dataclass, fields
from datetime import date, datetime
from typing import Self

from ..db.pool import Row


@dataclass(frozen=True)
class Payout:
    id: str
    batch_id: str
    payee_type: str
    payee_id: str
    payee_name: str
    currency: str
    gross_minor: int
    fee_minor: int
    net_minor: int
    status: str
    bank_code: str | None
    bank_name: str | None
    account_number: str | None
    account_name: str | None
    provider: str | None
    provider_ref: str | None
    failure_code: str | None
    failure_reason: str | None
    hold_reason: str | None
    attempts: int
    next_check_at: datetime | None
    business_date: date
    event_sequence: int
    created_at: datetime
    updated_at: datetime
    sent_at: datetime | None
    paid_at: datetime | None

    @classmethod
    def of(cls, row: Row) -> Self:
        return cls(**{f.name: row[f.name] for f in fields(cls)})

    @property
    def last4(self) -> str | None:
        return self.account_number[-4:] if self.account_number else None

    @property
    def has_account(self) -> bool:
        return bool(self.bank_code and self.account_number and self.account_name)
