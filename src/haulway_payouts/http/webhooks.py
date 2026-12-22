from typing import Any

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool

from ..db.pool import transaction
from ..payouts.apply import apply_transfer
from ..providers.registry import get_provider

router = APIRouter(prefix="/webhooks")


@router.post("/{provider}")
async def receive(provider: str, request: Request) -> dict[str, Any]:
    body = await request.body()
    headers = {name.lower(): value for name, value in request.headers.items()}
    return await run_in_threadpool(handle, provider, headers, body)


def handle(provider: str, headers: dict[str, str], body: bytes) -> dict[str, Any]:
    event = get_provider(provider).read_webhook(headers, body)
    with transaction() as conn:
        # Saved together with its effect: when that fails the provider calls again.
        saved = conn.execute(
            """INSERT INTO provider_webhooks (provider, event_id, body)
               VALUES (%s, %s, to_jsonb(%s::text)) ON CONFLICT DO NOTHING""",
            [provider, event.event_id, body.decode()],
        )
        if saved.rowcount == 0:
            return {"received": True, "duplicate": True}
        apply_transfer(conn, provider, event.transfer)
    return {"received": True}
