"""The game's database: Neon Postgres, through its pooler.

One connection, opened on first use and kept: opening one costs several
round trips, more than everything a question needs put together. A Lambda
keeps it between invocations; if it has gone stale (Neon puts an idle
database to sleep) the call reconnects and runs once more.

Every statement is its own transaction.
"""

from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Annotated

import psycopg
from fastapi import Depends

from resume_api.config import Settings, get_settings

SCHEMA = Path(__file__).parent / "schema.sql"


class StoreUnavailableError(Exception):
    """The game's data cannot be kept or read: no database is set, or it failed."""


class Database:
    def __init__(self, url: str) -> None:
        self._url = url
        self._connection: psycopg.Connection | None = None
        # FastAPI runs these calls on a thread pool.
        self._lock = Lock()

    def run[T](self, work: Callable[[psycopg.Connection], T]) -> T:
        with self._lock:
            for last_try in (False, True):
                try:
                    if self._connection is None or self._connection.closed:
                        self._connection = psycopg.connect(
                            self._url,
                            autocommit=True,
                            connect_timeout=10,
                            # The pooler hands each statement to any server
                            # connection, where a prepared one may not exist.
                            prepare_threshold=None,
                        )
                    return work(self._connection)
                except psycopg.OperationalError as error:
                    # The connection is gone. Drop it and, once, try afresh.
                    if self._connection is not None:
                        self._connection.close()
                    self._connection = None
                    if last_try:
                        raise StoreUnavailableError(str(error)) from error
                except psycopg.Error as error:
                    raise StoreUnavailableError(str(error)) from error
        raise AssertionError("unreachable")


@lru_cache
def _database(url: str) -> Database:
    return Database(url)


def get_database(settings: Annotated[Settings, Depends(get_settings)]) -> Database:
    if settings.database_url is None:
        raise StoreUnavailableError("No database is set.")
    return _database(settings.database_url.get_secret_value())


def migrate() -> None:
    """Create the tables, and put the first puzzles in if there are none.
    Safe to run again. Uses the direct connection: schema changes do not
    belong on the pooled one."""
    from resume_api.game.library import seed

    settings = get_settings()
    url = settings.database_url_unpooled or settings.database_url
    if url is None:
        raise SystemExit("Set DATABASE_URL_UNPOOLED (or DATABASE_URL) first.")
    with psycopg.connect(url.get_secret_value(), autocommit=True) as connection:
        # As bytes: the driver only takes a str query it can see is a literal.
        connection.execute(SCHEMA.read_bytes())
        added = seed(connection)
    print(f"Schema is up to date. Puzzles added: {added}.")


if __name__ == "__main__":
    migrate()
