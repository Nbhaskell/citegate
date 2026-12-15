"""The harness translation (CiteFlow's conversation to the gateway and back), without CiteFlow."""

import json
from types import SimpleNamespace
from typing import Any

from citegate.api.schemas import ChatRequest
from evaluation.citeflow_gateway import GatewayProvider, from_openai, to_openai

TOOLS = [
    SimpleNamespace(
        name="find_vendor",
        description="Find a vendor by name.",
        input_schema={"type": "object", "properties": {"name": {"type": "string"}}},
    )
]
MESSAGES: list[dict[str, Any]] = [
    {"role": "user", "content": "Invoice email (synthetic)."},
    {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            SimpleNamespace(id="call_0", name="find_vendor", arguments={"name": "Example"}),
            SimpleNamespace(id="call_1", name="find_vendor", arguments="not json"),
        ],
        "raw": None,
    },
    {
        "role": "tool",
        "tool_call_id": "call_0",
        "name": "find_vendor",
        "content": "{}",
        "is_error": False,
    },
    {
        "role": "tool",
        "tool_call_id": "call_1",
        "name": "find_vendor",
        "content": "bad",
        "is_error": True,
    },
]


def test_to_openai_is_a_request_the_gateway_accepts() -> None:
    body = to_openai("fake", "System prompt.", MESSAGES, TOOLS)
    request = ChatRequest.model_validate(body)
    assert request.messages[0].role == "system"
    calls = body["messages"][2]["tool_calls"]
    assert json.loads(calls[0]["function"]["arguments"]) == {"name": "Example"}
    assert calls[1]["function"]["arguments"] == "not json"
    assert body["messages"][2]["content"] is None
    assert body["messages"][3] == {"role": "tool", "tool_call_id": "call_0", "content": "{}"}
    assert body["tools"][0]["function"]["parameters"] == TOOLS[0].input_schema


def test_from_openai_reads_tool_calls_tokens_and_cost() -> None:
    body = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_0",
                            "type": "function",
                            "function": {"name": "f", "arguments": '{"a": 1}'},
                        },
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "g", "arguments": "oops"},
                        },
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
    }
    reply = from_openai(body, 7)
    assert reply == {
        "text": "",
        "tool_calls": [("call_0", "f", {"a": 1}), ("call_1", "g", "oops")],
        "input_tokens": 100,
        "output_tokens": 10,
        "cost_microusd": 7,
        "failed": None,
    }


def test_from_openai_marks_a_cut_reply_as_failed() -> None:
    body = {
        "choices": [{"message": {"content": "x"}, "finish_reason": "length"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }
    assert from_openai(body, 0)["failed"]


def test_provider_names_are_valid_citeflow_values() -> None:
    assert GatewayProvider("fake", "cg_test").name == "fake"
    local = GatewayProvider("citetune-q4-half-flag4:4b", "cg_test")
    assert local.name == "ollama"
    assert local.model == "citegate/citetune-q4-half-flag4:4b"
    assert local.hosted is False
