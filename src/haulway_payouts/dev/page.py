from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from ..core.money import display
from ..db.pool import many, transaction

router = APIRouter(include_in_schema=False)

STYLE = """body{font:15px/1.5 system-ui;margin:2rem auto;max-width:64rem;padding:0 1rem;
color:#1b2430}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:.4rem .6rem;
border-bottom:1px solid #dde3ea}td.n{text-align:right;font-variant-numeric:tabular-nums}"""


@router.get("/", response_class=HTMLResponse)
def home() -> str:
    with transaction() as conn:
        rows = many(conn, "SELECT * FROM payouts ORDER BY created_at DESC, id DESC LIMIT 40")
    body = "".join(
        f"<tr><td>{r['business_date']}</td><td>{escape(r['payee_name'])}</td>"
        f"<td>{escape(r['bank_name'] or '')}</td>"
        f"<td class=n>{display(r['net_minor'], r['currency'])}</td><td>{r['status']}</td>"
        f"<td>{escape(r['failure_reason'] or r['hold_reason'] or '')}</td></tr>"
        for r in rows
    )
    return (
        f"<!doctype html><html lang=en><meta charset=utf-8><title>Haulway payouts</title>"
        f"<style>{STYLE}</style><h1>Haulway payouts</h1><p>The last 40 payouts. "
        f"<a href=/docs>All endpoints</a></p><table><tr><th>Day<th>Payee<th>Bank<th>Amount"
        f"<th>Status<th>Reason</tr>{body}</table></html>"
    )
