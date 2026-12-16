"""Write the Phase 8 evaluation rules (docs/DECISIONS.md D-038) into the routes table.

    .venv\\Scripts\\python.exe -m evaluation.routes

Runs in CiteGate's own virtual environment, against CITEGATE_DATABASE_URL. Cache TTL 0, so that
no pass reuses another's answers.
"""

import asyncio
import json

import asyncpg

from citegate.config import Settings

LOCAL = {"provider": "ollama", "model": "citetune-q4-half-flag4:4b", "timeout_s": 20}
HOSTED = {"provider": "anthropic", "model": "claude-haiku-5-5", "timeout_s": 60}
ROUTES = {
    "eval-local": [LOCAL],
    "eval-hosted": [HOSTED],
    "eval-fallback": [LOCAL, HOSTED],
}


async def write(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        for name, steps in ROUTES.items():
            await conn.execute(
                "INSERT INTO routes (name, steps, cache_ttl_s) VALUES ($1, $2, 0)"
                " ON CONFLICT (name) DO UPDATE SET steps = EXCLUDED.steps, cache_ttl_s = 0",
                name,
                json.dumps(steps),
            )
    finally:
        await conn.close()


def main() -> None:
    db = Settings().database_url
    if db is None:
        raise SystemExit("Set CITEGATE_DATABASE_URL.")
    asyncio.run(write(db.get_secret_value()))
    for name, steps in ROUTES.items():
        print(name, " -> ".join(f"{s['model']} ({s['timeout_s']} s)" for s in steps))


if __name__ == "__main__":
    main()
