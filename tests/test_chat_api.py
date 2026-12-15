from typing import Any

from fastapi.testclient import TestClient

from citegate.api.app import COST_HEADER, LOCAL_MODEL, MODEL_HEADER, create_app
from citegate.api.schemas import AssistantMessage, ChatRequest, FunctionCall, ToolCall
from citegate.config import Settings
from citegate.providers.base import Completion, Provider, ProviderError, RequestRefused
from citegate.providers.fake import FakeProvider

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


def client(local: Provider | None = None) -> TestClient:
    providers: dict[str, Provider] = {"ollama": local or ScriptedLocal(), "fake": FakeProvider()}
    return TestClient(create_app(Settings(_env_file=None), providers))


def chat(c: TestClient, **body: Any) -> Any:
    payload = {"model": "fake", "messages": [{"role": "user", "content": CANARY}]} | body
    return c.post("/v1/chat/completions", json=payload)


def test_fake_model_answers_in_the_openai_shape_with_cost_and_headers() -> None:
    r = chat(client())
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


def test_local_model_goes_to_ollama_with_its_tool_calls() -> None:
    local = ScriptedLocal()
    r = chat(client(local), model=LOCAL_MODEL)
    assert r.status_code == 200
    assert r.headers[COST_HEADER] == "0"
    message = r.json()["choices"][0]["message"]
    assert message["tool_calls"][0]["function"] == {"name": "find_vendor", "arguments": "{}"}
    assert local.seen[0][1] == LOCAL_MODEL


def test_models_lists_the_route_and_no_hosted_model() -> None:
    data = client().get("/v1/models").json()["data"]
    assert {(m["id"], m["owned_by"]) for m in data} == {(LOCAL_MODEL, "ollama"), ("fake", "fake")}


def error(r: Any, status: int, code: str) -> dict[str, Any]:
    assert r.status_code == status
    detail: dict[str, Any] = r.json()["error"]
    assert detail["code"] == code
    assert detail["request_id"] == r.headers["X-Request-ID"]
    assert CANARY not in r.text
    return detail


def test_stream_is_refused_with_400() -> None:
    error(chat(client(), stream=True), 400, "stream_not_supported")


def test_unknown_model_is_404() -> None:
    error(chat(client(), model="claude-haiku-5-5"), 404, "model_not_found")


def test_invalid_body_names_the_field_but_not_the_text() -> None:
    r = chat(client(), messages=[{"role": "user", "content": CANARY, "x": 1}, {"role": "robot"}])
    assert "messages" in error(r, 400, "invalid_request")["message"]


def test_provider_failure_is_502_with_the_attempt() -> None:
    detail = error(
        chat(client(ScriptedLocal(ProviderError("timeout"))), model=LOCAL_MODEL),
        502,
        "all_models_failed",
    )
    assert detail["attempts"] == [
        {"provider": "ollama", "model": LOCAL_MODEL, "outcome": "timeout"}
    ]


def test_refused_request_keeps_its_status_and_code() -> None:
    local = ScriptedLocal(RequestRefused("context_length_exceeded", "Too long."))
    error(chat(client(local), model=LOCAL_MODEL), 400, "context_length_exceeded")


def test_unhandled_error_gets_the_one_shape() -> None:
    c = TestClient(
        create_app(
            Settings(_env_file=None),
            {"ollama": ScriptedLocal(RuntimeError(CANARY)), "fake": FakeProvider()},
        ),
        raise_server_exceptions=False,
    )
    error(chat(c, model=LOCAL_MODEL), 500, "internal_error")


def test_unknown_path_uses_the_error_shape() -> None:
    error(client().get("/v1/nothing"), 404, "not_found")


def test_http_error_headers_are_kept() -> None:
    r = client().get("/v1/chat/completions")
    error(r, 405, "http_405")
    assert r.headers["Allow"] == "POST"
