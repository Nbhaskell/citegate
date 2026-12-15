"""OllamaProvider: a local model through Ollama's /api/chat, with tool calls. Costs nothing.

Same context settings as CiteFlow's Ollama provider, so long agent conversations are not cut.
"""

import json
from typing import Any

import httpx2

from citegate.api.schemas import (
    AssistantMessage,
    ChatRequest,
    FunctionCall,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)
from citegate.providers.base import (
    Completion,
    FinishReason,
    ProviderError,
    RequestRefused,
    dump_arguments,
    load_arguments,
)

# Ollama's default context is too short for a tool list plus a document, and it cuts the
# prompt silently.
NUM_CTX = 32_768
CHARS_PER_TOKEN = 3  # low on purpose, so a prompt near the context size is refused, not cut
REPLY_ROOM = 4_096  # context kept free for the reply and its reasoning


def to_ollama(request: ChatRequest, model: str) -> dict[str, Any]:
    names: dict[str, str] = {}  # tool_call_id -> function name; Ollama wants the name
    messages: list[dict[str, Any]] = []
    for m in request.messages:
        if isinstance(m, AssistantMessage):
            calls = m.tool_calls or []
            names.update({c.id: c.function.name for c in calls})
            messages.append(
                {
                    "role": "assistant",
                    "content": m.content or "",
                    "tool_calls": [
                        {
                            "function": {
                                "name": c.function.name,
                                "arguments": load_arguments(c.function.arguments),
                            }
                        }
                        for c in calls
                    ],
                }
            )
        elif isinstance(m, ToolMessage):
            if m.tool_call_id not in names:
                raise RequestRefused(
                    "unknown_tool_call_id", "A tool message answers no earlier tool call."
                )
            messages.append(
                {"role": "tool", "tool_name": names[m.tool_call_id], "content": m.content}
            )
        else:
            assert isinstance(m, SystemMessage | UserMessage)
            messages.append({"role": m.role, "content": m.content})
    options: dict[str, Any] = {"num_ctx": NUM_CTX}
    if request.temperature is not None:
        options["temperature"] = request.temperature
    if request.max_tokens is not None:
        options["num_predict"] = request.max_tokens
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": options,
    }
    if request.tools:
        payload["tools"] = [t.model_dump() for t in request.tools]
    return payload


def from_ollama(body: dict[str, Any]) -> Completion:
    message = body.get("message") or {}
    calls = [
        ToolCall(
            id=str(call.get("id") or f"call_{n}"),
            function=FunctionCall(
                # Kept as sent, so the client's loop sees a malformed call and rejects it.
                name=str((call.get("function") or {}).get("name") or ""),
                arguments=dump_arguments((call.get("function") or {}).get("arguments", {})),
            ),
        )
        for n, call in enumerate(message.get("tool_calls") or [])
    ]
    cut = body.get("done_reason") == "length"
    finish: FinishReason = "length" if cut else ("tool_calls" if calls else "stop")
    return Completion(
        message=AssistantMessage(
            content=str(message.get("content") or ""), tool_calls=calls or None
        ),
        finish_reason=finish,
        input_tokens=int(body.get("prompt_eval_count") or 0),
        output_tokens=int(body.get("eval_count") or 0),
        cost_microusd=0,
    )


class OllamaProvider:
    name = "ollama"
    hosted = False

    def __init__(
        self, url: str, client: httpx2.AsyncClient, headers: dict[str, str] | None = None
    ) -> None:
        self.url = url.rstrip("/")
        self.client = client
        self.headers = headers or {}  # the Cloudflare Access service token, behind the tunnel
        self._thinks: dict[str, bool] = {}

    async def _model_thinks(self, model: str, timeout_s: float) -> bool:
        """Whether the model takes `think` (Ollama refuses it for other models). Asked once."""
        if model not in self._thinks:
            r = await self.client.post(
                f"{self.url}/api/show",
                json={"model": model},
                headers=self.headers,
                timeout=timeout_s,
            )
            r.raise_for_status()
            self._thinks[model] = "thinking" in (r.json().get("capabilities") or [])
        return self._thinks[model]

    def max_cost_microusd(self, request: ChatRequest, model: str) -> int:
        return 0

    async def complete(self, request: ChatRequest, model: str, timeout_s: float) -> Completion:
        payload = to_ollama(request, model)
        if len(json.dumps(payload)) // CHARS_PER_TOKEN >= NUM_CTX - REPLY_ROOM:
            # Ollama would drop the oldest messages, the system prompt first, without an error.
            raise RequestRefused(
                "context_length_exceeded", "The conversation is longer than the model's context."
            )
        try:
            if await self._model_thinks(model, timeout_s):
                payload["think"] = True  # keeps qwen3's reasoning out of the reply text
            r = await self.client.post(
                f"{self.url}/api/chat", json=payload, headers=self.headers, timeout=timeout_s
            )
            r.raise_for_status()
            return from_ollama(r.json())
        except httpx2.HTTPStatusError as error:
            raise ProviderError(f"http_{error.response.status_code}") from None
        except httpx2.TimeoutException:
            raise ProviderError("timeout") from None
        except (httpx2.HTTPError, ValueError) as error:
            raise ProviderError(type(error).__name__) from None
