import asyncio
from datetime import UTC, date, datetime

import asyncpg
import pytest

from citegate.auth.keys import PREFIX, create_key, find_key, hash_key, revoke_key
from citegate.db import create_pool, migrate
from citegate.db.__main__ import main as db_main
from citegate.limits import budget, rate
from tests.conftest import run

DAY = date(2026, 12, 15)


def test_key_is_stored_only_as_its_hash(db: str) -> None:
    key = run(lambda c: create_key(c, "app", 60, 1000))
    assert key.startswith(PREFIX) and len(key) > 40
    rows = run(lambda c: c.fetch("SELECT * FROM api_keys"))
    assert key not in str([dict(r) for r in rows])
    assert rows[0]["key_hash"] == hash_key(key)
    found = run(lambda c: find_key(c, key))
    assert found is not None and found.name == "app" and found.daily_limit_microusd == 1000


def test_unknown_and_revoked_keys_are_not_found(db: str) -> None:
    key = run(lambda c: create_key(c, "app", 60, 0))
    assert run(lambda c: find_key(c, key + "x")) is None
    assert run(lambda c: revoke_key(c, "app")) is True
    assert run(lambda c: revoke_key(c, "app")) is False
    assert run(lambda c: find_key(c, key)) is None


def test_migrate_twice_applies_nothing_new(db: str) -> None:
    assert run(migrate) == []


def test_rate_limit_counts_per_minute_and_gives_the_wait(db: str) -> None:
    run(lambda c: create_key(c, "app", 2, 0))
    at = datetime(2026, 12, 15, 10, 0, 45, tzinfo=UTC)
    waits = [run(lambda c: rate.hit(c, 1, 2, at)) for _ in range(3)]
    assert waits == [None, None, 15]
    assert run(lambda c: rate.hit(c, 1, 2, at.replace(minute=1))) is None


def test_budget_reserve_settle_and_refuse(db: str) -> None:
    run(lambda c: create_key(c, "app", 60, 1000))
    r = run(lambda c: budget.reserve(c, 1, 1000, 5000, 800, DAY))
    with pytest.raises(budget.BudgetExceeded) as over:
        run(lambda c: budget.reserve(c, 1, 1000, 5000, 300, DAY))
    assert over.value.scope == "key"
    run(lambda c: budget.settle(c, r, 500))
    run(lambda c: budget.reserve(c, 1, 1000, 5000, 300, DAY))  # 500 spent + 300 fits
    assert run(lambda c: budget.spent_today(c, DAY)) == 500


def test_global_budget_applies_across_keys(db: str) -> None:
    run(lambda c: create_key(c, "a", 60, 1000))
    run(lambda c: create_key(c, "b", 60, 1000))
    run(lambda c: budget.reserve(c, 1, 1000, 1200, 700, DAY))
    with pytest.raises(budget.BudgetExceeded) as over:
        run(lambda c: budget.reserve(c, 2, 1000, 1200, 700, DAY))
    assert over.value.scope == "global"


def test_parallel_reservations_cannot_spend_past_the_limit(db: str) -> None:
    run(lambda c: create_key(c, "app", 60, 1000))

    async def race() -> list[bool]:
        pool = await asyncpg.create_pool(db, min_size=20, max_size=20)

        async def one() -> bool:
            async with pool.acquire() as conn:
                try:
                    await budget.reserve(conn, 1, 1000, 10_000, 100, DAY)
                except budget.BudgetExceeded:
                    return False
                return True

        try:
            return await asyncio.gather(*(one() for _ in range(40)))
        finally:
            await pool.close()

    assert sum(asyncio.run(race())) == 10
    row = run(lambda c: c.fetchrow("SELECT * FROM budget_days WHERE scope = 'key:1'"))
    assert row["reserved_microusd"] == 1000


def test_cli_adds_and_revokes_a_key(
    db: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CITEGATE_DATABASE_URL", db)
    assert db_main(["add-key", "cli", "--rate", "5", "--daily-usd", "0.25"]) == 0
    key = capsys.readouterr().out.strip().splitlines()[-1]
    found = run(lambda c: find_key(c, key))
    assert found is not None and found.rate_per_minute == 5
    assert found.daily_limit_microusd == 250_000
    assert db_main(["add-key", "cli"]) == 1  # the name is taken
    assert db_main(["revoke-key", "cli"]) == 0
    assert run(lambda c: find_key(c, key)) is None


def test_a_pool_connection_left_in_a_transaction_comes_back_rolled_back(db: str) -> None:
    async def check() -> tuple[bool, int]:
        pool = await create_pool(db)
        try:
            async with pool.acquire() as conn:
                tx = conn.transaction()
                await tx.start()
                await conn.execute("CREATE TEMP TABLE left_open (n int)")
            async with pool.acquire() as conn:
                found = await conn.fetchval(
                    "SELECT count(*) FROM pg_tables WHERE tablename = 'left_open'"
                )
                return conn.is_in_transaction(), found
        finally:
            await pool.close()

    assert asyncio.run(check()) == (False, 0)
