from typing import Any

from ..db.pool import Conn
from . import events, repository, states
from .models import Payout


def move(
    conn: Conn,
    payout: Payout,
    to: str,
    *,
    actor: str = "system",
    detail: str | None = None,
    **values: Any,
) -> Payout:
    """The only way to change a status: checks the step, keeps a note, and tells the API."""
    states.check(payout.status, to)
    changed = repository.update(conn, payout.id, status=to, **values)
    repository.note(conn, payout.id, actor, to, detail)
    events.record(conn, changed)
    return changed
