import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .. import __doc__ as description
from ..core.config import settings
from ..core.errors import PayoutsError
from ..db.pool import transaction
from ..worker.loop import Worker
from . import batches, payouts, reports, statements, webhooks

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    config = settings()
    worker = Worker() if config.inline_worker else None
    if worker:
        threading.Thread(target=worker.run, name="worker", daemon=True).start()
    bank = None
    if config.dev_tools:
        from ..dev.callbacks import CallbackSender

        bank = CallbackSender()
        threading.Thread(target=bank.run, name="dev-bank", daemon=True).start()
    yield
    if worker:
        worker.stop()
    if bank:
        bank.stop()


def create_app() -> FastAPI:
    app = FastAPI(title="Haulway payouts", description=description or "", lifespan=lifespan)

    @app.exception_handler(PayoutsError)
    async def on_known_error(_: Request, error: PayoutsError) -> JSONResponse:
        return JSONResponse({"detail": error.detail}, status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def on_bad_input(_: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"][1:])
        return JSONResponse({"detail": f"{where}: {first['msg']}"}, status_code=422)

    @app.get("/healthz")
    def health() -> dict[str, str]:
        with transaction() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok"}

    for module in (payouts, batches, statements, reports, webhooks):
        app.include_router(module.router)
    if settings().dev_tools:
        from ..dev import kudabridge, page, stanline

        for dev_router in (page.router, kudabridge.router, stanline.router):
            app.include_router(dev_router)
    return app
