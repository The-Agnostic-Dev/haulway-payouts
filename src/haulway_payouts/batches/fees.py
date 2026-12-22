"""What a shop pays for a payout. Riders never pay."""

from dataclasses import dataclass

from ..core.money import basis_points


@dataclass(frozen=True)
class Step:
    up_to: int | None
    fee: int


# Amounts in minor units. The steps follow the transfer charges of the banks.
STEPS: dict[str, list[Step]] = {
    "NGN": [Step(500_000, 1_000), Step(5_000_000, 2_500), Step(None, 5_000)],
    "KES": [Step(100_000, 1_500), Step(5_000_000, 5_000), Step(None, 10_000)],
}
GHS_POINTS = 100
GHS_CAP = 2_000

MINIMUM = {
    "merchant": {"NGN": 100_000, "GHS": 2_000, "KES": 20_000},
    "rider": {"NGN": 50_000, "GHS": 1_000, "KES": 10_000},
}


def payout_fee(payee_type: str, currency: str, gross_minor: int) -> int:
    if payee_type == "rider" or gross_minor <= 0:
        return 0
    if currency == "GHS":
        return min(GHS_CAP, basis_points(gross_minor, GHS_POINTS))
    for step in STEPS[currency]:
        if step.up_to is None or gross_minor <= step.up_to:
            return step.fee
    raise AssertionError("the last step has no limit")


def minimum(payee_type: str, currency: str) -> int:
    return MINIMUM[payee_type][currency]
