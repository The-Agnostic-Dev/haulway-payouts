from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient
from helpers import TUESDAY, FakeApi

from haulway_payouts.batches import builder
from haulway_payouts.db.pool import many, must_one, transaction
from haulway_payouts.dev.callbacks import call_due
from haulway_payouts.payouts import checker, outbox, repository, sender
from haulway_payouts.payouts.apply import apply_transfer
from haulway_payouts.payouts.models import Payout
from haulway_payouts.providers import registry
from haulway_payouts.providers.base import TransferState
from haulway_payouts.worker.loop import drain

pytestmark = pytest.mark.usefixtures("banks")


def only_payout() -> Payout:
    with transaction() as conn:
        return Payout.of(must_one(conn, "SELECT * FROM payouts"))


def prepare(api: FakeApi, account: str, currency: str = "NGN") -> Payout:
    api.add_payee("mer_a", account)
    api.add_line("mer_a", 300_000, currency=currency)
    builder.build(api, currency, TUESDAY)
    return only_payout()


def make_due() -> None:
    with transaction() as conn:
        conn.execute("UPDATE payouts SET next_check_at = now() WHERE next_check_at IS NOT NULL")


def transfers() -> list[dict[str, object]]:
    with transaction() as conn:
        return many(conn, "SELECT * FROM dev_transfers")


@pytest.mark.parametrize(
    ("currency", "provider"), [("NGN", "kudabridge"), ("GHS", "stanline"), ("KES", "stanline")]
)
def test_paid(http: TestClient, api: FakeApi, currency: str, provider: str) -> None:
    payout = prepare(api, "0123456789", currency)
    drain(api)
    call_due(http)
    drain(api)
    paid = only_payout()
    assert (paid.status, paid.provider, paid.attempts) == ("paid", provider, 1)
    assert paid.paid_at is not None
    assert transfers()[0]["amount_minor"] == payout.net_minor
    assert api.statuses(payout.id)[0] == "pending"
    assert api.statuses(payout.id)[-1] == "paid"
    assert [e["sequence"] for e in api.events] == list(range(1, len(api.events) + 1))


def test_an_account_that_does_not_exist(http: TestClient, api: FakeApi) -> None:
    payout = prepare(api, "0123450001")
    drain(api)
    call_due(http)
    drain(api)
    failed = only_payout()
    assert failed.status == "failed"
    assert failed.failure_reason == "The account number does not exist."
    assert api.statuses(payout.id)[-1] == "failed"
    assert api.claimed == {}

    api.add_payee("mer_a", "0123456789")
    answer = http.post(f"/payouts/{payout.id}/retry", json={"by": "usr_fin"})
    assert answer.status_code == 202, answer.text
    drain(api)
    call_due(http)
    drain(api)
    again = only_payout()
    assert (again.status, again.attempts) == ("paid", 2)
    assert set(api.claimed.values()) == {payout.id}


def test_a_late_failure_for_an_old_attempt_is_ignored(http: TestClient, api: FakeApi) -> None:
    payout = prepare(api, "0123450001")
    drain(api)
    call_due(http)
    drain(api)
    assert only_payout().status == "failed"

    api.add_payee("mer_a", "0123450004")
    answer = http.post(f"/payouts/{payout.id}/retry", json={"by": "usr_fin"})
    assert answer.status_code == 202, answer.text
    drain(api)
    retried = only_payout()
    assert (retried.status, retried.attempts) == ("processing", 2)
    assert len(transfers()) == 2

    with transaction() as conn:
        attempts = repository.attempts(conn, payout.id)
    first = next(row for row in attempts if row["status"] == "failed")
    second = next(row for row in attempts if row is not first)

    providers = registry.all_providers()
    old = providers[first["provider"]].find(first["reference"])
    assert old is not None
    with transaction() as conn:
        apply_transfer(
            conn,
            first["provider"],
            replace(
                old,
                state=TransferState.FAILED,
                error_code="ACCOUNT_NOT_FOUND",
                error="The account number does not exist.",
            ),
        )
    still = only_payout()
    assert (still.status, still.attempts) == ("processing", 2)
    assert len(transfers()) == 2

    new = providers[second["provider"]].find(second["reference"])
    assert new is not None
    with transaction() as conn:
        apply_transfer(conn, second["provider"], replace(new, state=TransferState.PAID))
    paid = only_payout()
    assert (paid.status, paid.attempts) == ("paid", 2)
    assert len(transfers()) == 2


