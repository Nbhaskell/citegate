"""Spending budget per key and global, per UTC day (docs/TRD.md section 4, rule 1).

Before a hosted call its maximum cost is reserved against both budgets in one transaction, with
the rows locked, so parallel requests cannot spend past a limit. After the call the reservation
is settled: it is released and the real cost is added to the spend. The reservation is the
control: a real cost above it (an estimate that was too low) is recorded as it is.

shortcut: a reservation whose process stops before settle stays held until the UTC day ends (less
spend allowed, never more); release stale reservations when the ledger lands in Phase 4.
"""

from dataclasses import dataclass
from datetime import date

import asyncpg

GLOBAL = "global"


class BudgetExceeded(Exception):
    def __init__(self, scope: str) -> None:
        super().__init__(scope)
        self.scope = "global" if scope == GLOBAL else "key"


@dataclass(frozen=True)
class Reservation:
    day: date
    scopes: list[str]
    amount_microusd: int


def key_scope(key_id: int) -> str:
    return f"key:{key_id}"


async def reserve(
    conn: asyncpg.Connection,
    key_id: int,
    key_limit_microusd: int,
    global_limit_microusd: int,
    amount_microusd: int,
    day: date,
) -> Reservation:
    limits = {GLOBAL: global_limit_microusd, key_scope(key_id): key_limit_microusd}
    scopes = sorted(limits)  # always locked in the same order, so two requests never deadlock
    async with conn.transaction():
        await conn.executemany(
            "INSERT INTO budget_days (scope, day) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            [(s, day) for s in scopes],
        )
        rows = await conn.fetch(
            "SELECT scope, reserved_microusd + spent_microusd AS used FROM budget_days"
            " WHERE day = $1 AND scope = ANY($2::text[]) ORDER BY scope FOR UPDATE",
            day,
            scopes,
        )
        for row in rows:
            if row["used"] + amount_microusd > limits[row["scope"]]:
                raise BudgetExceeded(row["scope"])
        await conn.execute(
            "UPDATE budget_days SET reserved_microusd = reserved_microusd + $3"
            " WHERE day = $1 AND scope = ANY($2::text[])",
            day,
            scopes,
            amount_microusd,
        )
    return Reservation(day, scopes, amount_microusd)


async def settle(conn: asyncpg.Connection, reservation: Reservation, spent_microusd: int) -> None:
    await conn.execute(
        "UPDATE budget_days SET reserved_microusd = reserved_microusd - $3,"
        " spent_microusd = spent_microusd + $4 WHERE day = $1 AND scope = ANY($2::text[])",
        reservation.day,
        reservation.scopes,
        reservation.amount_microusd,
        spent_microusd,
    )


async def spent_today(conn: asyncpg.Connection, day: date) -> int:
    value: int | None = await conn.fetchval(
        "SELECT spent_microusd FROM budget_days WHERE scope = $1 AND day = $2", GLOBAL, day
    )
    return value or 0
