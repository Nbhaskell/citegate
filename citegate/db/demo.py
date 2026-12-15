"""Synthetic demo data for the dashboard (D-029): keys, ledger rows and load-test summaries.

Everything here is invented and fixed by a seed, so each run adds the same data; rows that exist
already (same request id or key name) are left alone. No model is called.
"""

import json
import random
from datetime import datetime, timedelta

import asyncpg

from citegate.auth.keys import create_key

KEYS = {"demo-app": 120, "demo-batch": 600, "demo-eval": 60}
LOCAL = "citetune-q4-half-flag4:4b"
HAIKU = "claude-haiku-5-5"
ROWS = 500
DAYS = 7


def _attempt(provider: str, model: str, outcome: str) -> dict[str, str]:
    return {"provider": provider, "model": model, "outcome": outcome}


def make_rows(now: datetime, rng: random.Random) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for i in range(ROWS):
        at = now - timedelta(seconds=rng.uniform(0, DAYS * 86_400))
        row: dict[str, object] = {
            "request_id": f"req_demo_{i:04d}",
            "key": rng.choices(list(KEYS), weights=[5, 3, 2])[0],
            "route": LOCAL,
            "model_answered": None,
            "attempts": [],
            "status": 200,
            "input_tokens": rng.randint(200, 1800),
            "output_tokens": rng.randint(20, 400),
            "cost_microusd": 0,
            "latency_ms": 0,
            "cache_hit": False,
            "created_at": at,
        }
        kind = rng.random()
        if kind < 0.55:  # local model answers
            row.update(
                model_answered=LOCAL,
                attempts=[_attempt("ollama", LOCAL, "ok")],
                latency_ms=rng.randint(700, 4200),
            )
        elif kind < 0.62:  # local model fails, fake provider answers
            outcome = rng.choice(["timeout", "http_500", "ConnectError", "circuit_open"])
            row.update(
                model_answered="fake",
                attempts=[_attempt("ollama", LOCAL, outcome), _attempt("fake", "fake", "ok")],
                cost_microusd=120,
                latency_ms=rng.randint(20_000, 60_000)
                if outcome == "timeout"
                else rng.randint(5, 60),
            )
        elif kind < 0.80:  # fake rule, part of it from the cache
            hit = rng.random() < 0.35
            row.update(
                route="fake",
                model_answered="fake",
                attempts=[] if hit else [_attempt("fake", "fake", "ok")],
                cost_microusd=0 if hit else 120,
                cache_hit=hit,
                latency_ms=rng.randint(2, 9) if hit else rng.randint(4, 25),
            )
        elif kind < 0.93:  # hosted rule (synthetic costs; no hosted call was made)
            tokens_in, tokens_out = row["input_tokens"], row["output_tokens"]
            assert isinstance(tokens_in, int) and isinstance(tokens_out, int)
            row.update(
                route=HAIKU,
                model_answered=HAIKU,
                attempts=[_attempt("anthropic", HAIKU, "ok")],
                cost_microusd=tokens_in // 10 + tokens_out // 2,
                latency_ms=rng.randint(500, 2600),
            )
        else:  # refused or failed
            status = rng.choice([400, 404, 429, 429, 502])
            row.update(
                status=status, input_tokens=0, output_tokens=0, latency_ms=rng.randint(1, 30)
            )
            if status != 502:  # ended before a rule was chosen
                row["route"] = None
            else:
                row["attempts"] = [
                    _attempt("ollama", LOCAL, "timeout"),
                    _attempt("fake", "fake", "http_500"),
                ]
                row["latency_ms"] = rng.randint(6000, 9000)
        rows.append(row)
    return rows


LOAD_TESTS = [
    ("fake-cache-miss", "local", 60, 3000, 0.0, 4.1, 9.8, 17.5, 2.9),
    ("fake-cache-hit", "local", 60, 3000, 0.0, 2.3, 4.6, 8.0, 1.6),
    ("over-limit-key", "local", 30, 900, 0.93, 1.9, 3.7, 6.2, None),
]


async def seed(conn: asyncpg.Connection, now: datetime) -> tuple[int, int]:
    """Add the demo data; returns (new ledger rows, new load tests)."""
    async with conn.transaction():
        ids: dict[str, int] = {}
        for name, rate in KEYS.items():
            found = await conn.fetchval("SELECT id FROM api_keys WHERE name = $1", name)
            if found is None:
                await create_key(conn, name, rate, 100_000)  # the key itself is not kept
                found = await conn.fetchval("SELECT id FROM api_keys WHERE name = $1", name)
            ids[name] = found
        added = 0
        for row in make_rows(now, random.Random(7)):
            status = await conn.execute(
                "INSERT INTO requests (request_id, key_id, route, model_answered, attempts,"
                " status, input_tokens, output_tokens, cost_microusd, latency_ms, cache_hit,"
                " created_at) VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7, $8, $9, $10, $11, $12)"
                " ON CONFLICT (request_id) DO NOTHING",
                row["request_id"],
                ids[str(row["key"])],
                row["route"],
                row["model_answered"],
                json.dumps(row["attempts"]),
                row["status"],
                row["input_tokens"],
                row["output_tokens"],
                row["cost_microusd"],
                row["latency_ms"],
                row["cache_hit"],
                row["created_at"],
            )
            added += status == "INSERT 0 1"
        tests = 0
        if not await conn.fetchval("SELECT count(*) FROM load_tests WHERE synthetic"):
            for i, (name, target, duration, requests, err, p50, p95, p99, over) in enumerate(
                LOAD_TESTS
            ):
                await conn.execute(
                    "INSERT INTO load_tests (name, target, run_at, duration_s, requests,"
                    " error_rate, p50_ms, p95_ms, p99_ms, overhead_p50_ms, synthetic)"
                    " VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, true)",
                    name,
                    target,
                    now - timedelta(days=2, minutes=10 * i),
                    duration,
                    requests,
                    err,
                    p50,
                    p95,
                    p99,
                    over,
                )
                tests += 1
    return added, tests
