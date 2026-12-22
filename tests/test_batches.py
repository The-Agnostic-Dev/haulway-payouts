from datetime import date, timedelta

import pytest
from helpers import TUESDAY, FakeApi

from haulway_payouts.batches import builder, calendar, holds
from haulway_payouts.core.config import settings
from haulway_payouts.core.errors import UpstreamError
from haulway_payouts.db.pool import many, transaction
from haulway_payouts.payouts import repository
from haulway_payouts.payouts.models import Payout
from haulway_payouts.upstream.models import Holiday

pytestmark = pytest.mark.usefixtures("clean")


def payouts() -> dict[str, Payout]:
    with transaction() as conn:
        rows = many(conn, "SELECT * FROM payouts")
    return {row["payee_id"]: Payout.of(row) for row in rows}


def mark_reversed(payout_id: str) -> None:
    with transaction() as conn:
        repository.update(conn, payout_id, status="processing")
        repository.update(conn, payout_id, status="sent")
        repository.update(conn, payout_id, status="reversed")


def test_one_payout_per_payee(api: FakeApi) -> None:
    api.add_line("mer_a", 300_000)
    api.add_line("mer_a", 400_000, date(2026, 11, 8))
    api.add_line("rid_b", 90_000)
    batch = builder.build(api, "NGN", TUESDAY)
    assert batch["status"] == "ready"
    found = payouts()
    assert (found["mer_a"].gross_minor, found["mer_a"].fee_minor) == (700_000, 2_500)
    assert found["mer_a"].net_minor == 697_500
    assert (found["rid_b"].fee_minor, found["rid_b"].status) == (0, "pending")
    assert set(api.claimed.values()) == {p.id for p in found.values()}


def test_what_waits_for_another_day(api: FakeApi) -> None:
    api.add_line("mer_small", 99_999)
    api.add_line("mer_today", 500_000, TUESDAY)
    api.add_line("mer_negative", 200_000)
    api.add_line("mer_negative", -450_000)
    api.add_line("mer_ghana", 500_000, currency="GHS")
    batch = builder.build(api, "NGN", TUESDAY)
    assert payouts() == {}
    assert batch["status"] == "done"
    assert api.claimed == {}


def test_building_twice_changes_nothing(api: FakeApi) -> None:
    api.add_line("mer_a", 300_000)
    first = builder.build(api, "NGN", TUESDAY)
    api.add_line("mer_b", 300_000)
    assert builder.build(api, "NGN", TUESDAY)["id"] == first["id"]
    assert list(payouts()) == ["mer_a"]


