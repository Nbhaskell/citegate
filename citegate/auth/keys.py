"""API keys: random, shown once, stored only as a SHA-256 hash (rule 3).

A key has 256 random bits, so a plain SHA-256 is enough: a slow password hash protects
guessable secrets, and these cannot be guessed.
"""

import hashlib
import secrets
from dataclasses import dataclass

import asyncpg

PREFIX = "cg_"


@dataclass(frozen=True)
class ApiKey:
    id: int
    name: str
    rate_per_minute: int
    daily_limit_microusd: int


def new_key() -> str:
    return PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


async def create_key(
    conn: asyncpg.Connection, name: str, rate_per_minute: int, daily_limit_microusd: int
) -> str:
    """Store a new key and return it. This is the only time the key itself exists."""
    key = new_key()
    await conn.execute(
        "INSERT INTO api_keys (name, key_hash, rate_per_minute, daily_limit_microusd)"
        " VALUES ($1, $2, $3, $4)",
        name,
        hash_key(key),
        rate_per_minute,
        daily_limit_microusd,
    )
    return key


async def revoke_key(conn: asyncpg.Connection, name: str) -> bool:
    status: str = await conn.execute(
        "UPDATE api_keys SET revoked_at = now() WHERE name = $1 AND revoked_at IS NULL", name
    )
    return status == "UPDATE 1"


async def find_key(conn: asyncpg.Connection, key: str) -> ApiKey | None:
    row = await conn.fetchrow(
        "SELECT id, name, rate_per_minute, daily_limit_microusd FROM api_keys"
        " WHERE key_hash = $1 AND revoked_at IS NULL",
        hash_key(key),
    )
    return ApiKey(**dict(row)) if row else None
