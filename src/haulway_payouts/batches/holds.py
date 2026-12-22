from ..core.config import settings
from ..core.errors import Conflict, NotFound
from ..core.ids import new_id
from ..db.pool import Conn, Row, many, one, transaction
from ..upstream.models import Payee


def standing_hold(conn: Conn, payee_type: str, payee_id: str) -> str | None:
    row = one(
        conn,
        """SELECT reason FROM payee_holds
            WHERE payee_type = %s AND payee_id = %s AND lifted_at IS NULL""",
        [payee_type, payee_id],
    )
    return row["reason"] if row else None


def reason_to_hold(conn: Conn, payee: Payee, currency: str, net_minor: int) -> str | None:
    """The first reason that applies, or nothing when the money can go out."""
    standing = standing_hold(conn, payee.type, payee.id)
    if standing:
        return standing
    if not payee.is_active:
        return "The account is not active"
    if payee.bank_account is None:
        return "No bank account"
    if not payee.bank_account.verified:
        return "The bank account is not verified"
    if net_minor > settings().review_above(currency):
        return "Large amount, needs a second look"
    return None


def put_on_hold(payee_type: str, payee_id: str, reason: str, by: str | None) -> Row:
    with transaction() as conn:
        if standing_hold(conn, payee_type, payee_id):
            raise Conflict("Payouts to this account are on hold already")
        row = one(
            conn,
            """INSERT INTO payee_holds (id, payee_type, payee_id, reason, created_by)
               VALUES (%s, %s, %s, %s, %s) RETURNING *""",
            [new_id("hld"), payee_type, payee_id, reason, by],
        )
        assert row is not None
        return row


def lift(hold_id: str) -> Row:
    with transaction() as conn:
        row = one(
            conn,
            """UPDATE payee_holds SET lifted_at = now()
                WHERE id = %s AND lifted_at IS NULL RETURNING *""",
            [hold_id],
        )
        if row is None:
            raise NotFound("That hold does not exist or was lifted already")
        return row


def open_holds() -> list[Row]:
    with transaction() as conn:
        return many(conn, "SELECT * FROM payee_holds WHERE lifted_at IS NULL ORDER BY created_at")
