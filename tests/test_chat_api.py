from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any

import pytest
from fastapi.testclient import TestClient

from citegate.api.app import COST_HEADER, HOSTED_MODEL, LOCAL_MODEL, MODEL_HEADER, create_app
from citegate.api.schemas import AssistantMessage, ChatRequest, FunctionCall, ToolCall
from citegate.auth.keys import create_key, revoke_key
from citegate.config import Settings
from citegate.providers.base import Completion, Provider, ProviderError, RequestRefused
from citegate.providers.fake import FakeProvider
from tests.conftest import run

CANARY = "CANARY-7f3a synthetic prompt text"


class ScriptedLocal:
    """Stands in for Ollama: returns one tool call, or raises what it is given."""

    name = "ollama"
    hosted = False

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.seen: list[tuple[ChatRequest, str, float]] = []

    def max_cost_microusd(self, request: ChatRequest, model: str) -> int:
        return 0

    async def complete(self, request: ChatRequest, model: str, timeout_s: float) -> Completion:
        self.seen.append((request, model, timeout_s))
        if self.error:
            raise self.error
        call = ToolCall(id="call_0", function=FunctionCall(name="find_vendor", arguments="{}"))
        return Completion(AssistantMessage(tool_calls=[call]), "tool_calls", 50, 5, 0)


class ScriptedHosted:
    """Stands in for Claude: reserves 400 micro-dollars, costs 300, counts its calls."""

    name = "anthropic"
    hosted = True

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    def max_cost_microusd(self, request: ChatRequest, model: str) -> int:
        return 400

    async def complete(self, request: ChatRequest, model: str, timeout_s: float) -> Completion:
        self.calls += 1
        if self.error:
            raise self.error
        return Completion(AssistantMessage(content="Hosted reply (synthetic)."), "stop", 9, 3, 300)


Factory = Callable[..., TestClient]


@pytest.fixture
def make(db: str) -> Iterator[Factory]:
    """Builds a running app with one key (60 a minute, 1000 micro-dollars a day)."""
    names = iter(range(1000))
    with ExitStack() as stack:

        def factory(
            local: Provider | None = None,
            hosted: Provider | None = None,
            rate: int = 60,
            raise_errors: bool = True,
            **env: str,
        ) -> TestClient:
            key = run(lambda c: create_key(c, f"test-{next(names)}", rate, 1000))
            providers: dict[str, Provider] = {
                "ollama": local or ScriptedLocal(),
                "fake": FakeProvider(),
                "anthropic": hosted or ScriptedHosted(),
            }
            env = {"CITEGATE_DATABASE_URL": db} | env
            settings = Settings(_env_file=None, **env)  # type: ignore[arg-type]
            c = TestClient(
                create_app(settings, providers),
                headers={"Authorization": f"Bearer {key}"},
                raise_server_exceptions=raise_errors,
            )
            return stack.enter_context(c)

        yield factory


def chat(c: TestClient, **body: Any) -> Any:
    payload = {"model": "fake", "messages": [{"role": "user", "content": CANARY}]} | body
    return c.post("/v1/chat/completions", json=payload)


def test_fake_model_answers_in_the_openai_shape_with_cost_and_headers(make: Factory) -> None:
    r = chat(make())
    assert r.status_code == 200
    body = r.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "fake"
    assert body["choices"][0]["finish_reason"] == "stop"
    assert body["choices"][0]["message"]["role"] == "assistant"
    assert body["usage"] == {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}
    assert r.headers[MODEL_HEADER] == "fake"
    assert int(r.headers[COST_HEADER]) > 0
    assert r.headers["X-Request-ID"].startswith("req_")
    assert body["id"] == "chatcmpl-" + r.headers["X-Request-ID"].removeprefix("req_")


def test_local_model_goes_to_ollama_with_its_tool_calls(make: Factory) -> None:
    local = ScriptedLocal()
    r = chat(make(local), model=LOCAL_MODEL)
    assert r.status_code == 200
    assert r.headers[COST_HEADER] == "0"
    message = r.json()["choices"][0]["message"]
    assert message["tool_calls"][0]["function"] == {"name": "find_vendor", "arguments": "{}"}
    assert local.seen[0][1] == LOCAL_MODEL


def test_models_lists_the_route_and_no_hosted_model(make: Factory) -> None:
    data = make().get("/v1/models").json()["data"]
    assert {(m["id"], m["owned_by"]) for m in data} == {(LOCAL_MODEL, "ollama"), ("fake", "fake")}


def error(r: Any, status: int, code: str) -> dict[str, Any]:
    assert r.status_code == status
    detail: dict[str, Any] = r.json()["error"]
    assert detail["code"] == code
    assert detail["request_id"] == r.headers["X-Request-ID"]
    assert CANARY not in r.text
    return detail


def test_stream_is_refused_with_400(make: Factory) -> None:
    error(chat(make(), stream=True), 400, "stream_not_supported")


def test_unknown_model_is_404(make: Factory) -> None:
    error(chat(make(), model="no-such-model"), 404, "model_not_found")


def test_invalid_body_names_the_field_but_not_the_text(make: Factory) -> None:
    r = chat(make(), messages=[{"role": "user", "content": CANARY, "x": 1}, {"role": "robot"}])
    assert "messages" in error(r, 400, "invalid_request")["message"]


