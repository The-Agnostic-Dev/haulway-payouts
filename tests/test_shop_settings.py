from datetime import date

from helpers import FakeApi

from haulway_payouts.batches.builder import build


def test_settings_page_shows_bank_account_and_daily_default(
    http, api: FakeApi
) -> None:
    api.add_payee("mer_wanjiru", account="0123456789")

    response = http.get("/shop/mer_wanjiru/settings")

    assert response.status_code == 200
    assert 'data-testid="bank-account"' in response.text
    assert "0123456789" in response.text
    assert 'name="payout_frequency"' in response.text
    assert 'value="daily" selected' in response.text


def test_shop_can_switch_to_weekly(http, api: FakeApi) -> None:
    api.add_payee("mer_wanjiru", account="0123456789")

    response = http.post(
        "/shop/mer_wanjiru/settings",
        data={"payout_frequency": "weekly"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert api.payee("merchant", "mer_wanjiru", "NGN").payout_frequency == "weekly"
    assert api.frequency_updates == [("merchant", "mer_wanjiru", "NGN", "weekly")]


def test_weekly_shop_is_not_paid_on_tuesday(http, api: FakeApi) -> None:
    api.add_payee("mer_wanjiru", payout_frequency="weekly", account="0123456789")
    line_id = api.add_line("mer_wanjiru", 10_000, day=date(2026, 11, 9))

    build(api, "NGN", date(2026, 11, 10))

    assert line_id not in api.claimed


def test_unknown_frequency_is_refused(http, api: FakeApi) -> None:
    api.add_payee("mer_wanjiru", account="0123456789")

    response = http.post(
        "/shop/mer_wanjiru/settings",
        data={"payout_frequency": "monthly"},
        follow_redirects=False,
    )

    assert response.status_code == 400
    assert api.payee("merchant", "mer_wanjiru", "NGN").payout_frequency == "daily"
    assert api.frequency_updates == []
