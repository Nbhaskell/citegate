"""Postgres access with asyncpg (D-021): the connection pool and the SQL migrations."""

from pathlib import Path

import asyncpg

MIGRATIONS = Path(__file__).parent / "migrations"
MIGRATION_LOCK = 0x43_47_44_42  # any fixed number; one migrate at a time across instances


DB_ERRORS = (OSError, asyncpg.PostgresError, asyncpg.InterfaceError)


async def rollback_only(conn: asyncpg.Connection) -> None:
    """Pool reset: the gateway keeps no session state (no LISTEN, SET or session locks), so the
    default reset query is one wasted round trip per acquire (22 ms to Neon, D-035)."""
    if conn.is_in_transaction():
        await conn.execute("ROLLBACK")


async def create_pool(url: str) -> asyncpg.Pool:
    # min_size=0: no connection at startup, so the API starts and reports a database outage.
    return await asyncpg.create_pool(url, min_size=0, max_size=10, reset=rollback_only)


async def migrate(conn: asyncpg.Connection) -> list[str]:
    """Apply the migration files not applied yet, in name order, in one transaction."""
    applied: list[str] = []
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", MIGRATION_LOCK)
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.stem not in done:
                await conn.execute(path.read_text(encoding="utf-8"))
                await conn.execute("INSERT INTO schema_migrations (version) VALUES ($1)", path.stem)
                applied.append(path.stem)
    return applied
