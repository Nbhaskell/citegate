"""Exact-match cache in Postgres (docs/TRD.md section 4, D-025).

Only temperature-0 requests on a rule with a TTL are cached. The key is a SHA-256 of the rule
(name and steps, so an edited rule does not serve old answers) and the normalized request:
messages, tools, temperature and max_tokens. `model` is left out (the rule was already chosen
from it), and so are unknown fields such as `user`, which the schema drops. The prompt is never
stored; only the response.
"""

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any

import asyncpg

from citegate.api.schemas import ChatRequest
from citegate.routing.rules import Rule


def cacheable(request: ChatRequest, ttl_s: int) -> bool:
    return ttl_s > 0 and request.temperature == 0


def key(rule: Rule, request: ChatRequest) -> str:
    body = request.model_dump(
        mode="json", include={"messages", "tools", "temperature", "max_tokens"}, exclude_none=True
    )
    steps = [asdict(s) for s in rule.steps]
    text = json.dumps([rule.name, steps, body], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


async def get(conn: asyncpg.Connection, hash_: str, now: datetime) -> dict[str, Any] | None:
    raw = await conn.fetchval(
        "SELECT response FROM cache_entries WHERE hash = $1 AND expires_at > $2", hash_, now
    )
    return json.loads(raw) if raw else None


async def put(
    conn: asyncpg.Connection, hash_: str, response: dict[str, Any], ttl_s: int, now: datetime
) -> None:
    # shortcut: expired rows are replaced on the next store but never deleted; add a cleanup job
    # with the ledger retention.
    await conn.execute(
        "INSERT INTO cache_entries (hash, response, created_at, expires_at)"
        " VALUES ($1, $2::jsonb, $3, $4) ON CONFLICT (hash) DO UPDATE SET"
        " response = EXCLUDED.response, created_at = EXCLUDED.created_at,"
        " expires_at = EXCLUDED.expires_at",
        hash_,
        json.dumps(response),
        now,
        now + timedelta(seconds=ttl_s),
    )
