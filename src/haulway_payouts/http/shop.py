from html import escape
from urllib.parse import parse_qsl, quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from ..core.errors import PayoutsError
from ..upstream.models import Payee, PayoutFrequency
from .deps import ApiDep

router = APIRouter(prefix="/shop", include_in_schema=False)


@router.get("/{payee_id}/settings", response_class=HTMLResponse)
def settings(payee_id: str, api: ApiDep, currency: str = "NGN") -> str:
    payee = api.payee("merchant", payee_id, currency)
    return _page(payee, currency)


@router.post("/{payee_id}/settings", status_code=303)
async def save(
    payee_id: str, request: Request, api: ApiDep, currency: str = "NGN"
) -> RedirectResponse:
    body = (await request.body()).decode()
    values = dict(parse_qsl(body, keep_blank_values=True))
    frequency = values.get("payout_frequency", "")
    if frequency == "daily":
        chosen: PayoutFrequency = "daily"
    elif frequency == "weekly":
        chosen = "weekly"
    else:
        raise PayoutsError("Choose daily or weekly payouts")
    await run_in_threadpool(
        api.set_payout_frequency, "merchant", payee_id, currency, chosen
    )
    return RedirectResponse(
        f"/shop/{quote(payee_id, safe='')}/settings?currency={quote(currency, safe='')}",
        status_code=303,
    )


def _page(payee: Payee, currency: str) -> str:
    account = payee.bank_account
    if account is None:
        bank = "No bank account on file"
    else:
        bank = f"{account.bank_name} · {account.account_number} · {account.account_name}"
    daily = " selected" if payee.payout_frequency == "daily" else ""
    weekly = " selected" if payee.payout_frequency == "weekly" else ""
    action = f"/shop/{quote(payee.id, safe='')}/settings?currency={quote(currency, safe='')}"
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{escape(payee.name)} payouts</title>
</head>
<body>
  <h1>{escape(payee.name)} payouts</h1>
  <p>Bank account: <span data-testid="bank-account">{escape(bank)}</span></p>
  <form method="post" action="{action}">
    <label for="payout_frequency">Payout frequency</label>
    <select id="payout_frequency" name="payout_frequency">
      <option value="daily"{daily}>Daily payouts</option>
      <option value="weekly"{weekly}>Weekly payouts (Friday)</option>
    </select>
    <button type="submit">Save</button>
  </form>
</body>
</html>"""
