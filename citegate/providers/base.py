"""The provider protocol (docs/TRD.md section 5).

A provider translates the OpenAI-shaped request to its own API and back. It returns the
assistant message with token counts and the real cost; the API layer builds the response.
"""

import json
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from citegate.api.schemas import AssistantMessage, ChatRequest

FinishReason = Literal["stop", "tool_calls", "length", "content_filter"]


@dataclass(frozen=True)
class Completion:
    message: AssistantMessage
    finish_reason: FinishReason
    input_tokens: int
    output_tokens: int
    cost_microusd: int


class ProviderError(Exception):
    """The call failed. The message names the kind of failure, never prompt or provider text."""


class RequestRefused(Exception):
    """The request cannot be sent to this provider; no call was made."""

    status = 400

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class HostedNotAllowed(RequestRefused):
    status = 403

    def __init__(self) -> None:
        super().__init__(
            "hosted_not_allowed", "Hosted models are off. Set CITEGATE_ALLOW_HOSTED=true."
        )


class Provider(Protocol):
    name: str
    hosted: bool

    def max_cost_microusd(self, request: ChatRequest, model: str) -> int: ...

    async def complete(self, request: ChatRequest, model: str, timeout_s: float) -> Completion: ...


def load_arguments(arguments: str) -> Any:
    """Tool-call arguments as JSON; a string that is not JSON is kept as it is."""
    try:
        return json.loads(arguments)
    except ValueError:
        return arguments


def dump_arguments(arguments: Any) -> str:
    return arguments if isinstance(arguments, str) else json.dumps(arguments)
