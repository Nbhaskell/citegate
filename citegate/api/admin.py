"""Admin API for the dashboard (docs/TRD.md sections 8 and 12, D-029).

One admin login: the password is checked against an argon2 hash from the settings, and the
session is a signed, HTTP-only cookie (Starlette's SessionMiddleware) that holds only a flag.
Failed logins are limited per client address. Every write checks that the Origin header, when
sent, names this host. Answers hold names, counts, costs and outcomes, never prompt text.
"""

import asyncio
import json
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any
from urllib.parse import urlsplit

import asyncpg
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, Field

from citegate.api.errors import GatewayError
from citegate.auth.keys import create_key, revoke_key
from citegate.config import MICRO, Settings
from citegate.db import DB_ERRORS

SESSION_SECONDS = 8 * 60 * 60  # idle time before a session ends; each response renews it
MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60
PROVIDERS = ("ollama", "fake", "anthropic")
NAME = r"^[A-Za-z0-9._:-]{1,128}$"

hasher = PasswordHasher()


class LoginLimiter:
    """Failed logins per client address: after MAX_FAILURES in WINDOW_SECONDS, refused until
    the oldest failure leaves the window.

    shortcut: in memory and per instance; several Cloud Run instances would need it in Postgres.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.failures: dict[str, deque[float]] = {}

    def blocked(self, client: str) -> bool:
        now = self.clock()
        for key in list(self.failures):
            failures = self.failures[key]
            while failures and failures[0] <= now - WINDOW_SECONDS:
                failures.popleft()
            if not failures:
                del self.failures[key]
        return len(self.failures.get(client, ())) >= MAX_FAILURES

    def fail(self, client: str) -> None:
        self.failures.setdefault(client, deque()).append(self.clock())


class Login(BaseModel):
    password: str = Field(max_length=1024)


class SessionOut(BaseModel):
    logged_in: bool


class Bucket(BaseModel):
    start: datetime
    requests: int
    errors: int
    cost_microusd: int


class Group(BaseModel):
    name: str
    requests: int
    errors: int
    cost_microusd: int
    p95_latency_ms: float | None


class Overview(BaseModel):
    hours: int
    requests: int
    errors: int
    cost_microusd: int
    cache_hits: int
    fallbacks: int
    p50_latency_ms: float | None
    p95_latency_ms: float | None
    by_model: list[Group]
    by_key: list[Group]
    series: list[Bucket]


class AttemptOut(BaseModel):
    provider: str
    model: str
    outcome: str


class RequestRow(BaseModel):
    id: int
    request_id: str
    key: str
    route: str | None
    model_answered: str | None
    status: int
    input_tokens: int
    output_tokens: int
    cost_microusd: int
    latency_ms: int
    cache_hit: bool
    attempts: list[AttemptOut]
    created_at: datetime


class RequestPage(BaseModel):
    rows: list[RequestRow]
    next_before: int | None


class KeyOut(BaseModel):
    name: str
    rate_per_minute: int
    daily_limit_microusd: int
    created_at: datetime
    revoked_at: datetime | None
    requests_24h: int
    cost_today_microusd: int


class KeyIn(BaseModel):
    name: str = Field(pattern=NAME)
    rate_per_minute: int = Field(ge=1, le=100_000)
    daily_limit_usd: Decimal = Field(ge=0, le=1000, decimal_places=6)


class KeyCreated(BaseModel):
    name: str
    key: str  # shown once


class StepIO(BaseModel):
    provider: str
    model: str = Field(min_length=1, max_length=128)
    timeout_s: float = Field(gt=0, le=600)


class RouteIn(BaseModel):
    steps: list[StepIO] = Field(min_length=1, max_length=5)
    cache_ttl_s: int = Field(ge=0, le=86_400)
    is_default: bool = False


class RouteOut(RouteIn):
    name: str


class LoadTest(BaseModel):
    id: int
    name: str
    target: str
    run_at: datetime
    duration_s: int
    requests: int
    error_rate: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    overhead_p50_ms: float | None
    synthetic: bool


def not_logged_in() -> GatewayError:
    return GatewayError(401, "not_logged_in", "Log in first.")


def same_origin(request: Request) -> None:
    """Writes from another site are refused (CSRF), as in CiteFlow."""
    origin = request.headers.get("origin")
    if origin is not None and urlsplit(origin).netloc != request.headers.get("host"):
        raise GatewayError(403, "bad_origin", "Requests from other sites are refused.")


def client_address(request: Request, deployed: bool) -> str:
    """Behind Cloud Run, request.client is Google's front end, which appends the caller's
    address as the last X-Forwarded-For entry; earlier entries come from the caller and can lie.

    shortcut: right only on the direct run.app address; behind a load balancer the last entry is
    the balancer, so count trusted hops if one is added."""
    forwarded = request.headers.get("x-forwarded-for")
    if deployed and forwarded:
        return forwarded.rsplit(",", 1)[-1].strip()
    return request.client.host if request.client else "unknown"


def require_admin(request: Request) -> None:
    if request.session.get("admin") is not True:
        request.session.clear()
        raise not_logged_in()


def router(settings: Settings, pool: Callable[[], asyncpg.Pool]) -> APIRouter:
    limiter = LoginLimiter()
    api = APIRouter(prefix="/api/admin")
    session = [Depends(require_admin)]
    write = [Depends(same_origin), Depends(require_admin)]

    async def connection() -> AsyncIterator[asyncpg.Connection]:
        try:
            async with pool().acquire() as conn:
                yield conn
        except DB_ERRORS:
            raise GatewayError(
                503, "database_unavailable", "The database cannot be reached."
            ) from None

    Conn = Annotated[asyncpg.Connection, Depends(connection)]

    @api.post("/login", dependencies=[Depends(same_origin)])
    async def login(body: Login, request: Request) -> SessionOut:
        if settings.admin_password_hash is None:
            raise GatewayError(
                503,
                "admin_not_configured",
                "Set CITEGATE_ADMIN_PASSWORD_HASH to use the dashboard.",
            )
        client = client_address(request, settings.deployed)
        if limiter.blocked(client):
            raise GatewayError(429, "too_many_attempts", "Too many failed logins. Try again later.")
        try:
            # about 45 ms of CPU: in a thread, so /v1 traffic does not wait for it
            ok: bool = await asyncio.to_thread(
                hasher.verify, settings.admin_password_hash.get_secret_value(), body.password
            )
        except (VerificationError, InvalidHashError):
            ok = False
        if not ok:
            limiter.fail(client)
            raise GatewayError(401, "login_failed", "The password is wrong.")
        request.session.clear()
        request.session["admin"] = True
        return SessionOut(logged_in=True)

    @api.post("/logout", status_code=204, dependencies=[Depends(same_origin)])
    async def logout(request: Request) -> Response:
        request.session.clear()
        return Response(status_code=204)

    @api.get("/session", dependencies=session)
    async def current() -> SessionOut:
        return SessionOut(logged_in=True)

    @api.get("/overview", dependencies=session)
    async def overview(conn: Conn, hours: Annotated[int, Query(ge=1, le=720)] = 24) -> Overview:
        since = f"now() - make_interval(hours => {hours})"  # hours is a checked int
        fallback = (
            "model_answered IS NOT NULL AND EXISTS (SELECT 1 FROM jsonb_array_elements(attempts) a"
            " WHERE a->>'outcome' NOT IN ('ok', 'hosted_off'))"
        )
        totals = await conn.fetchrow(
            "SELECT count(*) AS requests, count(*) FILTER (WHERE status >= 400) AS errors,"
            " coalesce(sum(cost_microusd), 0)::bigint AS cost,"
            " count(*) FILTER (WHERE cache_hit) AS cache_hits,"
            f" count(*) FILTER (WHERE {fallback}) AS fallbacks,"
            " percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50,"
            " percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95"
            f" FROM requests WHERE created_at > {since}"
        )
        group = (
            "SELECT {name} AS name, count(*) AS requests,"
            " count(*) FILTER (WHERE r.status >= 400) AS errors,"
            " coalesce(sum(r.cost_microusd), 0)::bigint AS cost,"
            " percentile_cont(0.95) WITHIN GROUP (ORDER BY r.latency_ms) AS p95"
            " FROM requests r JOIN api_keys k ON k.id = r.key_id"
            f" WHERE r.created_at > {since} GROUP BY 1 ORDER BY requests DESC, name"
        )
        by_model = await conn.fetch(group.format(name="coalesce(r.model_answered, 'none')"))
        by_key = await conn.fetch(group.format(name="k.name"))
        series = await conn.fetch(
            "SELECT date_trunc('hour', created_at) AS start, count(*) AS requests,"
            " count(*) FILTER (WHERE status >= 400) AS errors,"
            " coalesce(sum(cost_microusd), 0)::bigint AS cost"
            f" FROM requests WHERE created_at > {since} GROUP BY 1 ORDER BY 1"
        )

        def groups(rows: list[asyncpg.Record]) -> list[Group]:
            return [
                Group(
                    name=r["name"],
                    requests=r["requests"],
                    errors=r["errors"],
                    cost_microusd=r["cost"],
                    p95_latency_ms=r["p95"],
                )
                for r in rows
            ]

        assert totals is not None
        return Overview(
            hours=hours,
            requests=totals["requests"],
            errors=totals["errors"],
            cost_microusd=totals["cost"],
            cache_hits=totals["cache_hits"],
            fallbacks=totals["fallbacks"],
            p50_latency_ms=totals["p50"],
            p95_latency_ms=totals["p95"],
            by_model=groups(by_model),
            by_key=groups(by_key),
            series=[
                Bucket(
                    start=r["start"],
                    requests=r["requests"],
                    errors=r["errors"],
                    cost_microusd=r["cost"],
                )
                for r in series
            ],
        )

    def request_row(r: asyncpg.Record) -> RequestRow:
        fields: dict[str, Any] = dict(r)
        fields["attempts"] = json.loads(fields["attempts"])
        return RequestRow(**fields)

    REQUEST_SQL = (
        "SELECT r.id, r.request_id, k.name AS key, r.route, r.model_answered, r.status,"
        " r.input_tokens, r.output_tokens, r.cost_microusd, r.latency_ms, r.cache_hit,"
        " r.attempts, r.created_at FROM requests r JOIN api_keys k ON k.id = r.key_id"
    )

    @api.get("/requests", dependencies=session)
    async def requests(
        conn: Conn,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        before: Annotated[int | None, Query(ge=1)] = None,
        key: Annotated[str | None, Query(max_length=128)] = None,
        outcome: Annotated[str | None, Query(pattern="^(ok|error)$")] = None,
    ) -> RequestPage:
        rows = await conn.fetch(
            # newest first by time; `before` is the id of the last row of the page before
            REQUEST_SQL + " WHERE ($1::bigint IS NULL OR (r.created_at, r.id) <"
            " (SELECT created_at, id FROM requests WHERE id = $1))"
            " AND ($2::text IS NULL OR k.name = $2)"
            " AND ($3::text IS NULL OR ($3 = 'error') = (r.status >= 400))"
            " ORDER BY r.created_at DESC, r.id DESC LIMIT $4",
            before,
            key,
            outcome,
            limit + 1,
        )
        more = len(rows) > limit
        page = [request_row(r) for r in rows[:limit]]
        return RequestPage(rows=page, next_before=page[-1].id if more else None)

    @api.get("/requests/{request_id}", dependencies=session)
    async def one_request(request_id: int, conn: Conn) -> RequestRow:
        row = await conn.fetchrow(REQUEST_SQL + " WHERE r.id = $1", request_id)
        if row is None:
            raise GatewayError(404, "not_found", "No request with this id.")
        return request_row(row)

    @api.get("/keys", dependencies=session)
    async def keys(conn: Conn) -> list[KeyOut]:
        rows = await conn.fetch(
            "SELECT k.name, k.rate_per_minute, k.daily_limit_microusd, k.created_at,"
            " k.revoked_at,"
            " (SELECT count(*) FROM requests r WHERE r.key_id = k.id"
            "   AND r.created_at > now() - interval '24 hours') AS requests_24h,"
            " (SELECT coalesce(sum(r.cost_microusd), 0)::bigint FROM requests r"
            "   WHERE r.key_id = k.id AND r.created_at >= date_trunc('day', now() AT TIME ZONE"
            "   'UTC') AT TIME ZONE 'UTC') AS cost_today_microusd"
            " FROM api_keys k ORDER BY k.revoked_at IS NOT NULL, k.name"
        )
        return [KeyOut(**dict(r)) for r in rows]

    @api.post("/keys", status_code=201, dependencies=write)
    async def add_key(body: KeyIn, conn: Conn) -> KeyCreated:
        try:
            key = await create_key(
                conn, body.name, body.rate_per_minute, int(body.daily_limit_usd * MICRO)
            )
        except asyncpg.UniqueViolationError:
            raise GatewayError(409, "key_exists", "A key with this name exists already.") from None
        return KeyCreated(name=body.name, key=key)

    @api.delete("/keys/{name}", status_code=204, dependencies=write)
    async def delete_key(name: str, conn: Conn) -> Response:
        if not await revoke_key(conn, name):
            raise GatewayError(404, "not_found", "No active key with this name.")
        return Response(status_code=204)

    @api.get("/routes", dependencies=session)
    async def routes(conn: Conn) -> list[RouteOut]:
        rows = await conn.fetch("SELECT * FROM routes ORDER BY is_default DESC, name")
        return [
            RouteOut(
                name=r["name"],
                steps=json.loads(r["steps"]),
                cache_ttl_s=r["cache_ttl_s"],
                is_default=r["is_default"],
            )
            for r in rows
        ]

    @api.put("/routes/{name}", dependencies=write)
    async def put_route(
        name: Annotated[str, Path(pattern=NAME)], body: RouteIn, conn: Conn
    ) -> RouteOut:
        unknown = [s.provider for s in body.steps if s.provider not in PROVIDERS]
        if unknown:
            raise GatewayError(400, "unknown_provider", "Providers: " + ", ".join(PROVIDERS) + ".")
        async with conn.transaction():
            was_default = await conn.fetchval("SELECT is_default FROM routes WHERE name = $1", name)
            if was_default and not body.is_default:
                raise GatewayError(409, "default_required", "Make another rule the default first.")
            if body.is_default:
                await conn.execute("UPDATE routes SET is_default = false WHERE name <> $1", name)
            await conn.execute(
                "INSERT INTO routes (name, steps, cache_ttl_s, is_default)"
                " VALUES ($1, $2::jsonb, $3, $4) ON CONFLICT (name) DO UPDATE SET"
                " steps = excluded.steps, cache_ttl_s = excluded.cache_ttl_s,"
                " is_default = excluded.is_default",
                name,
                json.dumps([s.model_dump() for s in body.steps]),
                body.cache_ttl_s,
                body.is_default,
            )
        return RouteOut(name=name, **body.model_dump())

    @api.get("/loadtests", dependencies=session)
    async def loadtests(conn: Conn) -> list[LoadTest]:
        rows = await conn.fetch("SELECT * FROM load_tests ORDER BY run_at DESC, id DESC")
        return [LoadTest(**dict(r)) for r in rows]

    return api
