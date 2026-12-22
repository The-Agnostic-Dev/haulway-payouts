"""Command line: serve, worker, migrate, build, statement, drain."""

import argparse
import json
from datetime import date

import uvicorn

from .batches import builder, calendar
from .core import log
from .core.clock import local_day
from .core.config import settings
from .core.money import CURRENCIES
from .db.migrate import migrate
from .db.pool import pool
from .reconcile import importer, report
from .reports.batch import batch_summary
from .upstream.client import HttpApi
from .worker import loop


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="haulway-payouts", description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="answer HTTP")
    commands.add_parser("worker", help="send payouts and run the daily tasks")
    commands.add_parser("migrate", help="bring the database up to date")
    commands.add_parser("drain", help="do everything that waits, once")
    build = commands.add_parser("build", help="build the batch of a day by hand")
    build.add_argument("currency", choices=CURRENCIES)
    build.add_argument("--day", type=date.fromisoformat, help="default: today in that city")
    statement = commands.add_parser("statement", help="import a bank statement and compare")
    statement.add_argument("provider", choices=["kudabridge", "stanline"])
    statement.add_argument("currency", choices=CURRENCIES)
    statement.add_argument("day", type=date.fromisoformat)
    return root


def main(argv: list[str] | None = None) -> None:
    args = parser().parse_args(argv)
    log.set_up(settings().log_level)
    try:
        run(args)
    finally:
        if pool.cache_info().currsize:
            pool().close()


def run(args: argparse.Namespace) -> None:
    config = settings()
    match args.command:
        case "serve":
            migrate()
            uvicorn.run(
                "haulway_payouts.http.app:create_app",
                factory=True,
                host="0.0.0.0",
                port=config.port,
                log_config=None,
            )
        case "worker":
            loop.main()
        case "migrate":
            print(json.dumps(migrate()))
        case "drain":
            print(loop.drain(HttpApi()))
        case "build":
            api = HttpApi()
            day = args.day or local_day(args.currency)
            calendar.refresh(api, day.year)
            batch = builder.build(api, args.currency, day)
            print(json.dumps(batch_summary(batch["id"]), default=str, indent=2))
        case "statement":
            importer.import_day(args.provider, args.currency, args.day)
            found = report.day_report(args.provider, args.currency, args.day)
            print(json.dumps(found.as_dict(), default=str, indent=2))
