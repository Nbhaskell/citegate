"""HTTP API (docs/TRD.md section 8): /api/status and the OpenAI-compatible /v1 routes."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated

import anthropic
import asyncpg
import httpx2
from fastapi import Depends, FastAPI, Request, Response
from pydantic import BaseModel

from citegate import __version__, cache, ledger
from citegate.api import errors
from citegate.api.errors import Attempt, ErrorBody, GatewayError
from citegate.api.schemas import ChatRequest, ChatResponse, Choice, ModelCard, ModelList, Usage
from citegate.auth.keys import ApiKey, find_key
from citegate.config import MICRO, Settings
from citegate.db import DB_ERRORS, create_pool
from citegate.limits import budget, rate
from citegate.providers.anthropic import AnthropicProvider
from citegate.providers.base import Provider, ProviderError, RequestRefused
from citegate.providers.fake import FakeProvider
from citegate.providers.ollama import OllamaProvider
from citegate.routing import rules, validate
from citegate.routing.circuit import CircuitBreaker
from citegate.routing.rules import Rule, Step

# No login exists until Phase 5, so the API listens on this machine only.
HOST = "127.0.0.1"
PORT = 8500

MODEL_HEADER = "X-CiteGate-Model"
COST_HEADER = "X-CiteGate-Cost-Microusd"
TAG_HEADER = "X-CiteGate-Tag"
# Names of the rules that migration 002 adds (D-025).
LOCAL_MODEL = "citetune-q4-half-flag4:4b"
HOSTED_MODEL = "claude-haiku-5-5"
log = logging.getLogger(__name__)


class Status(BaseModel):
    """What the service can say about itself. `None` means not reported yet: that part is
    built in a later phase, so it is not claimed to be working."""

    service: str
    version: str
    allow_hosted: bool
    synthetic_data: bool
    providers: list[str] | None
    database: str | None
    tracing: str | None
    spend_usd_today: str | None


ERRORS: dict[int | str, dict[str, object]] = {
    s: {"model": ErrorBody} for s in (400, 401, 402, 403, 404, 429, 500, 502, 503)
}


def utc_now() -> datetime:
    return datetime.now(UTC)


def create_app(
    settings: Settings,
    providers: dict[str, Provider] | None = None,
    breaker: CircuitBreaker | None = None,
) -> FastAPI:
    circuit = breaker or CircuitBreaker()
    client = httpx2.AsyncClient() if providers is None else None
    pool: asyncpg.Pool | None = None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        nonlocal pool
        if settings.database_url is not None:
            pool = await create_pool(settings.database_url.get_secret_value())
        try:
            yield
        finally:
            if pool is not None:
                await pool.close()
            if client is not None:
                await client.aclose()

    app = FastAPI(title="CiteGate API", version=__version__, lifespan=lifespan)
    errors.install(app)
    if client is not None:
        providers = {"ollama": OllamaProvider(settings.ollama_url, client), "fake": FakeProvider()}
        if settings.allow_hosted:
            key = settings.anthropic_api_key
            sdk = anthropic.AsyncAnthropic(api_key=key.get_secret_value() if key else None)
            providers["anthropic"] = AnthropicProvider(sdk, allow_hosted=True)
    assert providers is not None

    def db() -> asyncpg.Pool:
        if pool is None:
            raise GatewayError(503, "database_not_configured", "Set CITEGATE_DATABASE_URL.")
        return pool

    def unavailable() -> GatewayError:
        return GatewayError(503, "database_unavailable", "The database cannot be reached.")

    async def authenticate(request: Request) -> ApiKey:
        """Key check (401), before the body is checked."""
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        try:
            async with db().acquire() as conn:
                key = await find_key(conn, token.strip()) if scheme.lower() == "bearer" else None
        except DB_ERRORS:
            raise unavailable() from None
        if key is None:
            raise GatewayError(
                401,
                "invalid_api_key",
                "Missing, unknown or revoked API key.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return key

    async def limit_rate(key: ApiKey) -> None:
        """Rate limit (429), after the body is checked (docs/TRD.md section 4)."""
        try:
            async with db().acquire() as conn:
                wait = await rate.hit(conn, key.id, key.rate_per_minute, utc_now())
        except DB_ERRORS:
            raise unavailable() from None
        if wait is not None:
            raise GatewayError(
                429, "rate_limited", "Too many requests.", headers={"Retry-After": str(wait)}
            )

    Key = Annotated[ApiKey, Depends(authenticate)]

    @app.get("/api/status")
    async def status() -> Status:
        database = spend = None
        if pool is not None:
            try:
                async with pool.acquire() as conn:
                    micro = await budget.spent_today(conn, utc_now().date())
                database, spend = "ok", str(Decimal(micro) / MICRO)
            except DB_ERRORS:
                database = "error"
        return Status(
            service="citegate",
            version=__version__,
            allow_hosted=settings.allow_hosted,
            synthetic_data=True,
            providers=None,
            database=database,
            tracing=None,
            spend_usd_today=spend,
        )

    def usable(step: Step) -> bool:
        provider = providers.get(step.provider)
        return provider is not None and (settings.allow_hosted or not provider.hosted)

    @app.get("/v1/models", responses=ERRORS)
    async def models(key: Key) -> ModelList:
        """The rules a request can name in `model`, with the provider of the first usable step."""
        await limit_rate(key)
        try:
            async with db().acquire() as conn:
                found = await rules.all_rules(conn)
        except DB_ERRORS:
            raise unavailable() from None
        return ModelList(
            data=[
                ModelCard(id=r.name, owned_by=next(s.provider for s in r.steps if usable(s)))
                for r in found
                if any(usable(s) for s in r.steps)
            ]
        )

    async def attempt(
        step: Step, body: ChatRequest, key: ApiKey, entry: ledger.Entry
    ) -> ChatResponse | str:
        """One step: the response, or the outcome that sends the request to the next step.
        Budget and refusal errors end the request (docs/TRD.md section 4)."""
        provider = providers[step.provider]
        reservation = None
        spent = 0
        try:
            if provider.hosted:
                amount = provider.max_cost_microusd(body, step.model)
                try:
                    async with db().acquire() as conn:
                        reservation = await budget.reserve(
                            conn,
                            key.id,
                            key.daily_limit_microusd,
                            settings.global_daily_limit_microusd,
                            amount,
                            utc_now().date(),
                        )
                except DB_ERRORS:
                    raise unavailable() from None
                spent = reservation.amount_microusd  # counted in full unless the call says less
            async with asyncio.timeout(step.timeout_s):
                done = await provider.complete(body, step.model, step.timeout_s)
            spent = done.cost_microusd
        except budget.BudgetExceeded as over:
            raise GatewayError(
                402, "budget_exceeded", f"Not enough {over.scope} budget left today."
            ) from None
        except RequestRefused as refused:
            spent = 0  # refused before any network call
            raise GatewayError(refused.status, refused.code, refused.message) from None
        except GatewayError:
            raise
        except Exception as failure:
            # A call that may have been billed counts its whole reservation as spent. An
            # unexpected error is a provider failure too: logged by type only, never its text.
            circuit.failure(step.provider)
            if isinstance(failure, ProviderError):
                return str(failure)
            if isinstance(failure, TimeoutError):
                return "timeout"
            log.error("provider %s raised %s", step.provider, type(failure).__name__)
            return type(failure).__name__
        finally:
            entry.cost_microusd += spent
            if reservation is not None:
                try:
                    async with db().acquire() as conn:
                        await budget.settle(conn, reservation, spent)
                except DB_ERRORS as failure:
                    # The reservation stays held: a safe overestimate. The answer still goes out.
                    log.error("budget settle failed: %s", type(failure).__name__)
        circuit.success(step.provider)  # the provider answered, even if the answer is unusable
        entry.input_tokens += done.input_tokens
        entry.output_tokens += done.output_tokens
        problem = validate.problem(body, done)
        if problem:
            return problem
        entry.model_answered = step.model
        return ChatResponse(
            id="chatcmpl-" + entry.request_id.removeprefix("req_"),
            created=int(time.time()),
            model=step.model,
            choices=[Choice(message=done.message, finish_reason=done.finish_reason)],
            usage=Usage(
                prompt_tokens=done.input_tokens,
                completion_tokens=done.output_tokens,
                total_tokens=done.input_tokens + done.output_tokens,
            ),
        )

    async def run_rule(
        rule: Rule, body: ChatRequest, key: ApiKey, entry: ledger.Entry
    ) -> ChatResponse:
        hash_ = cache.key(rule, body) if cache.cacheable(body, rule.cache_ttl_s) else None
        if hash_:
            try:
                async with db().acquire() as conn:
                    hit = await cache.get(conn, hash_, utc_now())
            except DB_ERRORS:
                raise unavailable() from None
            if hit:
                entry.cache_hit = True
                entry.model_answered = hit["model"]
                hit.update(id="chatcmpl-" + entry.request_id.removeprefix("req_"))
                hit.update(created=int(time.time()))
                return ChatResponse.model_validate(hit)
        attempts: list[Attempt] = []
        for step in rule.steps:
            if not usable(step):
                outcome = "hosted_off"
            elif not circuit.allow(step.provider):
                outcome = "circuit_open"
            else:
                trial = step.provider in circuit.trial  # this request holds the half-open trial
                try:
                    result = await attempt(step, body, key, entry)
                except GatewayError as stop:
                    attempts.append(
                        Attempt(provider=step.provider, model=step.model, outcome=stop.code)
                    )
                    entry.attempts = [a.model_dump() for a in attempts]
                    raise
                finally:
                    if trial:
                        circuit.release(step.provider)
                if isinstance(result, ChatResponse):
                    attempts.append(Attempt(provider=step.provider, model=step.model, outcome="ok"))
                    entry.attempts = [a.model_dump() for a in attempts]
                    if hash_:
                        try:
                            async with db().acquire() as conn:
                                dump = result.model_dump(mode="json")
                                await cache.put(conn, hash_, dump, rule.cache_ttl_s, utc_now())
                        except DB_ERRORS as failure:
                            log.error("cache store failed: %s", type(failure).__name__)
                    return result
                outcome = result
            attempts.append(Attempt(provider=step.provider, model=step.model, outcome=outcome))
        entry.attempts = [a.model_dump() for a in attempts]
        if all(a.outcome == "hosted_off" for a in attempts):
            raise GatewayError(403, "hosted_not_allowed", "Hosted models are off.")
        raise GatewayError(502, "all_models_failed", "Every model in the route failed.", attempts)

    @app.post("/v1/chat/completions", responses=ERRORS)
    async def chat_completions(
        body: ChatRequest, request: Request, response: Response, key: Key
    ) -> ChatResponse:
        if body.stream:
            raise GatewayError(400, "stream_not_supported", "Streaming is not supported.")
        await limit_rate(key)
        started = time.monotonic()
        tag = request.headers.get(TAG_HEADER)
        try:
            async with db().acquire() as conn:
                rule = await rules.choose(conn, tag, body.model)
        except DB_ERRORS:
            raise unavailable() from None
        if rule is None:
            if tag is not None:
                raise GatewayError(404, "route_not_found", f"Unknown {TAG_HEADER} rule.")
            raise GatewayError(404, "model_not_found", "Unknown model; see GET /v1/models.")
        entry = ledger.Entry(request.state.request_id, key.id, rule.name)
        try:
            answer = await run_rule(rule, body, key, entry)
            entry.status = 200
        except GatewayError as failure:
            entry.status = failure.status
            raise
        finally:
            entry.latency_ms = int((time.monotonic() - started) * 1000)
            try:
                async with db().acquire() as conn:
                    await ledger.record(conn, entry)
            except DB_ERRORS as failure:
                log.error("ledger write failed: %s", type(failure).__name__)
        response.headers[MODEL_HEADER] = answer.model
        response.headers[COST_HEADER] = str(entry.cost_microusd)
        return answer

    return app
