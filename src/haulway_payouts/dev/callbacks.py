import logging
import threading

import httpx

from ..core.config import settings
from ..db.pool import Row, many, transaction
from . import kudabridge, stanline

log = logging.getLogger(__name__)


class CallbackSender:
    """Calls our webhooks when a transfer has settled, and again when one is sent back."""

    def __init__(self) -> None:
        self.stopping = threading.Event()

    def stop(self) -> None:
        self.stopping.set()

    def run(self) -> None:
        while not self.stopping.wait(0.5):
            try:
                call_due(httpx.Client(base_url=settings().public_url, timeout=5))
            except Exception:
                log.exception("stand-in bank failed")


def call_due(client: httpx.Client) -> int:
    with transaction() as conn:
        settled = many(
            conn,
            """UPDATE dev_transfers SET called_at = now()
                WHERE called_at IS NULL AND settles_at <= now() RETURNING *""",
        )
        returned = many(
            conn,
            """UPDATE dev_transfers SET returned_at = now()
                WHERE outcome = 'returned' AND returned_at IS NULL
                  AND called_at < now() - make_interval(secs => %s) RETURNING *""",
            [settings().dev_bank_delay_seconds],
        )
    for row in settled:
        _post(client, row, f"{row['bank_ref']}-1")
    for row in returned:
        _post(client, row, f"{row['bank_ref']}-2")
    return len(settled) + len(returned)


def _post(client: httpx.Client, row: Row, event_id: str) -> None:
    maker = kudabridge if row["bank"] == "kudabridge" else stanline
    body, headers = maker.callback(row, event_id)
    response = client.post(f"/webhooks/{row['bank']}", content=body, headers=headers)
    if not response.is_success:
        log.warning("webhook refused", extra={"bank": row["bank"], "status": response.status_code})
