import json
from types import SimpleNamespace
from typing import Any

import anyio
import httpx2
import pytest

from citegate.api.schemas import ChatRequest
from citegate.providers.anthropic import AnthropicProvider, from_anthropic, to_anthropic
from citegate.providers.base import HostedNotAllowed, ProviderError, RequestRefused
from citegate.providers.fake import FakeProvider
from citegate.providers.ollama import NUM_CTX, OllamaProvider, from_ollama, to_ollama
from citegate.providers.prices import PRICES, Price, cost_microusd

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "find_vendor",
            "description": "Find a vendor by name.",
            "parameters": {"type": "object", "properties": {"name": {"type": "string"}}},
        },
    }
]

# A synthetic agent conversation: one tool call answered, then the next turn.
CONVERSATION: dict[str, Any] = {
    "model": "m",
    "tools": TOOLS,
    "messages": [
        {"role": "system", "content": "You are an accounts-payable agent."},
        {"role": "user", "content": "Invoice from Example Supplies Ltd (synthetic)."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_0",
                    "type": "function",
                    "function": {"name": "find_vendor", "arguments": '{"name": "Example"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_0", "content": '{"vendor_id": 7}'},
    ],
}


def request(**changes: Any) -> ChatRequest:
    return ChatRequest.model_validate(CONVERSATION | changes)


def run(coro: Any) -> Any:
    return anyio.run(lambda: coro)


# --- prices -----------------------------------------------------------------------------------


def test_cost_is_integer_and_rounded_up() -> None:
    price = Price(input=100_000, output=500_000, cache_read=0)
    assert cost_microusd(price, input_tokens=1, output_tokens=0) == 1  # 0.1 rounds up to 1
    assert cost_microusd(price, input_tokens=10_000, output_tokens=1_000) == 1_500


def test_every_price_is_an_integer() -> None:
    for price in PRICES.values():
        assert all(isinstance(v, int) for v in (price.input, price.output, price.cache_read))


# --- fake ---------------------------------------------------------------------------------------


def test_fake_returns_fixed_text_with_a_cost_that_is_not_zero() -> None:
    done = run(FakeProvider().complete(request(), "fake", 1.0))
    assert done.finish_reason == "stop"
    assert done.message.content
    assert done.cost_microusd > 0
    assert done.cost_microusd == FakeProvider().max_cost_microusd(request(), "fake")


# --- Ollama -------------------------------------------------------------------------------------


def test_to_ollama_translates_tool_calls_and_results() -> None:
    payload = to_ollama(request(temperature=0.2, max_tokens=50), "qwen")
    assert payload["model"] == "qwen"
    assert payload["stream"] is False
    assert payload["options"] == {"num_ctx": NUM_CTX, "temperature": 0.2, "num_predict": 50}
    assert payload["tools"] == TOOLS
    assistant, tool = payload["messages"][2], payload["messages"][3]
    assert assistant == {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"function": {"name": "find_vendor", "arguments": {"name": "Example"}}}],
    }
    # Ollama names the tool, not the call id: the name comes from the earlier tool call.
    assert tool == {"role": "tool", "tool_name": "find_vendor", "content": '{"vendor_id": 7}'}


def test_to_ollama_keeps_arguments_that_are_not_json_as_text() -> None:
    body = json.loads(json.dumps(CONVERSATION))
    body["messages"][2]["tool_calls"][0]["function"]["arguments"] = "not json"
    payload = to_ollama(ChatRequest.model_validate(body), "qwen")
    assert payload["messages"][2]["tool_calls"][0]["function"]["arguments"] == "not json"


def test_to_ollama_refuses_a_tool_result_without_a_call() -> None:
    body = json.loads(json.dumps(CONVERSATION))
    body["messages"][3]["tool_call_id"] = "call_9"
    with pytest.raises(RequestRefused):
        to_ollama(ChatRequest.model_validate(body), "qwen")


