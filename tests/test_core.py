from datetime import UTC, date, datetime

import pytest

from haulway_payouts.batches.fees import payout_fee
from haulway_payouts.core import clock, money
from haulway_payouts.core.ids import bank_reference, new_id
from haulway_payouts.core.retry import backoff
from haulway_payouts.providers.stanline import parse_statement
from haulway_payouts.reports.csvfile import to_csv


@pytest.mark.parametrize(
    ("minor", "text"), [(12345, "123.45"), (5, "0.05"), (-250, "-2.50"), (0, "0.00")]
)
def test_major_and_back(minor: int, text: str) -> None:
    assert money.to_major(minor) == text
    assert money.from_major(text) == minor


def test_amounts_from_files() -> None:
    assert money.from_major("1,234.5") == 123450
    with pytest.raises(ValueError, match="decimals"):
        money.from_major("1.005")
    with pytest.raises(ValueError, match="not an amount"):
        money.from_major("n/a")


def test_basis_points_round_half_up() -> None:
    assert money.basis_points(150, 100) == 2
    assert money.basis_points(149, 100) == 1


@pytest.mark.parametrize(
    ("payee", "currency", "gross", "fee"),
    [
        ("merchant", "NGN", 500_000, 1_000),
        ("merchant", "NGN", 500_001, 2_500),
        ("merchant", "NGN", 90_000_000, 5_000),
        ("merchant", "GHS", 30_000, 300),
        ("merchant", "GHS", 900_000, 2_000),
        ("merchant", "KES", 100_000, 1_500),
        ("rider", "NGN", 500_000, 0),
    ],
)
def test_fees(payee: str, currency: str, gross: int, fee: int) -> None:
    assert payout_fee(payee, currency, gross) == fee


def test_the_day_is_the_day_of_the_city() -> None:
    late = datetime(2026, 11, 9, 22, 30, tzinfo=UTC)
    assert clock.local_day("GHS", late) == date(2026, 11, 9)
    assert clock.local_day("NGN", late) == date(2026, 11, 9)
    assert clock.local_day("KES", late) == date(2026, 11, 10)


def test_working_days() -> None:
    friday, monday = date(2026, 11, 6), date(2026, 11, 9)
    assert clock.next_working_day(friday, set()) == monday
    assert clock.next_working_day(friday, {monday}) == date(2026, 11, 10)
    assert clock.previous_working_day(monday, set()) == friday
    assert clock.working_days_between(friday, date(2026, 11, 11), {monday}) == 2


def test_references_fit_on_a_bank_statement() -> None:
    assert len(bank_reference(new_id("pyt"), 3)) <= 20
    assert len({new_id("pyt") for _ in range(1000)}) == 1000


def test_backoff_grows_to_the_cap() -> None:
    assert 57 <= backoff(1, first=60) <= 63
    assert 228 <= backoff(3, first=60) <= 252
    assert backoff(20, first=60, cap=600) <= 600


def test_csv_does_not_run_formulas() -> None:
    text = to_csv(["Name", "Amount"], [["=1+1", "-20.00"], ["Ade, Bola", None]])
    assert text == '\ufeffName,Amount\r\n\'=1+1,-20.00\r\n"Ade, Bola",\r\n'


def test_stanline_statement() -> None:
    text = (
        "OPENING,1000.00\nTRACE,CLIENT REF,REMARKS,DEBIT,CREDIT\n"
        "t1,HW1,Haulway,200.50,\nt2,,Refund,,50.00\nCLOSING,849.50\n"
    )
    statement = parse_statement(text, "GHS", date(2026, 11, 10))
    assert [r.amount_minor for r in statement.rows] == [-20050, 5000]
    assert statement.rows[1].reference is None
    with pytest.raises(ValueError, match="not a Stanline"):
        parse_statement("<html>", "GHS", date(2026, 11, 10))
