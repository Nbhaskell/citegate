"""Model prices in integer micro-dollars (money is never a float). Same table and rounding as
CiteFlow's `citeflow/traces/cost.py`."""

from dataclasses import dataclass

MICRO = 1_000_000


@dataclass(frozen=True)
class Price:
    """Micro-dollars per million tokens (equal to USD per token)."""

    input: int
    output: int
    cache_read: int


# Anthropic list prices checked on 2026-12-15, USD per million tokens. A hosted model that is
# not here is refused, because its spend could not be limited. The Haiku cache-read price is
# set to its input price, which is never below the real one.
# shortcut: Haiku 5.5 costs more above 100K input tokens; upgrade when routes send that much.
PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(input=4_000_000, output=20_000_000, cache_read=200_000),
    "claude-sonnet-5-5": Price(input=2_000_000, output=10_000_000, cache_read=100_000),
    "claude-haiku-5-5": Price(input=100_000, output=500_000, cache_read=100_000),
    # The fake provider has a small made-up price, so tests can follow a cost that is not 0.
    "fake": Price(input=1_000_000, output=2_000_000, cache_read=0),
}


def cost_microusd(
    price: Price, *, input_tokens: int, output_tokens: int, cache_read: int = 0
) -> int:
    """Rounded up, so the recorded spend is never below the real one."""
    total = (
        input_tokens * price.input + output_tokens * price.output + cache_read * price.cache_read
    )
    return -(-total // MICRO)
