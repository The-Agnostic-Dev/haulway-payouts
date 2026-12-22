"""Amounts are integers of the smallest unit: kobo, pesewa, cent."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CURRENCIES = ("NGN", "GHS", "KES")
SYMBOLS = {"NGN": "₦", "GHS": "GH₵", "KES": "KSh "}


def to_major(minor: int) -> str:
    """12345 becomes "123.45". Bank files and provider calls want this."""
    sign = "-" if minor < 0 else ""
    whole, part = divmod(abs(minor), 100)
    return f"{sign}{whole}.{part:02d}"


def from_major(text: str) -> int:
    """Reads "1,234.50" or "1234.5". More than two decimals is an error, not a rounding."""
    try:
        value = Decimal(text.replace(",", "").strip())
    except InvalidOperation as error:
        raise ValueError(f"{text!r} is not an amount") from error
    minor = value * 100
    if minor != minor.to_integral_value():
        raise ValueError(f"{text!r} has more than two decimals")
    return int(minor)


def display(minor: int, currency: str) -> str:
    whole, part = divmod(abs(minor), 100)
    sign = "-" if minor < 0 else ""
    return f"{sign}{SYMBOLS[currency]}{whole:,}.{part:02d}"


def basis_points(amount: int, points: int) -> int:
    """Share of an amount, rounded half up. 150 points are 1.5%."""
    share = Decimal(amount) * points / 10_000
    return int(share.quantize(Decimal(1), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class Totals:
    count: int
    gross: int
    fee: int
    net: int


def add_up(rows: Iterable[tuple[int, int, int]]) -> Totals:
    count = gross = fee = net = 0
    for row_gross, row_fee, row_net in rows:
        count += 1
        gross += row_gross
        fee += row_fee
        net += row_net
    return Totals(count, gross, fee, net)
