"""Rate limit: a fixed one-minute window counter per key in Postgres (docs/TRD.md section 4).

shortcut: old windows are never deleted (one small row per key per busy minute); add a cleanup
when the ledger gets its retention job.
"""

import math
from datetime import datetime

import asyncpg

WINDOW_S = 60


async def hit(conn: asyncpg.Connection, key_id: int, limit: int, now: datetime) -> int | None:
    """Count one request. Over the limit: the seconds until the window ends, else None."""
    window = now.replace(second=0, microsecond=0)
    count: int = await conn.fetchval(
        "INSERT INTO rate_windows (key_id, window_start, count) VALUES ($1, $2, 1)"
        " ON CONFLICT (key_id, window_start) DO UPDATE SET count = rate_windows.count + 1"
        " RETURNING count",
        key_id,
        window,
    )
    if count <= limit:
        return None
    return max(1, math.ceil(WINDOW_S - (now - window).total_seconds()))
