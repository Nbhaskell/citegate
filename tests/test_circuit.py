from citegate.routing.circuit import COOL_DOWN_S, FAILURES, WINDOW_S, CircuitBreaker


def breaker() -> tuple[CircuitBreaker, list[float]]:
    now = [0.0]
    return CircuitBreaker(clock=lambda: now[0]), now


def test_opens_after_n_failures_in_the_window() -> None:
    b, _ = breaker()
    for _ in range(FAILURES - 1):
        b.failure("ollama")
    assert b.allow("ollama") and b.state("ollama") == "closed"
    b.failure("ollama")
    assert not b.allow("ollama") and b.state("ollama") == "open"
    assert b.allow("fake")  # per provider


def test_old_failures_leave_the_window() -> None:
    b, now = breaker()
    for _ in range(FAILURES - 1):
        b.failure("ollama")
    now[0] += WINDOW_S
    b.failure("ollama")
    assert b.allow("ollama")


def test_after_cool_down_one_trial_then_close_on_success() -> None:
    b, now = breaker()
    for _ in range(FAILURES):
        b.failure("ollama")
    now[0] += COOL_DOWN_S
    assert b.state("ollama") == "half_open"
    assert b.allow("ollama")
    assert not b.allow("ollama")  # only one trial at a time
    b.success("ollama")
    assert b.state("ollama") == "closed" and b.allow("ollama")


def test_failed_trial_opens_again() -> None:
    b, now = breaker()
    for _ in range(FAILURES):
        b.failure("ollama")
    now[0] += COOL_DOWN_S
    assert b.allow("ollama")
    b.failure("ollama")
    assert not b.allow("ollama")
    now[0] += COOL_DOWN_S
    assert b.allow("ollama")
