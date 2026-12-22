"""Daily tasks. Every worker looks once a minute, and task_runs decides who does the work."""

import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..batches import builder, calendar
from ..core.clock import local_now, utcnow
from ..core.config import settings
from ..core.money import CURRENCIES
from ..db.pool import transaction
from ..reconcile import importer
from ..upstream.client import Api

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Task:
    name: str
    slot: str
    run: Callable[[], object]


def due_tasks(api: Api, now: datetime) -> Iterator[Task]:
    config = settings()
    for currency in CURRENCIES:
        local = local_now(currency, now)
        today = local.date()
        if local.hour >= 4 and currency == "NGN":
            yield Task("calendar", today.isoformat(), lambda: _refresh_calendar(api, now))
        if local.hour >= config.cutoff_hour and calendar.pays_on(currency, today):
            yield Task(
                f"batch:{currency}",
                today.isoformat(),
                lambda currency=currency, today=today: builder.build(api, currency, today),  # type: ignore[misc]
            )
        if local.hour >= 8:
            yesterday = today - timedelta(days=1)
            for provider in _providers(currency):
                yield Task(
                    f"statement:{provider}:{currency}",
                    yesterday.isoformat(),
                    lambda provider=provider, currency=currency, day=yesterday: (  # type: ignore[misc]
                        importer.import_day(provider, currency, day)
                    ),
                )


def _providers(currency: str) -> list[str]:
    config = settings()
    fallback = config.fallback_for(currency)
    return [config.provider_for(currency), *([fallback] if fallback else [])]


def _refresh_calendar(api: Api, now: datetime) -> None:
    """In December the next year is needed too."""
    calendar.refresh(api, now.year)
    if now.month == 12:
        calendar.refresh(api, now.year + 1)


def run_due(api: Api, now: datetime | None = None) -> list[str]:
    done = []
    for task in due_tasks(api, now or utcnow()):
        if not _take(task):
            continue
        try:
            task.run()
            done.append(task.name)
        except Exception:
            log.exception("task failed", extra={"task": task.name, "slot": task.slot})
            _give_back(task)
    return done


def _take(task: Task) -> bool:
    with transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO task_runs (task, slot) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            [task.name, task.slot],
        )
        return cursor.rowcount == 1


def _give_back(task: Task) -> None:
    """The next look, a minute later, tries again."""
    with transaction() as conn:
        conn.execute("DELETE FROM task_runs WHERE task = %s AND slot = %s", [task.name, task.slot])
