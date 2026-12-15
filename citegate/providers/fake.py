"""FakeProvider: a fixed text reply with fixed token counts and a small cost. No network.

shortcut: no scripted replies, delay or failure rate yet; Phases 3 and 7 add them for fallback
and load tests.
"""

from citegate.api.schemas import AssistantMessage, ChatRequest
from citegate.providers.base import Completion
from citegate.providers.prices import PRICES, cost_microusd

REPLY = "Fake provider reply (synthetic)."
INPUT_TOKENS = 100
OUTPUT_TOKENS = 10


class FakeProvider:
    name = "fake"
    hosted = False

    def max_cost_microusd(self, request: ChatRequest, model: str) -> int:
        return cost_microusd(PRICES["fake"], input_tokens=INPUT_TOKENS, output_tokens=OUTPUT_TOKENS)

    async def complete(self, request: ChatRequest, model: str, timeout_s: float) -> Completion:
        return Completion(
            message=AssistantMessage(content=REPLY),
            finish_reason="stop",
            input_tokens=INPUT_TOKENS,
            output_tokens=OUTPUT_TOKENS,
            cost_microusd=self.max_cost_microusd(request, model),
        )