def test_from_ollama_translates_tool_calls() -> None:
    done = from_ollama(
        {
            "message": {
                "content": "",
                "thinking": "reasoning is not passed on",
                "tool_calls": [
                    {"function": {"name": "find_vendor", "arguments": {"name": "Example"}}},
                    {"function": {"name": "find_po", "arguments": '{"po": "PO-1"}'}},
                ],
            },
            "prompt_eval_count": 120,
            "eval_count": 30,
        }
    )
    assert done.finish_reason == "tool_calls"
    assert done.cost_microusd == 0
    assert (done.input_tokens, done.output_tokens) == (120, 30)
    calls = done.message.tool_calls or []
    assert [(c.id, c.function.name) for c in calls] == [
        ("call_0", "find_vendor"),
        ("call_1", "find_po"),
    ]
    assert json.loads(calls[0].function.arguments) == {"name": "Example"}
    assert calls[1].function.arguments == '{"po": "PO-1"}'  # already a JSON string


def test_from_ollama_reports_a_cut_reply() -> None:
    assert (
        from_ollama({"message": {"content": "x"}, "done_reason": "length"}).finish_reason
        == "length"
    )


def ollama(handler: Any) -> OllamaProvider:
    return OllamaProvider(
        "http://ollama.test", httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    )


def test_ollama_asks_once_whether_the_model_thinks() -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    def handler(r: httpx2.Request) -> httpx2.Response:
        seen.append((r.url.path, json.loads(r.content)))
        if r.url.path == "/api/show":
            return httpx2.Response(200, json={"capabilities": ["completion", "tools", "thinking"]})
        return httpx2.Response(200, json={"message": {"content": "ok"}, "eval_count": 1})

    provider = ollama(handler)

    async def twice() -> None:
        await provider.complete(request(), "qwen", 5.0)
        await provider.complete(request(), "qwen", 5.0)

    anyio.run(twice)
    assert [p for p, _ in seen] == ["/api/show", "/api/chat", "/api/chat"]
    assert seen[1][1]["think"] is True


def test_ollama_errors_name_the_kind_only() -> None:
    def handler(r: httpx2.Request) -> httpx2.Response:
        if r.url.path == "/api/show":
            return httpx2.Response(200, json={"capabilities": []})
        return httpx2.Response(500, text="secret provider text")

    with pytest.raises(ProviderError, match=r"^http_500$"):
        run(ollama(handler).complete(request(), "qwen", 5.0))


def test_ollama_refuses_a_conversation_longer_than_its_context() -> None:
    def handler(r: httpx2.Request) -> httpx2.Response:
        raise AssertionError("no call may be made")

    long = request(messages=[{"role": "user", "content": "x" * (NUM_CTX * 3)}])
    with pytest.raises(RequestRefused, match="context"):
        run(ollama(handler).complete(long, "qwen", 5.0))


# --- Anthropic ----------------------------------------------------------------------------------


def test_to_anthropic_translates_tool_calls_and_results() -> None:
    params = to_anthropic(request(temperature=0.5), "claude-haiku-5-5")
    assert params["system"] == "You are an accounts-payable agent."
    assert "temperature" not in params
    assert params["tools"] == [
        {
            "name": "find_vendor",
            "description": "Find a vendor by name.",
            "input_schema": TOOLS[0]["function"]["parameters"],
        }
    ]
    assert params["messages"][1:] == [
        {
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "call_0",
                    "name": "find_vendor",
                    "input": {"name": "Example"},
                }
            ],
        },
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "call_0", "content": '{"vendor_id": 7}'}
            ],
        },
    ]


def test_to_anthropic_puts_parallel_tool_results_in_one_message() -> None:
    body = json.loads(json.dumps(CONVERSATION))
    second = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "find_vendor", "arguments": "{}"},
    }
    body["messages"][2]["tool_calls"].append(second)
    body["messages"].append({"role": "tool", "tool_call_id": "call_1", "content": "{}"})
    params = to_anthropic(ChatRequest.model_validate(body), "claude-haiku-5-5")
    assert [m["role"] for m in params["messages"]] == ["user", "assistant", "user"]
    assert len(params["messages"][2]["content"]) == 2


def test_to_anthropic_refuses_arguments_that_are_not_an_object() -> None:
    body = json.loads(json.dumps(CONVERSATION))
    body["messages"][2]["tool_calls"][0]["function"]["arguments"] = "[1]"
    with pytest.raises(RequestRefused):
        to_anthropic(ChatRequest.model_validate(body), "claude-haiku-5-5")


