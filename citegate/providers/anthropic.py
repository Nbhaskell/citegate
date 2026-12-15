"""AnthropicProvider: Claude through the Messages API, translated from and to the OpenAI shape.

Off unless CITEGATE_ALLOW_HOSTED=true; a model without a price is refused. Thinking blocks are
not returned in the OpenAI shape, so they are not replayed on the next turn.
"""

import json
from typing import Any

import anthropic

from citegate.api.schemas import (
    AssistantMessage,
    ChatRequest,
    FunctionCall,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from citegate.providers.base import (
    Completion,
    FinishReason,
    HostedNotAllowed,
    ProviderError,
    RequestRefused,
    load_arguments,
)
from citegate.providers.prices import PRICES, Price, cost_microusd

DEFAULT_MAX_TOKENS = 4_096  # also the output part of the cost reserved before the call
CHARS_PER_TOKEN = 3  # low on purpose: the cost estimate must not be under the real cost
STOP: dict[str | None, FinishReason] = {
    "tool_use": "tool_calls",
    "max_tokens": "length",
    "refusal": "content_filter",
}


def to_anthropic(request: ChatRequest, model: str) -> dict[str, Any]:
    system: list[str] = []
    turns: list[dict[str, Any]] = []

    def add(role: str, blocks: list[dict[str, Any]]) -> None:
        if turns and turns[-1]["role"] == role:  # tool results of one turn go in one message
            turns[-1]["content"].extend(blocks)
        else:
            turns.append({"role": role, "content": blocks})

    for m in request.messages:
        if isinstance(m, SystemMessage):
            system.append(m.content)
        elif isinstance(m, AssistantMessage):
            blocks: list[dict[str, Any]] = (
                [{"type": "text", "text": m.content}] if m.content else []
            )
            for c in m.tool_calls or []:
                arguments = load_arguments(c.function.arguments)
                if not isinstance(arguments, dict):
                    raise RequestRefused(
                        "invalid_tool_arguments", "Tool-call arguments must be a JSON object."
                    )
                blocks.append(
                    {"type": "tool_use", "id": c.id, "name": c.function.name, "input": arguments}
                )
            if blocks:  # the Messages API refuses an empty turn
                add("assistant", blocks)
        elif isinstance(m, ToolMessage):
            add(
                "user",
                [{"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content}],
            )
        elif m.content:  # the Messages API refuses an empty text block
            add("user", [{"type": "text", "text": m.content}])
    if not turns or turns[0]["role"] != "user":
        raise RequestRefused("invalid_messages", "The conversation must start with a user message.")
    # Sampling options are not sent: current Claude models refuse values other than the default.
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": request.max_tokens or DEFAULT_MAX_TOKENS,
        "messages": turns,
    }
    if system:
        params["system"] = "\n\n".join(system)
    if request.tools:
        params["tools"] = [
            {
                "name": t.function.name,
                "description": t.function.description,
                "input_schema": t.function.parameters,
            }
            for t in request.tools
        ]
    return params


def from_anthropic(message: Any, price: Price) -> Completion:
    text = "".join(b.text for b in message.content if b.type == "text")
    calls = [
        ToolCall(id=b.id, function=FunctionCall(name=b.name, arguments=json.dumps(b.input)))
        for b in message.content
        if b.type == "tool_use"
    ]
    usage = message.usage
    cache_read = usage.cache_read_input_tokens or 0
    return Completion(
        message=AssistantMessage(content=text or None, tool_calls=calls or None),
        finish_reason=STOP.get(message.stop_reason, "stop"),
        input_tokens=usage.input_tokens + cache_read,
        output_tokens=usage.output_tokens,
        cost_microusd=cost_microusd(
            price,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read=cache_read,
        ),
    )


class AnthropicProvider:
    name = "anthropic"
    hosted = True

    def __init__(self, client: anthropic.AsyncAnthropic, allow_hosted: bool) -> None:
        self.client = client
        self.allow_hosted = allow_hosted

    def _price(self, model: str) -> Price:
        if not self.allow_hosted:
            raise HostedNotAllowed
        if model not in PRICES or model == "fake":
            raise RequestRefused("unknown_model", "This hosted model has no price.")
        return PRICES[model]

    def max_cost_microusd(self, request: ChatRequest, model: str) -> int:
        params = to_anthropic(request, model)
        return cost_microusd(
            self._price(model),
            input_tokens=len(json.dumps(params)) // CHARS_PER_TOKEN + 1,
            output_tokens=params["max_tokens"],
        )

    async def complete(self, request: ChatRequest, model: str, timeout_s: float) -> Completion:
        price = self._price(model)  # refused before any network call
        params = to_anthropic(request, model)
        try:
            message = await self.client.with_options(
                timeout=timeout_s, max_retries=0
            ).messages.create(**params)
        except anthropic.APITimeoutError:
            raise ProviderError("timeout") from None
        except anthropic.APIStatusError as error:
            raise ProviderError(f"http_{error.status_code}") from None
        except anthropic.APIConnectionError:
            raise ProviderError("connection") from None
        except anthropic.APIError as error:
            raise ProviderError(type(error).__name__) from None
        return from_anthropic(message, price)
