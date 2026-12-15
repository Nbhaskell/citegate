"""Usage ledger: one `requests` row per routed request, with no prompt or response text."""

import json
from dataclasses import asdict, dataclass, field
from typing import Any

import asyncpg


@dataclass
class Entry:
    request_id: str
    key_id: int
    route: str | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)
    status: int = 500
    model_answered: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_microusd: int = 0
    latency_ms: int = 0
    cache_hit: bool = False


async def record(conn: asyncpg.Connection, entry: Entry) -> None:
    row = asdict(entry)
    row["attempts"] = json.dumps(row["attempts"])
    columns = list(row)
    await conn.execute(
        f"INSERT INTO requests ({', '.join(columns)}) VALUES"
        f" ({', '.join(f'${i}' for i in range(1, len(columns) + 1))})",
        *row.values(),
    )
