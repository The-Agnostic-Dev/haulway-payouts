from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from helpers import TUESDAY, FakeApi

from haulway_payouts.batches import builder
from haulway_payouts.core.clock import local_day
from haulway_payouts.core.errors import Conflict
from haulway_payouts.db.pool import many, transaction
from haulway_payouts.dev.callbacks import call_due
from haulway_payouts.providers.base import Statement, StatementRow
from haulway_payouts.reconcile import importer
from haulway_payouts.worker import scheduler
from haulway_payouts.worker.loop import drain


def test_only_for_services(http: TestClient) -> None:
    for path in ("/payouts", "/batches", "/statements/open-rows", "/reports/overview"):
        assert http.get(path, headers={"x-service-token": "wrong"}).status_code == 401
        assert http.get(path).status_code == 200
    assert http.get("/").status_code == 200


def test_lists_in_pages(http: TestClient, api: FakeApi) -> None:
    for n in range(7):
        api.add_line(f"mer_{n}", 300_000)
    builder.build(api, "NGN", TUESDAY)
    seen: list[str] = []
    cursor = None
    while True:
        params = {"limit": 3, **({"cursor": cursor} if cursor else {})}
        page = http.get("/payouts", params=params).json()
        seen += [p["id"] for p in page["data"]]
        cursor = page["page"]["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 7
    assert http.get("/payouts", params={"cursor": "nonsense"}).status_code == 400


def test_finds_a_batch_by_currency_and_day(http: TestClient, api: FakeApi) -> None:
    next_day = TUESDAY + timedelta(days=1)
    api.add_line("mer_ngn_tue", 300_000)
    ngn_tuesday = builder.build(api, "NGN", TUESDAY)
    api.add_line("mer_ngn_wed", 300_000)
    ngn_next = builder.build(api, "NGN", next_day)
    api.add_line("mer_ghs_tue", 300_000, currency="GHS")
    ghs_tuesday = builder.build(api, "GHS", TUESDAY)

    found = http.get("/batches", params={"currency": "NGN", "day": TUESDAY.isoformat()}).json()[
        "data"
    ]
    assert len(found) == 1
    assert found[0]["id"] == ngn_tuesday["id"]
    assert found[0]["business_date"] == TUESDAY.isoformat()
    assert found[0]["currency"] == "NGN"
    assert ngn_next["id"] not in {batch["id"] for batch in found}
    assert ghs_tuesday["id"] not in {batch["id"] for batch in found}

    all_batches = http.get("/batches").json()["data"]
    assert {batch["id"] for batch in all_batches} == {
        ngn_tuesday["id"],
        ngn_next["id"],
        ghs_tuesday["id"],
    }
    assert http.get(f"/batches/{found[0]['id']}/payouts.csv").status_code == 200


@pytest.mark.usefixtures("clean")
def test_daily_report_includes_today(http: TestClient, api: FakeApi) -> None:
    today = local_day("NGN")
    days = [today - timedelta(days=n) for n in range(6, -1, -1)]
    for n in range(7):
        api.add_line(f"mer_{n}", 300_000)
    builder.build(api, "NGN", today)
    with transaction() as conn:
        payouts = many(conn, "SELECT id FROM payouts WHERE currency = 'NGN' ORDER BY id")
        assert len(payouts) == 7
        for payout, day in zip(payouts, days, strict=True):
            conn.execute(
                "UPDATE payouts SET status = 'paid', paid_at = %s WHERE id = %s",
                (datetime(day.year, day.month, day.day, 12, tzinfo=UTC), payout["id"]),
            )
    entries = http.get("/reports/daily", params={"currency": "NGN", "days": 7}).json()["data"]
    assert len(entries) == 7
    assert [entry["day"] for entry in entries] == [day.isoformat() for day in days]
    assert entries[-1]["count"] == 1


def test_release_needs_an_account(http: TestClient, api: FakeApi) -> None:
    api.add_payee("mer_a", account=None)
    api.add_line("mer_a", 300_000)
    builder.build(api, "NGN", TUESDAY)
    drain(api)
    payout = http.get("/payouts").json()["data"][0]
    assert payout["status"] == "held"
    url = f"/payouts/{payout['id']}/release"
    assert http.post(url, json={}).status_code == 409
    api.add_payee("mer_a", "0123456789")
    released = http.post(url, json={"by": "usr_fin"}).json()
    assert (released["status"], released["account_last4"]) == ("pending", "6789")
    assert http.post(url, json={}).status_code == 409


@pytest.mark.usefixtures("banks")
def test_a_released_payout_is_sent_from_a_finished_batch(http: TestClient, api: FakeApi) -> None:
    api.add_payee("mer_a", account=None)
    api.add_line("mer_a", 300_000)
    batch = builder.build(api, "NGN", TUESDAY)
    drain(api)
    assert http.get(f"/batches/{batch['id']}").json()["data"]["status"] == "done"
    api.add_payee("mer_a", "0123456789")
    payout_id = http.get("/payouts").json()["data"][0]["id"]
    http.post(f"/payouts/{payout_id}/release", json={})
    drain(api)
    call_due(http)
    drain(api)
    summary = http.get(f"/batches/{batch['id']}").json()["data"]
    assert summary["status"] == "done"
    assert summary["by_status"] == {"paid": {"count": 1, "net_minor": 299_000}}
    assert "299.00" not in http.get(f"/batches/{batch['id']}/payouts.csv").text
    assert "2990.00" in http.get(f"/batches/{batch['id']}/payouts.csv").text


@pytest.mark.usefixtures("banks")
@pytest.mark.parametrize(("currency", "bank"), [("NGN", "kudabridge"), ("GHS", "stanline")])
def test_the_statement_matches(http: TestClient, api: FakeApi, currency: str, bank: str) -> None:
    api.add_payee("mer_back", "0123450003")
    api.add_line("mer_back", 300_000, currency=currency)
    api.add_line("mer_fine", 800_000, currency=currency)
    builder.build(api, currency, TUESDAY)
    drain(api)
    call_due(http)
    call_due(http)
    day = local_day(currency).isoformat()
    body = {"provider": bank, "currency": currency, "day": day}
    for _ in range(2):
        result = http.post("/statements/import", json=body)
        assert result.status_code == 201, result.text
        found = result.json()["data"]
        assert found["is_clean"], found
        assert found["charges_minor"] == 2_000
        assert found["paid_minor"] > found["returned_minor"] > 0


@pytest.mark.usefixtures("clean")
def test_statements_that_need_a_person(http: TestClient) -> None:
    rows = [
        StatementRow("HW00000000000000A1", "TRF somebody", -5_000),
        StatementRow(None, "Stamp duty", -50),
        StatementRow(None, "Salary Ngozi", -700),
    ]
    day = date(2026, 11, 10)
    with pytest.raises(Conflict, match="does not add up"):
        importer.save("kudabridge", Statement("NGN", day, 10_000, 10_000, rows))
    importer.save("kudabridge", Statement("NGN", day, 10_000, 4_250, rows))
    found = http.get("/statements/open-rows").json()["data"]
    assert [r["narration"] for r in found] == ["TRF somebody", "Salary Ngozi"]
    ignored = http.post(f"/statements/rows/{found[1]['id']}/ignore", json={"note": "Not ours"})
    assert ignored.json()["data"]["status"] == "ignored"
    assert len(http.get("/statements/open-rows").json()["data"]) == 1


@pytest.mark.usefixtures("banks")
def test_daily_tasks_run_once(api: FakeApi) -> None:
    api.add_line("mer_a", 300_000)
    early = datetime(2026, 11, 10, 2, 0, tzinfo=UTC)
    assert scheduler.run_due(api, early) == []
    morning = early + timedelta(hours=3, minutes=5)
    assert "batch:NGN" in scheduler.run_due(api, morning)
    assert scheduler.run_due(api, morning) == []
    sunday = datetime(2026, 11, 15, 7, 0, tzinfo=UTC)
    assert not any(t.startswith("batch") for t in scheduler.run_due(api, sunday))


@pytest.mark.usefixtures("banks")
def test_a_task_that_fails_is_tried_again(api: FakeApi) -> None:
    morning = datetime(2026, 11, 10, 5, 5, tzinfo=UTC)
    api.down = True
    assert not any(t.startswith("batch") for t in scheduler.run_due(api, morning))
    api.down = False
    assert "batch:NGN" in scheduler.run_due(api, morning)
