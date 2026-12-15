"""Response check before an answer is accepted (docs/TRD.md section 4, step 6)."""

import json

from citegate.api.schemas import ChatRequest
from citegate.providers.base import Completion


def problem(request: ChatRequest, done: Completion) -> str | None:
    """Why the answer is not usable, or None. Tool calls must name a listed tool and carry a
    JSON object as arguments; an answer with no text and no tool call is empty."""
    calls = done.message.tool_calls or []
    if not calls and not done.message.content and done.finish_reason != "length":
        return "empty_answer"
    names = {t.function.name for t in request.tools or []}
    for call in calls:
        if call.function.name not in names:
            return "unknown_tool"
        try:
            arguments = json.loads(call.function.arguments)
        except ValueError:
            return "invalid_tool_arguments"
        if not isinstance(arguments, dict):
            return "invalid_tool_arguments"
    return None
