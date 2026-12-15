"""A test database in the local Postgres (docker compose up -d), made new for each test run.

Without Postgres the database tests are skipped, except in CI, where they fail.
"""

import asyncio
import os
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import asyncpg
import pytest

from citegate.db import migrate

ADMIN_URL = os.environ.get(
    "CITEGATE_TEST_ADMIN_URL", "postgresql://citegate:citegate-local@127.0.0.1:5433/citegate"
)
TEST_URL = ADMIN_URL.rsplit("/", 1)[0] + "/citegate_test"
SEEDED_RULES = ["citetune-q4-half-flag4:4b", "fake", "claude-haiku-5-5"]


def run[T](fn: Callable[[asyncpg.Connection], Awaitable[T]], url: str = TEST_URL) -> T:
    """Run one async step on its own connection, from a sync test."""

    async def go() -> T:
        conn = await asyncpg.connect(url)
        try:
            return await fn(conn)
        finally:
            await conn.close()

    return asyncio.run(go())


@pytest.fixture(scope="session")
def database() -> str:
    async def recreate(conn: asyncpg.Connection) -> None:
        await conn.execute("DROP DATABASE IF EXISTS citegate_test WITH (FORCE)")
        await conn.execute("CREATE DATABASE citegate_test")

    try:
        run(recreate, ADMIN_URL)
    except OSError as error:
        message = f"Postgres is not reachable; run: docker compose up -d ({error})"
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(message)
    run(migrate)
    return TEST_URL


@pytest.fixture
def db(database: str) -> Iterator[str]:
    """An empty database for each test."""

    async def empty(conn: asyncpg.Connection) -> Any:
        # The rules from the migration stay; rules a test adds are removed.
        await conn.execute("DELETE FROM routes WHERE name <> ALL($1::text[])", SEEDED_RULES)
        await conn.execute("UPDATE routes SET is_default = (name = $1)", SEEDED_RULES[0])
        return await conn.execute(
            "TRUNCATE api_keys, rate_windows, budget_days, cache_entries, requests, load_tests"
            " RESTART IDENTITY CASCADE"
        )

    run(empty)
    yield database