def test_provider_failure_is_502_with_the_attempt(make: Factory) -> None:
    detail = error(
        chat(make(ScriptedLocal(ProviderError("timeout"))), model=LOCAL_MODEL),
        502,
        "all_models_failed",
    )
    assert detail["attempts"] == [
        {"provider": "ollama", "model": LOCAL_MODEL, "outcome": "timeout"}
    ]


def test_refused_request_keeps_its_status_and_code(make: Factory) -> None:
    local = ScriptedLocal(RequestRefused("context_length_exceeded", "Too long."))
    error(chat(make(local), model=LOCAL_MODEL), 400, "context_length_exceeded")


def test_unhandled_error_gets_the_one_shape(make: Factory) -> None:
    c = make(ScriptedLocal(RuntimeError(CANARY)), raise_errors=False)
    error(chat(c, model=LOCAL_MODEL), 500, "internal_error")


def test_unknown_path_uses_the_error_shape(make: Factory) -> None:
    error(make().get("/v1/nothing"), 404, "not_found")


def test_http_error_headers_are_kept(make: Factory) -> None:
    r = make().get("/v1/chat/completions")
    error(r, 405, "http_405")
    assert r.headers["Allow"] == "POST"


def test_missing_wrong_or_revoked_key_is_401(make: Factory) -> None:
    c = make()
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer cg_wrong"}):
        r = c.post("/v1/chat/completions", json={}, headers=headers)
        error(r, 401, "invalid_api_key")
        assert r.headers["WWW-Authenticate"] == "Bearer"
    run(lambda conn: revoke_key(conn, "test-0"))
    error(chat(c), 401, "invalid_api_key")
    error(c.get("/v1/models"), 401, "invalid_api_key")


def test_rate_limit_is_429_with_retry_after(make: Factory) -> None:
    c = make(rate=2)
    assert chat(c).status_code == 200
    assert chat(c).status_code == 200
    r = chat(c)
    error(r, 429, "rate_limited")
    assert 1 <= int(r.headers["Retry-After"]) <= 60


def test_no_database_is_503() -> None:
    c = TestClient(create_app(Settings(_env_file=None), {"fake": FakeProvider()}))
    error(chat(c), 503, "database_not_configured")


def test_hosted_model_is_403_while_hosted_is_off(make: Factory) -> None:
    hosted = ScriptedHosted()
    error(chat(make(hosted=hosted), model=HOSTED_MODEL), 403, "hosted_not_allowed")
    assert hosted.calls == 0


def test_no_hosted_call_after_the_budget_is_used_up(make: Factory) -> None:
    hosted = ScriptedHosted()
    c = make(hosted=hosted, CITEGATE_ALLOW_HOSTED="true")
    assert HOSTED_MODEL in {m["id"] for m in c.get("/v1/models").json()["data"]}
    # Each call reserves 400 and spends 300: 0, 300 and 600 leave room; 900 + 400 > 1000.
    for _ in range(3):
        r = chat(c, model=HOSTED_MODEL)
        assert r.status_code == 200
        assert r.headers[COST_HEADER] == "300"
    error(chat(c, model=HOSTED_MODEL), 402, "budget_exceeded")
    assert hosted.calls == 3
    assert c.get("/api/status").json()["spend_usd_today"] == "0.0009"


def test_global_budget_stops_hosted_calls(make: Factory) -> None:
    c = make(CITEGATE_ALLOW_HOSTED="true", CITEGATE_GLOBAL_DAILY_LIMIT_USD="0.0005")
    assert chat(c, model=HOSTED_MODEL).status_code == 200
    assert "global" in error(chat(c, model=HOSTED_MODEL), 402, "budget_exceeded")["message"]


def test_failed_hosted_call_counts_the_whole_reservation(make: Factory) -> None:
    c = make(hosted=ScriptedHosted(ProviderError("timeout")), CITEGATE_ALLOW_HOSTED="true")
    error(chat(c, model=HOSTED_MODEL), 502, "all_models_failed")
    assert c.get("/api/status").json()["spend_usd_today"] == "0.0004"


def test_refused_hosted_call_releases_the_reservation(make: Factory) -> None:
    refused = ScriptedHosted(RequestRefused("invalid_messages", "No."))
    c = make(hosted=refused, CITEGATE_ALLOW_HOSTED="true")
    error(chat(c, model=HOSTED_MODEL), 400, "invalid_messages")
    assert c.get("/api/status").json()["spend_usd_today"] == "0"
    row = run(lambda conn: conn.fetchrow("SELECT * FROM budget_days WHERE scope = 'global'"))
    assert row["reserved_microusd"] == 0


def test_rejected_body_does_not_use_the_rate_limit(make: Factory) -> None:
    c = make(rate=1)
    error(chat(c, stream=True), 400, "stream_not_supported")
    assert chat(c).status_code == 200


def test_unreachable_database_is_503_and_status_says_error() -> None:
    url = "postgresql://citegate:x@127.0.0.1:1/citegate"
    settings = Settings(_env_file=None, CITEGATE_DATABASE_URL=url)
    with TestClient(create_app(settings, {"fake": FakeProvider()})) as c:
        assert c.get("/api/status").json()["database"] == "error"
        error(chat(c), 503, "database_unavailable")