def test_a_build_that_stopped_halfway_goes_on(
    api: FakeApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.add_line("mer_a", 300_000)
    api.add_line("mer_b", 300_000)
    real_claim = api.claim

    def claim_then_fail(payout_id: str, line_ids: list[str]) -> object:
        if api.claimed:
            raise UpstreamError("haulway-api is not reachable")
        return real_claim(payout_id, line_ids)

    monkeypatch.setattr(api, "claim", claim_then_fail)
    with pytest.raises(UpstreamError):
        builder.build(api, "NGN", TUESDAY)
    before = {p.id for p in payouts().values()}
    monkeypatch.setattr(api, "claim", real_claim)

    assert builder.build(api, "NGN", TUESDAY)["status"] == "ready"
    assert {p.id for p in payouts().values()} == before
    assert len(api.claimed) == 2


def test_lines_taken_by_someone_else(api: FakeApi, monkeypatch: pytest.MonkeyPatch) -> None:
    line = api.add_line("mer_a", 300_000)
    lines = list(api.open_lines(TUESDAY, "NGN"))
    monkeypatch.setattr(api, "open_lines", lambda *_: iter(lines))
    api.claimed[line] = "pyt_other"
    assert builder.build(api, "NGN", TUESDAY)["status"] == "done"
    assert payouts() == {}


def test_a_reversed_payout_goes_back_into_a_batch(api: FakeApi) -> None:
    api.add_line("mer_a", 300_000)
    first = builder.build(api, "NGN", TUESDAY)
    original = payouts()["mer_a"]
    mark_reversed(original.id)

    next_day = TUESDAY + timedelta(days=1)
    api.add_payee("mer_a", verified=False)
    assert builder.build(api, "NGN", next_day)["status"] == "done"
    stuck = payouts()["mer_a"]
    assert (stuck.status, stuck.batch_id) == ("reversed", first["id"])

    api.add_payee("mer_a", verified=True)
    later = next_day + timedelta(days=1)
    batch = builder.build(api, "NGN", later)
    found = payouts()["mer_a"]
    assert batch["status"] == "ready"
    assert (found.id, found.status, found.batch_id) == (original.id, "pending", batch["id"])
    assert found.business_date == later


def test_a_reversed_payout_with_a_hold_comes_back_held(
    api: FakeApi,
) -> None:
    api.add_line("mer_fraud", 300_000)
    builder.build(api, "NGN", TUESDAY)
    original = payouts()["mer_fraud"]
    mark_reversed(original.id)
    holds.put_on_hold("merchant", "mer_fraud", "Being looked at", "usr_1")

    next_day = TUESDAY + timedelta(days=1)
    batch = builder.build(api, "NGN", next_day)
    found = payouts()["mer_fraud"]
    assert batch["status"] == "ready"
    assert (found.id, found.status, found.hold_reason, found.batch_id) == (
        original.id,
        "held",
        "Being looked at",
        batch["id"],
    )


def test_a_reversed_payout_over_the_review_limit_comes_back_held(
    api: FakeApi,
) -> None:
    api.add_line("mer_big", 600_000_000)
    builder.build(api, "NGN", TUESDAY)
    original = payouts()["mer_big"]
    assert original.status == "held"
    mark_reversed(original.id)

    next_day = TUESDAY + timedelta(days=1)
    batch = builder.build(api, "NGN", next_day)
    found = payouts()["mer_big"]
    assert batch["status"] == "ready"
    assert (found.id, found.status, found.hold_reason, found.batch_id) == (
        original.id,
        "held",
        "Large amount, needs a second look",
        batch["id"],
    )


def test_a_reversed_payout_that_reached_the_attempt_limit_waits_for_a_person(
    api: FakeApi,
) -> None:
    api.add_line("mer_a", 300_000)
    first = builder.build(api, "NGN", TUESDAY)
    original = payouts()["mer_a"]
    mark_reversed(original.id)
    with transaction() as conn:
        repository.update(conn, original.id, attempts=settings().max_attempts)

    next_day = TUESDAY + timedelta(days=1)
    batch = builder.build(api, "NGN", next_day)
    found = payouts()["mer_a"]
    assert batch["status"] == "done"
    assert (found.id, found.status, found.batch_id) == (
        original.id,
        "reversed",
        first["id"],
    )


def test_holds(api: FakeApi) -> None:
    api.add_payee("mer_none", account=None)
    api.add_payee("mer_unverified", verified=False)
    api.add_payee("mer_closed", is_active=False)
    for payee in ("mer_none", "mer_unverified", "mer_closed", "mer_fraud"):
        api.add_line(payee, 300_000)
    api.add_line("mer_big", 600_000_000)
    holds.put_on_hold("merchant", "mer_fraud", "Being looked at", "usr_1")
    builder.build(api, "NGN", TUESDAY)
    found = payouts()
    assert {p.status for p in found.values()} == {"held"}
    assert {k: p.hold_reason for k, p in found.items()} == {
        "mer_none": "No bank account",
        "mer_unverified": "The bank account is not verified",
        "mer_closed": "The account is not active",
        "mer_fraud": "Being looked at",
        "mer_big": "Large amount, needs a second look",
    }
    with transaction() as conn:
        assert repository.activity(conn, found["mer_big"].id)[0]["detail"].startswith("Large")


def test_holidays_come_from_the_api(api: FakeApi) -> None:
    api.holidays = [Holiday(day=TUESDAY, name="Test day")]
    calendar.refresh(api, 2026)
    assert not calendar.pays_on("NGN", TUESDAY)
    assert calendar.pays_on("GHS", TUESDAY)
    assert not calendar.pays_on("GHS", date(2026, 11, 8))
