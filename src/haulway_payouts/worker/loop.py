import logging
import signal
import threading
import time
from collections.abc import Callable

from ..batches import builder
from ..core.config import settings
from ..payouts import checker, outbox, sender
from ..upstream.client import Api, HttpApi
from . import scheduler

log = logging.getLogger(__name__)


def tick(api: Api) -> int:
    """One round of everything that waits. Returns how much there was to do."""
    config = settings()
    steps: list[tuple[str, Callable[[], int]]] = [
        ("send", lambda: sender.send_due(config.send_batch_size)),
        ("check", lambda: checker.check_due(config.send_batch_size)),
        ("outbox", lambda: outbox.deliver(api, config.outbox_batch_size)),
        ("close", builder.close_finished),
    ]
    total = 0
    for name, step in steps:
        try:
            total += step()
        except Exception:
            log.exception("step failed", extra={"step": name})
    return total


def drain(api: Api, rounds: int = 100) -> int:
    """Works until nothing is left that can be done now. For the command line and tests."""
    total = 0
    for _ in range(rounds):
        done = tick(api)
        if done == 0:
            return total
        total += done
    return total


class Worker:
    def __init__(self, api: Api | None = None) -> None:
        self.api = api or HttpApi()
        self.stopping = threading.Event()

    def run(self) -> None:
        config = settings()
        log.info("worker started")
        last_look = 0.0
        while not self.stopping.is_set():
            if config.scheduler_enabled and time.monotonic() - last_look >= 60:
                last_look = time.monotonic()
                try:
                    scheduler.run_due(self.api)
                except Exception:
                    log.exception("scheduler failed")
            if tick(self.api) == 0:
                self.stopping.wait(config.worker_poll_seconds)
        log.info("worker stopped")

    def stop(self) -> None:
        self.stopping.set()


def main() -> None:
    worker = Worker()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: worker.stop())
    worker.run()
