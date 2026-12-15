"""HTTP API (docs/TRD.md section 8): /api/status and the OpenAI-compatible /v1 routes."""

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx2
from fastapi import FastAPI, Request, Response
from pydantic import BaseModel

from citegate import __version__
from citegate.api import errors
from citegate.api.errors import Attempt, ErrorBody, GatewayError
from citegate.api.schemas import ChatRequest, ChatResponse, Choice, ModelCard, ModelList, Usage
from citegate.config import Settings
from citegate.providers.base import Provider, ProviderError, RequestRefused
from citegate.providers.fake import FakeProvider
from citegate.providers.ollama import OllamaProvider

# No keys or login exist until Phases 2 and 5, so the API listens on this machine only.
HOST = "127.0.0.1"
PORT = 8500

MODEL_HEADER = "X-CiteGate-Model"
COST_HEADER = "X-CiteGate-Cost-Microusd"
LOCAL_MODEL = "citetune-q4-half-flag4:4b"


@dataclass(frozen=True)
class Step:
    provider: str
    model: str
    timeout_s: float


# Phase 1's one fixed route; the request's `model` picks the step. There is no hosted step:
# a hosted call must reserve its cost against a budget, and budgets come in Phase 2.
ROUTE: dict[str, Step] = {
    LOCAL_MODEL: Step("ollama", LOCAL_MODEL, 600.0),  # a long agent turn on a local GPU
    "fake": Step("fake", "fake", 30.0),
}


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
    s: {"model": ErrorBody} for s in (400, 403, 404, 500, 502)
}


def create_app(settings: Settings, providers: dict[str, Provider] | None = None) -> FastAPI:
    client = httpx2.AsyncClient() if providers is None else None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        if client is not None:
            await client.aclose()

    app = FastAPI(title="CiteGate API", version=__version__, lifespan=lifespan)
    errors.install(app)
    if client is not None:
        providers = {"ollama": OllamaProvider(settings.ollama_url, client), "fake": FakeProvider()}
    assert providers is not None

    @app.get("/api/status")
    def status() -> Status:
        return Status(
            service="citegate",
            version=__version__,
            allow_hosted=settings.allow_hosted,
            synthetic_data=True,
            providers=None,
            database=None,
            tracing=None,
            spend_usd_today=None,
        )

    @app.get("/v1/models", responses=ERRORS)
    def models() -> ModelList:
        return ModelList(data=[ModelCard(id=m, owned_by=s.provider) for m, s in ROUTE.items()])

    @app.post("/v1/chat/completions", responses=ERRORS)
    async def chat_completions(
        body: ChatRequest, request: Request, response: Response
    ) -> ChatResponse:
        if body.stream:
            raise GatewayError(400, "stream_not_supported", "Streaming is not supported.")
        step = ROUTE.get(body.model)
        if step is None:
            raise GatewayError(404, "model_not_found", "Unknown model; see GET /v1/models.")
        try:
            done = await providers[step.provider].complete(body, step.model, step.timeout_s)
        except RequestRefused as refused:
            raise GatewayError(refused.status, refused.code, refused.message) from None
        except ProviderError as failure:
            attempt = Attempt(provider=step.provider, model=step.model, outcome=str(failure))
            raise GatewayError(
                502, "all_models_failed", "Every model in the route failed.", [attempt]
            ) from None
        response.headers[MODEL_HEADER] = step.model
        response.headers[COST_HEADER] = str(done.cost_microusd)
        return ChatResponse(
            id="chatcmpl-" + request.state.request_id.removeprefix("req_"),
            created=int(time.time()),
            model=step.model,
            choices=[Choice(message=done.message, finish_reason=done.finish_reason)],
            usage=Usage(
                prompt_tokens=done.input_tokens,
                completion_tokens=done.output_tokens,
                total_tokens=done.input_tokens + done.output_tokens,
            ),
        )

    return app
