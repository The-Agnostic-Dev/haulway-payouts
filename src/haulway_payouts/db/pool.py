from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from ..core.config import settings

Row = dict[str, Any]
Conn = psycopg.Connection[Row]


@lru_cache
def pool() -> ConnectionPool[Conn]:
    config = settings()
    return ConnectionPool(
        config.database_url,
        connection_class=psycopg.Connection[Row],
        min_size=1,
        max_size=config.database_pool_size,
        kwargs={"row_factory": dict_row, "options": "-c timezone=UTC"},
        open=True,
    )


@contextmanager
def transaction() -> Iterator[Conn]:
    """Commits at the end, rolls back on any exception."""
    with pool().connection() as conn, conn.transaction():
        yield conn


def one(conn: Conn, sql: str, params: Sequence[Any] = ()) -> Row | None:
    return conn.execute(sql, params).fetchone()


def must_one(conn: Conn, sql: str, params: Sequence[Any] = ()) -> Row:
    row = one(conn, sql, params)
    if row is None:
        raise LookupError("expected a row")
    return row


def many(conn: Conn, sql: str, params: Sequence[Any] = ()) -> list[Row]:
    return conn.execute(sql, params).fetchall()
