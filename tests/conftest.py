import os

ADMIN_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://haulway:haulway@localhost:5432/haulway"
)
TEST_DB = "haulway_payouts_test"
os.environ["DATABASE_URL"] = ADMIN_URL.rsplit("/", 1)[0] + f"/{TEST_DB}"
os.environ["DEV_BANK_DELAY_SECONDS"] = "0"
os.environ["INLINE_WORKER"] = "false"

from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient
from helpers import FakeApi

from haulway_payouts.core.config import settings
from haulway_payouts.db.migrate import migrate
from haulway_payouts.db.pool import pool, transaction
from haulway_payouts.http.app import create_app
from haulway_payouts.http.deps import get_api
from haulway_payouts.providers import registry

TABLES = """dev_transfers, statement_rows, statements, activity, task_runs, holidays, payee_holds,
            outbox, provider_webhooks, attempts, payout_lines, payouts, batches"""


@pytest.fixture(scope="session")
def database() -> Iterator[None]:
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")
    migrate()
    yield
    pool().close()


@pytest.fixture
def clean(database: None) -> None:
    with transaction() as conn:
        conn.execute(f"TRUNCATE {TABLES} RESTART IDENTITY")


@pytest.fixture
def api() -> FakeApi:
    return FakeApi()


@pytest.fixture
def http(clean: None, api: FakeApi) -> TestClient:
    """The app without its background threads. Tests do each step themselves."""
    app = create_app()
    app.dependency_overrides[get_api] = lambda: api
    return TestClient(app, headers={"x-service-token": settings().service_token})


@pytest.fixture
def banks(http: TestClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Real provider clients that talk to the stand-in banks inside the app."""
    registry.all_providers.cache_clear()
    providers = registry.all_providers()
    for name, provider in providers.items():
        client = TestClient(http.app, base_url=f"http://testserver/_dev/{name}")
        monkeypatch.setattr(provider, "http", client)
    return providers
