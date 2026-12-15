"""Circuit breaker per provider, in the memory of each instance (D-025).

After FAILURES failures within WINDOW_S seconds the circuit opens and the provider is skipped for
COOL_DOWN_S seconds. Then one trial call is let through: success closes the circuit, failure
opens it again for another cool-down.

shortcut: state is per instance, not shared in Postgres; with several Cloud Run instances each
learns on its own. Share it when more than a few instances run.
"""

import time
from collections.abc import Callable

FAILURES = 3
WINDOW_S = 60.0
COOL_DOWN_S = 30.0


class CircuitBreaker:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.failures: dict[str, list[float]] = {}
        self.open_until: dict[str, float] = {}
        self.trial: set[str] = set()

    def allow(self, provider: str) -> bool:
        until = self.open_until.get(provider)
        if until is None:
            return True
        if self.clock() < until or provider in self.trial:
            return False
        self.trial.add(provider)  # half-open: one call goes through
        return True

    def success(self, provider: str) -> None:
        self.failures.pop(provider, None)
        self.open_until.pop(provider, None)
        self.trial.discard(provider)

    def failure(self, provider: str) -> None:
        now = self.clock()
        if provider in self.trial:
            self.trial.discard(provider)
            self.open_until[provider] = now + COOL_DOWN_S
            return
        recent = [t for t in self.failures.get(provider, []) if now - t < WINDOW_S] + [now]
        self.failures[provider] = recent
        if len(recent) >= FAILURES:
            self.open_until[provider] = now + COOL_DOWN_S
            self.failures[provider] = []

    def release(self, provider: str) -> None:
        """End a trial that gave no verdict (refused, cancelled), so a later call can try."""
        self.trial.discard(provider)

    def state(self, provider: str) -> str:
        until = self.open_until.get(provider)
        if until is None:
            return "closed"
        return "open" if self.clock() < until or provider in self.trial else "half_open"
