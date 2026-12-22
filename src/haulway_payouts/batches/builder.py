"""Turns open settlement lines into payouts, once per working day and currency.

Building has three steps that can each be repeated after a crash:
1. save the payout and its lines here,
2. claim the lines at haulway-api under the id of the payout,
3. mark the batch as ready. Nothing is sent before that.
"""

import logging
from collections.abc import Sequence
from datetime import date

from ..core.config import settings
from ..core.errors import Conflict, NotFound
from ..core.ids import new_id
from ..db.pool import Row, many, must_one, transaction
from ..payouts import events, repository, states
from ..payouts.models import Payout
from ..upstream.client import Api
from ..upstream.models import Payee
from .calendar import pays_for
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

    known = _claim_unfinished(api, batch["id"])
    known |= _requeue_reversed(api, batch)
    lines = api.open_lines(pays_for(payout_day), currency)
    for draft in group(lines, currency):
        if (draft.payee_type, draft.payee_id) in known or not draft.worth_paying:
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


def _requeue_reversed(api: Api, batch: Row) -> set[tuple[str, str]]:
    """A reversed payout goes back into a batch once the payee's account is usable again."""
    with transaction() as conn:
        rows = many(
            conn,
            """SELECT p.*, array_agg(l.line_id ORDER BY l.line_id) AS line_ids
                 FROM payouts p JOIN payout_lines l ON l.payout_id = p.id
                WHERE p.status = %s AND p.currency = %s
                  AND NOT EXISTS (
                      SELECT 1 FROM payouts q
                       WHERE q.batch_id = %s
                         AND q.payee_type = p.payee_type
                         AND q.payee_id = p.payee_id)
                GROUP BY p.id
                ORDER BY p.id""",
            [states.REVERSED, batch["currency"], batch["id"]],
        )
    kept = set()
    for row in rows:
        payout = Payout.of(row)
        payee_key = (payout.payee_type, payout.payee_id)
        if payout.attempts >= settings().max_attempts:
            log.warning(
                "reversed payout needs a person",
                extra={"payout": payout.id, "attempts": payout.attempts},
            )
            kept.add(payee_key)
            continue
        payee = _payee(api, payout.payee_type, payout.payee_id, payout.currency)
        account = payee.bank_account
        if not payee.is_active or account is None or not account.verified:
            continue
        if payee_key in kept:
            continue
        try:
            claim = api.claim(payout.id, row["line_ids"])
        except Conflict:
            log.warning("lines were taken", extra={"payout": payout.id})
            continue
        if claim.total_minor != payout.gross_minor:
            raise RuntimeError(f"{payout.id}: the API counts {claim.total_minor}")
        with transaction() as conn:
            hold = reason_to_hold(conn, payee, payout.currency, payout.net_minor)
            updated = repository.update(
                conn,
                payout.id,
                batch_id=batch["id"],
                business_date=batch["business_date"],
                status=states.HELD if hold else states.PENDING,
                hold_reason=hold,
                bank_code=account.bank_code,
                bank_name=account.bank_name,
                account_number=account.account_number,
                account_name=account.account_name,
            )
            repository.note(conn, payout.id, "system", "requeued", hold)
            events.record(conn, updated)
        kept.add(payee_key)
    return kept


def _save(api: Api, batch: Row, draft: Draft) -> Payout:
    payee = _payee(api, draft.payee_type, draft.payee_id, draft.currency)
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


def _payee(api: Api, payee_type: str, payee_id: str, currency: str) -> Payee:
    try:
        return api.payee(payee_type, payee_id, currency)
    except NotFound:
        # Should not happen. Keep the money safe and let a person look.
        return Payee.model_validate(
            {
                "type": payee_type,
                "id": payee_id,
                "name": f"Unknown {payee_type}",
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
