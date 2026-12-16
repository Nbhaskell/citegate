"""Write the Phase 8 evaluation rules (docs/DECISIONS.md D-038) into the routes table.

    .venv\\Scripts\\python.exe -m evaluation.routes [--local-model NAME] [--local-timeout S]

`--local-model` replaces the local step's model (any model Ollama serves, or `fake` for the fake
provider), and `--local-timeout` its timeout (a larger model needs more than 20 s per call), for
a rebuild without the CiteTune model. The recorded rules use the defaults.

Runs in CiteGate's own virtual environment, against CITEGATE_DATABASE_URL. Cache TTL 0, so that
no pass reuses another's answers.
"""

import argparse
import asyncio
import json
from typing import Any

import asyncpg

from citegate.config import Settings

LOCAL: dict[str, Any] = {
    "provider": "ollama",
    "model": "citetune-q4-half-flag4:4b",
    "timeout_s": 20,
}
HOSTED: dict[str, Any] = {"provider": "anthropic", "model": "claude-haiku-5-5", "timeout_s": 60}
ROUTES = {
    "eval-local": [LOCAL],
    "eval-hosted": [HOSTED],
    "eval-fallback": [LOCAL, HOSTED],
}


def routes(
    local_model: str = LOCAL["model"], local_timeout: float = LOCAL["timeout_s"]
) -> dict[str, list[dict[str, Any]]]:
    """The D-038 rules, with another local model or timeout if one is given."""
    provider = "fake" if local_model == "fake" else "ollama"
    local = LOCAL | {"provider": provider, "model": local_model, "timeout_s": local_timeout}
    return {name: [local if s is LOCAL else s for s in steps] for name, steps in ROUTES.items()}


async def write(url: str, chosen: dict[str, list[dict[str, Any]]]) -> None:
    conn = await asyncpg.connect(url)
    try:
        for name, steps in chosen.items():
            await conn.execute(
                "INSERT INTO routes (name, steps, cache_ttl_s) VALUES ($1, $2, 0)"
                " ON CONFLICT (name) DO UPDATE SET steps = EXCLUDED.steps, cache_ttl_s = 0",
                name,
                json.dumps(steps),
            )
    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m evaluation.routes")
    parser.add_argument("--local-model", default=LOCAL["model"])
    parser.add_argument("--local-timeout", type=float, default=LOCAL["timeout_s"])
    args = parser.parse_args()
    chosen = routes(args.local_model, args.local_timeout)
    db = Settings().database_url
    if db is None:
        raise SystemExit("Set CITEGATE_DATABASE_URL.")
    asyncio.run(write(db.get_secret_value(), chosen))
    for name, steps in chosen.items():
        print(name, " -> ".join(f"{s['model']} ({s['timeout_s']} s)" for s in steps))


if __name__ == "__main__":
    main()
