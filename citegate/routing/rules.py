"""Routing rules from Postgres: a rule is an ordered list of steps (docs/TRD.md section 4)."""

import json
from dataclasses import dataclass

import asyncpg


@dataclass(frozen=True)
class Step:
    provider: str
    model: str
    timeout_s: float


@dataclass(frozen=True)
class Rule:
    name: str
    steps: list[Step]
    cache_ttl_s: int


def _rule(row: asyncpg.Record) -> Rule:
    raw = json.loads(row["steps"])
    steps = [Step(s["provider"], s["model"], float(s["timeout_s"])) for s in raw]
    return Rule(row["name"], steps, row["cache_ttl_s"])


async def choose(conn: asyncpg.Connection, tag: str | None, model: str) -> Rule | None:
    """The tag's rule; without a tag, the rule named like the request's model, else the default
    rule (D-025). An unknown tag gives None: it is never sent to another rule by mistake."""
    if tag is not None:
        row = await conn.fetchrow("SELECT * FROM routes WHERE name = $1", tag)
    else:
        row = await conn.fetchrow(
            "SELECT * FROM routes WHERE name = $1 OR is_default ORDER BY name = $1 DESC LIMIT 1",
            model,
        )
    return _rule(row) if row else None


async def all_rules(conn: asyncpg.Connection) -> list[Rule]:
    return [_rule(r) for r in await conn.fetch("SELECT * FROM routes ORDER BY name")]