def claude_message(stop_reason: str = "tool_use") -> SimpleNamespace:
    return SimpleNamespace(
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text="Looking up the vendor."),
            SimpleNamespace(
                type="tool_use", id="toolu_1", name="find_vendor", input={"name": "Example"}
            ),
        ],
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=1_000, output_tokens=200, cache_read_input_tokens=None),
    )


def test_from_anthropic_translates_tool_calls_and_cost() -> None:
    done = from_anthropic(claude_message(), PRICES["claude-haiku-5-5"])
    assert done.finish_reason == "tool_calls"
    assert done.message.content == "Looking up the vendor."
    calls = done.message.tool_calls or []
    assert calls[0].id == "toolu_1"
    assert json.loads(calls[0].function.arguments) == {"name": "Example"}
    assert done.cost_microusd == 200  # 1000 * 0.10 + 200 * 0.50 micro-dollars
    assert from_anthropic(claude_message("refusal"), PRICES["claude-haiku-5-5"]).finish_reason == (
        "content_filter"
    )


class FakeClient:
    def __init__(self, reply: Any = None, error: Exception | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.reply, self.error = reply, error
        self.messages = self

    def with_options(self, **options: Any) -> "FakeClient":
        self.options = options
        return self

    async def create(self, **params: Any) -> Any:
        self.calls.append(params)
        if self.error:
            raise self.error
        return self.reply


def test_anthropic_refuses_before_any_call_when_hosted_is_off() -> None:
    client = FakeClient(claude_message())
    provider = AnthropicProvider(client, allow_hosted=False)  # type: ignore[arg-type]
    with pytest.raises(HostedNotAllowed):
        run(provider.complete(request(), "claude-haiku-5-5", 5.0))
    with pytest.raises(HostedNotAllowed):
        provider.max_cost_microusd(request(), "claude-haiku-5-5")
    assert client.calls == []


def test_anthropic_refuses_a_model_without_a_price() -> None:
    client = FakeClient(claude_message())
    provider = AnthropicProvider(client, allow_hosted=True)  # type: ignore[arg-type]
    for model in ("claude-unknown", "fake"):
        with pytest.raises(RequestRefused, match="price"):
            run(provider.complete(request(), model, 5.0))
    assert client.calls == []


def test_anthropic_calls_and_translates_when_allowed() -> None:
    client = FakeClient(claude_message())
    provider = AnthropicProvider(client, allow_hosted=True)  # type: ignore[arg-type]
    done = run(provider.complete(request(), "claude-haiku-5-5", 5.0))
    assert client.calls[0]["model"] == "claude-haiku-5-5"
    assert done.cost_microusd == 200
    assert provider.max_cost_microusd(request(), "claude-haiku-5-5") >= done.cost_microusd


def test_anthropic_errors_name_the_kind_only() -> None:
    import anthropic

    error = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.test"))
    provider = AnthropicProvider(FakeClient(error=error), allow_hosted=True)  # type: ignore[arg-type]
    with pytest.raises(ProviderError, match=r"^connection$"):
        run(provider.complete(request(), "claude-haiku-5-5", 5.0))


def test_anthropic_makes_one_call_with_no_sdk_retries() -> None:
    client = FakeClient(claude_message())
    provider = AnthropicProvider(client, allow_hosted=True)  # type: ignore[arg-type]
    run(provider.complete(request(), "claude-haiku-5-5", 5.0))
    assert client.options == {"timeout": 5.0, "max_retries": 0}


def test_to_anthropic_drops_empty_turns_and_needs_a_user_message() -> None:
    body = json.loads(json.dumps(CONVERSATION))
    body["messages"].insert(2, {"role": "assistant", "content": ""})
    body["messages"].insert(2, {"role": "user", "content": ""})
    params = to_anthropic(ChatRequest.model_validate(body), "claude-haiku-5-5")
    assert [m["role"] for m in params["messages"]] == ["user", "assistant", "user"]
    only_system = request(messages=[{"role": "system", "content": "s"}])
    with pytest.raises(RequestRefused):
        to_anthropic(only_system, "claude-haiku-5-5")


def test_from_ollama_keeps_a_malformed_call_as_sent() -> None:
    done = from_ollama({"message": {"tool_calls": [{"function": {"arguments": ""}}]}})
    call = (done.message.tool_calls or [])[0]
    assert (call.function.name, call.function.arguments) == ("", "")
