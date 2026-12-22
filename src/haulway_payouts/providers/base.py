from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Protocol


class TransferState(StrEnum):
    ACCEPTED = "accepted"
    PAID = "paid"
    FAILED = "failed"
    REVERSED = "reversed"


@dataclass(frozen=True)
class TransferRequest:
    reference: str
    amount_minor: int
    currency: str
    bank_code: str
    account_number: str
    account_name: str
    narration: str


@dataclass(frozen=True)
class Transfer:
    reference: str
    provider_ref: str | None
    state: TransferState
    error_code: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class WebhookEvent:
    event_id: str
    transfer: Transfer


@dataclass(frozen=True)
class StatementRow:
    reference: str | None
    narration: str
    amount_minor: int


@dataclass(frozen=True)
class Statement:
    currency: str
    day: date
    opening_minor: int
    closing_minor: int
    rows: list[StatementRow]


class ProviderUnavailable(Exception):
    """No clear answer. The transfer may or may not exist, so look it up before trying again."""


class TransferRefused(Exception):
    """The provider said no and will not move the money."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class BankProvider(Protocol):
    name: str

    def send(self, request: TransferRequest) -> Transfer: ...
    def find(self, reference: str) -> Transfer | None: ...
    def read_webhook(self, headers: dict[str, str], body: bytes) -> WebhookEvent: ...
    def statement(self, currency: str, day: date) -> Statement: ...
