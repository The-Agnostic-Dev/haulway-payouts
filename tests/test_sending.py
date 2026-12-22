import httpx
import pytest
from fastapi.testclient import TestClient
from helpers import TUESDAY, FakeApi

from haulway_payouts.batches import builder, holds
from haulway_payouts.db.pool import many, must_one, transaction
from haulway_payouts.dev.callbacks import call_due
from haulway_payouts.payouts import checker, outbox, repository, sender
from haulway_payouts.payouts.models import Payout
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


def test_activity_names_the_person(http: TestClient, api: FakeApi) -> None:
    payout = prepare(api, "0123456789")
    http.post(f"/payouts/{payout.id}/hold", json={"reason": "Call first", "by": "usr_fin"})
    assert sender.send_due(10) == 0
    with transaction() as conn:
        last = repository.activity(conn, payout.id)[-1]
    assert (last["actor"], last["action"], last["detail"]) == ("usr_fin", "held", "Call first")


def test_a_hold_placed_after_the_batch_stops_the_payout(api: FakeApi) -> None:
    payout = prepare(api, "0123456789")
    with transaction() as conn:
        holds.put_on_hold(conn, payout.payee_type, payout.payee_id, "Fraud report", "usr_fin")

    sender.send_due(10)
    held = only_payout()
    assert (held.status, held.hold_reason) == ("held", "Fraud report")
    assert held.attempts == 0
    with transaction() as conn:
        assert repository.attempts(conn, payout.id) == []
    assert transfers() == []

    with transaction() as conn:
        holds.lift(conn, payout.payee_type, payout.payee_id, "usr_fin")

    sender.send_due(10)
    sent = only_payout()
    assert (sent.status, sent.attempts) == ("processing", 1)
    with transaction() as conn:
        assert len(repository.attempts(conn, payout.id)) == 1
    assert len(transfers()) == 1
