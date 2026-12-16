# Load-test report (Phase 7)

Synthetic prompts against the fake provider, so the numbers show the gateway itself, not a model.
`python -m loadtest.run` writes the results part of this file; the text around it is kept.

## Method

- Tool: k6 2.4.0 (`python -m tools.fetch_k6`), script `loadtest/gateway.js`, runner `loadtest/run.py`.
- Four scenarios, one after another: **cache_miss** (a new prompt each request, rule `fake`),
  **cache_hit** (the same prompt each request), **failing_provider** (rule `loadtest-failover`:
  `fake-fail`, which always fails, then `fake`. Both steps are the provider `fake`, so the
  second step's success keeps the circuit closed and every request makes the failing call
  first: the slower case of a failing provider) and **over_limit** (a key with 60 requests a minute; its 429s are counted apart).
- Each scenario: constant virtual users (VUs) with no pause, for a fixed time.
- **Latency** is what k6 measures from the client. **Gateway overhead** is the gateway's own time
  from the `Server-Timing: gateway` header: the whole request, the ledger write included, less
  the time inside provider calls. With the fake provider the provider time is close to 0.
- **Error rate** counts every answer that is not 200 or 429.
- **Cold start**: the first request to Cloud Run after the service had no instance.

## Targets (PRD section 7)

| Metric | Target |
|---|---|
| Gateway overhead, p95, cache miss, fake provider | under 50 ms locally; under 100 ms on the cloud |
| Error rate under the load test, fake provider | under 1% (429s from intended limits counted apart) |

## Results

<!-- results:start -->
### local, 2026-12-16 18:45 UTC (10 VUs, 30 s per scenario)

| Scenario | Requests | Errors | 429s | p50 ms | p95 ms | p99 ms | Overhead p50 ms | Overhead p95 ms |
|---|---|---|---|---|---|---|---|---|
| cache_miss | 12374 | 0.00% | 0 | 23.2 | 28.6 | 33.2 | 21.2 | 26.3 |
| cache_hit | 12396 | 0.00% | 0 | 23.0 | 29.5 | 33.4 | 21.0 | 27.0 |
| failing_provider | 12140 | 0.00% | 0 | 23.6 | 29.5 | 34.1 | 21.6 | 26.9 |
| over_limit | 8805 | 0.00% | 8685 | 7.9 | 10.2 | 10.9 | 7.1 | 8.9 |

| Target | Measured | Result |
|---|---|---|
| Gateway overhead p95, cache miss: under 50 ms | 26.3 ms | pass |
| Error rate, cache_miss: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, cache_hit: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, failing_provider: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, over_limit: under 1% (429s apart) | 0.00% (8685 429s) | pass |

<!-- results:end -->