def test_a_bank_that_is_offline_is_tried_three_times(http: TestClient, api: FakeApi) -> None:
    prepare(api, "0123450002")
    seen = []
    for _ in range(3):
        drain(api)
        call_due(http)
        seen.append(only_payout().status)
        make_due()
    drain(api)
    assert seen[-1] == "failed"
    assert only_payout().attempts == 3


def test_a_lost_answer_does_not_pay_twice(api: FakeApi) -> None:
    prepare(api, "0123450004")
    sender.send_due(10)
    assert only_payout().status == "processing"
    make_due()
    checker.check_due(10)
    assert only_payout().status == "paid"
    assert len(transfers()) == 1


def test_a_provider_that_is_down(api: FakeApi) -> None:
    prepare(api, "0123450005")
    providers = []
    for _ in range(3):
        sender.send_due(10)
        providers.append(only_payout().provider)
        make_due()
        checker.check_due(10)
    assert providers == ["kudabridge", "stanline", "stanline"]
    assert only_payout().status == "failed"
    assert transfers() == []


def test_money_that_comes_back(http: TestClient, api: FakeApi) -> None:
    payout = prepare(api, "0123450003")
    drain(api)
    call_due(http)
    assert only_payout().status == "paid"
    call_due(http)
    drain(api)
    assert only_payout().status == "reversed"
    assert api.statuses(payout.id)[-2:] == ["paid", "reversed"]


def test_webhooks_must_be_signed_and_count_once(http: TestClient, api: FakeApi) -> None:
    prepare(api, "0123456789")
    drain(api)
    calls: list[tuple[bytes, dict[str, str]]] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(
            (request.content, {"x-kudabridge-signature": request.headers["x-kudabridge-signature"]})
        )
        return httpx.Response(200)

    call_due(httpx.Client(transport=httpx.MockTransport(record), base_url="http://x"))
    [(body, headers)] = calls
    assert (
        http.post("/webhooks/kudabridge", content=body + b" ", headers=headers).status_code == 401
    )
    assert http.post("/webhooks/kudabridge", content=body).status_code == 401
    assert http.post("/webhooks/kudabridge", content=body, headers=headers).json() == {
        "received": True
    }
    second = http.post("/webhooks/kudabridge", content=body, headers=headers).json()
    assert second["duplicate"] is True


def test_events_wait_while_the_api_is_down(api: FakeApi) -> None:
    payout = prepare(api, "0123456789")
    api.down = True
    assert outbox.deliver(api, 10) == 0
    sender.send_due(10)
    api.down = False
    assert outbox.deliver(api, 10) == 0, "the first event waits for its next try"
    with transaction() as conn:
        conn.execute("UPDATE outbox SET run_at = now()")
    drain(api)
    assert api.statuses(payout.id)[:2] == ["pending", "processing"]


def test_a_merchant_hold_after_batch_creation_blocks_sending(
    http: TestClient, api: FakeApi
) -> None:
    payout = prepare(api, "0123456789")
    answer = http.post(
        "/holds",
        json={
            "payee_type": "merchant",
            "payee_id": "mer_a",
            "reason": "Fraud report",
            "by": "usr_risk",
        },
    )
    assert answer.status_code == 201, answer.text
    hold_id = answer.json()["data"]["id"]

    sender.send(payout.id)
    held = only_payout()
    assert (held.status, held.attempts) == ("pending", 0)
    assert transfers() == []

    assert sender.send_due(10) == 0
    still = only_payout()
    assert (still.status, still.attempts) == ("pending", 0)
    assert transfers() == []

    answer = http.request("DELETE", f"/holds/{hold_id}", json={"by": "usr_risk"})
    assert answer.status_code == 200, answer.text
    assert sender.send_due(10) == 1
    paid = only_payout()
    assert (paid.status, paid.attempts) == ("paid", 1)
    assert len(transfers()) == 1


def test_activity_names_the_person(http: TestClient, api: FakeApi) -> None:
    payout = prepare(api, "0123456789")
    http.post(f"/payouts/{payout.id}/hold", json={"reason": "Call first", "by": "usr_fin"})
    assert sender.send_due(10) == 0
    with transaction() as conn:
        last = repository.activity(conn, payout.id)[-1]
    assert (last["actor"], last["action"], last["detail"]) == ("usr_fin", "held", "Call first")
