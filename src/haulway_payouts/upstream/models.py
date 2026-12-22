from datetime import date
from typing import Literal

from pydantic import BaseModel

PayeeType = Literal["merchant", "rider"]
PayoutFrequency = Literal["daily", "weekly"]


class SettlementLine(BaseModel):
    id: str
    payee_type: PayeeType
    payee_id: str
    order_id: str | None = None
    kind: str
    currency: str
    amount_minor: int
    business_date: date


class BankAccount(BaseModel):
    bank_code: str
    bank_name: str
    account_number: str
    account_name: str
    verified: bool


class Payee(BaseModel):
    type: PayeeType
    id: str
    name: str
    email: str | None = None
    city: str
    is_active: bool
    payout_frequency: PayoutFrequency = "daily"
    bank_account: BankAccount | None = None


class Holiday(BaseModel):
    day: date
    name: str


class CityCalendar(BaseModel):
    city: str
    currency: str
    timezone: str
    holidays: list[Holiday]


class Claim(BaseModel):
    claimed: int
    total_minor: int
