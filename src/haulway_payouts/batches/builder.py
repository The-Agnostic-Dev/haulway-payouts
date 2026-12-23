"""Turns open settlement lines into payouts, once per working day and currency.

Building has three steps that can each be repeated after a crash:
1. save the payout and its lines here,
2. claim the lines at haulway-api under the id of the payout,
3. mark the batch as ready. Nothing is sent before that.
"""

import logging
from collections.abc import Sequence
from datetime import date, timedelta

from ..core.errors import Conflict, NotFound
from ..core.ids import new_id
from ..db.pool import Row, many, must_one, transaction
from ..payouts import events, repository, states
from ..payouts.models import Payout
from ..upstream.client import Api
from ..upstream.models import Payee
from .calendar import holidays, pays_for, weekly_payout_day
from .group import Draft, group
from .holds import reason_to_hold

log = logging.getLogger(__name__)


def build(api: Api, currency: str, payout_day: date) -> Row:
    with transaction() as conn:
        conn.execute(
            """INSERT INTO batches (id, business_date, currency) VALUES (%s, %s, %s)
               ON CONFLICT (business_date, currency) DO NOTHING""",
            [new_id("bat"), payout_day, currency],
        )
        batch = must_one(
            conn,
            "SELECT * FROM batches WHERE business_date = %s AND currency = %s",
            [payout_day, currency],
        )
    if batch["status"] != "building":
        return batch

    holiday_set = holidays(currency)
    weekly_day = weekly_payout_day(payout_day, holiday_set)
    previous_weekly_day = weekly_payout_day(payout_day - timedelta(days=7), holiday_set)

    known = _claim_unfinished(api, batch["id"])
    lines = api.open_lines(pays_for(payout_day), currency)
    for draft in group(lines, currency):
        if (draft.payee_type, draft.payee_id) in known:
            continue
        if draft.payee_type == "merchant":
            payee = _payee(api, draft)
            if payee.payout_schedule == "weekly":
                if payout_day != weekly_day:
                    continue
                draft = Draft(
                    payee_type=draft.payee_type,
                    payee_id=draft.payee_id,
                    currency=draft.currency,
                    lines=[
                        line
                        for line in draft.lines
                        if line.business_date >= previous_weekly_day
                    ],
                )
        if not draft.worth_paying:
            continue
        payout = _save(api, batch, draft)
        _claim(api, payout, [line.id for line in draft.lines])

    with transaction() as conn:
        batch = must_one(
            conn,
            """UPDATE batches SET status = CASE WHEN EXISTS (
                        SELECT 1 FROM payouts WHERE batch_id = %(id)s) THEN 'ready' ELSE 'done' END
                WHERE id = %(id)s RETURNING *""",
            {"id": batch["id"]},  # type: ignore[arg-type]
        )
    log.info("batch built", extra={"batch": batch["id"], "currency": currency})
    return batch


def _claim_unfinished(api: Api, batch_id: str) -> set[tuple[str, str]]:
    """Payouts saved by an earlier run that stopped halfway."""
    with transaction() as conn:
        rows = many(
            conn,
            """SELECT p.*, array_agg(l.line_id ORDER BY l.line_id) AS line_ids
                 FROM payouts p JOIN payout_lines l ON l.payout_id = p.id
                WHERE p.batch_id = %s GROUP BY p.id""",
            [batch_id],
        )
    kept = set()
    for row in rows:
        payout = Payout.of(row)
        if payout.event_sequence > 0 or _claim(api, payout, row["line_ids"]):
            kept.add((payout.payee_type, payout.payee_id))
    return kept


def _save(api: Api, batch: Row, draft: Draft) -> Payout:
    payee = _payee(api, draft)
    account = payee.bank_account
    with transaction() as conn:
        hold = reason_to_hold(conn, payee, draft.currency, draft.net_minor)
        payout_id = new_id("pyt")
        row = must_one(
            conn,
            """INSERT INTO payouts (id, batch_id, payee_type, payee_id, payee_name, currency,
                                    gross_minor, fee_minor, net_minor, status, hold_reason,
                                    bank_code, bank_name, account_number, account_name,
                                    business_date)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING *""",
            [
                payout_id,
                batch["id"],
                draft.payee_type,
                draft.payee_id,
                payee.name,
                draft.currency,
                draft.gross_minor,
                draft.fee_minor,
                draft.net_minor,
                states.HELD if hold else states.PENDING,
                hold,
                account.bank_code if account else None,
                account.bank_name if account else None,
                account.account_number if account else None,
                account.account_name if account else None,
                batch["business_date"],
            ],
        )
        with conn.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO payout_lines (line_id, payout_id, order_id, kind, amount_minor)
                   VALUES (%s, %s, %s, %s, %s)""",
                [(x.id, payout_id, x.order_id, x.kind, x.amount_minor) for x in draft.lines],
            )
    return Payout.of(row)


def _claim(api: Api, payout: Payout, line_ids: Sequence[str]) -> bool:
    try:
        claim = api.claim(payout.id, line_ids)
    except Conflict:
        # Another payout has some of them. Drop this one, what is left comes back tomorrow.
        log.warning("lines were taken", extra={"payout": payout.id})
        with transaction() as conn:
            conn.execute("DELETE FROM payouts WHERE id = %s", [payout.id])
        return False
    if claim.total_minor != payout.gross_minor:
        raise RuntimeError(f"{payout.id}: the API counts {claim.total_minor}")
    with transaction() as conn:
        repository.note(conn, payout.id, "system", "created", payout.hold_reason)
        events.record(conn, payout)
    return True


def _payee(api: Api, draft: Draft) -> Payee:
    try:
        return api.payee(draft.payee_type, draft.payee_id, draft.currency)
    except NotFound:
        # Should not happen. Keep the money safe and let a person look.
        return Payee.model_validate(
            {
                "type": draft.payee_type,
                "id": draft.payee_id,
                "name": f"Unknown {draft.payee_type}",
                "city": "",
                "is_active": False,
            }
        )


def close_finished() -> int:
    """A batch is done when every payout in it has a final state or waits for a person."""
    with transaction() as conn:
        rows = conn.execute(
            """UPDATE batches b SET status = 'done', finished_at = now()
                WHERE b.status IN ('ready', 'sending') AND NOT EXISTS (
                      SELECT 1 FROM payouts p WHERE p.batch_id = b.id
                         AND p.status IN ('pending', 'processing', 'sent'))
            RETURNING b.id"""
        ).fetchall()
    return len(rows)
