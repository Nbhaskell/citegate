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
- **Error rate** counts every answer that is not 200 or 429. Latency and overhead are
  measured on 200 answers only, so the over_limit row describes its few requests under the limit.
- **Cold start**: the first request to Cloud Run after the service had no instance.

## Targets (PRD section 7)

| Metric | Target |
|---|---|
| Gateway overhead, p95, cache miss, fake provider | under 50 ms locally; under 100 ms on the cloud |
| Error rate under the load test, fake provider | under 1% (429s from intended limits counted apart) |

## Summary

| Target | Local (19:50) | Cloud (final setup, 20:12) |
|---|---|---|
| Gateway overhead p95, cache miss | 24.6 ms: **pass** (under 50 ms) | 100.8 ms: **miss** by 0.8 ms (under 100 ms); 96.0 ms at 19:42 with the same code |
| Error rate, every scenario | 0.00%: **pass** | 0.00%: **pass** (40 VUs: 0.10%, pass) |
| Cold start | not applicable | 7.2 s for the first request (recorded; no target) |

The cloud overhead is on the line of its target. Its cause was measured: from Cloud Run, one query to Neon takes about 22 ms (a test job in `us-east5`), and a request makes about five database calls (key, rate limit, rule, cache, ledger). Locally the same calls take about 4 ms each.

### Cloud runs in order (all on 2026-12-16, fake provider)

| Time UTC | Setup | VUs | Overhead p50 / p95 (cache miss) | Errors | Finding |
|---|---|---|---|---|---|
| 19:26 | `us-central1`, concurrency 40 | 10 | 181 / 212 ms | 0% | Overhead about 7 times the local value |
| 19:28 | same | 40 | 281 / 351 ms | 1.05% | 500s "waiting too long for an available instance" while the second instance started |
| 19:35 | `us-east5` (Columbus, next to Neon in Ohio), concurrency 40 | 10 | 178 / 202 ms | 0% | Distance between regions is not the main cause |
| 19:42 | same, pool reset changed | 10 | 90 / 96 ms | 0% | asyncpg ran a reset query (one more round trip) at each connection release; now it only rolls back an open transaction |
| 19:45 | same | 40 | 251 / 310 ms | 0% | 40 requests per instance wait for its 10 pool connections |
| 19:48 | same, **concurrency 20** | 40 | 95 / 177 ms | 0.10% | About 195 requests a second; the second instance starts sooner |
| 20:12 | same, after 22 minutes with no instance | 10 | 93 / 101 ms | 0% | Cold start 7.2 s: container start, migration check, then about 4 s of app start |

### Choices from the results (D-035)

- **Region `us-east5`**, next to the Neon database (AWS `us-east-2`). Tier 1 for Cloud Run and inside the free tier.
- **Concurrency 20, max instances 2**: 20 is two requests per pool connection, so a busy instance hands work to the second one sooner; 2 instances carried 40 VUs (about 195 requests a second) with 0.10% errors, far above the demo's load.
- **Min instances 0** stays: the cold start (7.2 s) is paid only by the first request after an idle period, and an always-on instance is not free.
- Not done (records only): fewer database calls per request (one connection for the whole request, or one combined query for key and rate limit) would cut the cloud overhead further; a Neon connection pooler was not needed at this load.

## Results

<!-- results:start -->
### cloud, 2026-12-16 20:12 UTC (10 VUs, 30 s per scenario)

| Scenario | Requests | Errors | 429s | p50 ms | p95 ms | p99 ms | Overhead p50 ms | Overhead p95 ms |
|---|---|---|---|---|---|---|---|---|
| cache_miss | 1542 | 0.00% | 0 | 191.2 | 204.8 | 264.0 | 92.7 | 100.8 |
| cache_hit | 1564 | 0.00% | 0 | 190.6 | 201.5 | 236.2 | 92.5 | 99.8 |
| failing_provider | 1565 | 0.00% | 0 | 190.7 | 201.8 | 252.7 | 92.6 | 99.9 |
| over_limit | 348 | 0.00% | 288 | 190.9 | 198.4 | 233.9 | 91.9 | 94.0 |

Cold start (first request after no instance): 7196 ms; the next request: 277 ms.

| Target | Measured | Result |
|---|---|---|
| Gateway overhead p95, cache miss: under 100 ms | 100.8 ms | miss |
| Error rate, cache_miss: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, cache_hit: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, failing_provider: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, over_limit: under 1% (429s apart) | 0.00% (288 429s) | pass |

### local, 2026-12-16 19:50 UTC (10 VUs, 30 s per scenario)

| Scenario | Requests | Errors | 429s | p50 ms | p95 ms | p99 ms | Overhead p50 ms | Overhead p95 ms |
|---|---|---|---|---|---|---|---|---|
| cache_miss | 12824 | 0.00% | 0 | 22.3 | 27.4 | 33.2 | 19.9 | 24.6 |
| cache_hit | 12916 | 0.00% | 0 | 22.4 | 26.5 | 29.7 | 19.9 | 23.6 |
| failing_provider | 12447 | 0.00% | 0 | 23.1 | 27.9 | 31.6 | 20.6 | 25.0 |
| over_limit | 10314 | 0.00% | 10194 | 6.3 | 7.9 | 9.6 | 5.8 | 6.9 |

| Target | Measured | Result |
|---|---|---|
| Gateway overhead p95, cache miss: under 50 ms | 24.6 ms | pass |
| Error rate, cache_miss: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, cache_hit: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, failing_provider: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, over_limit: under 1% (429s apart) | 0.00% (10194 429s) | pass |

### cloud, 2026-12-16 19:48 UTC (40 VUs, 30 s per scenario)

| Scenario | Requests | Errors | 429s | p50 ms | p95 ms | p99 ms | Overhead p50 ms | Overhead p95 ms |
|---|---|---|---|---|---|---|---|---|
| cache_miss | 3851 | 0.10% | 0 | 201.5 | 288.7 | 563.7 | 95.1 | 177.3 |
| cache_hit | 5819 | 0.00% | 0 | 197.7 | 246.5 | 289.3 | 96.8 | 143.0 |
| failing_provider | 5929 | 0.00% | 0 | 195.9 | 243.7 | 288.3 | 97.9 | 142.2 |
| over_limit | 356 | 0.00% | 296 | 188.3 | 197.7 | 203.0 | 90.0 | 96.3 |

| Target | Measured | Result |
|---|---|---|
| Gateway overhead p95, cache miss: under 100 ms | 177.3 ms | miss |
| Error rate, cache_miss: under 1% (429s apart) | 0.10% (0 429s) | pass |
| Error rate, cache_hit: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, failing_provider: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, over_limit: under 1% (429s apart) | 0.00% (296 429s) | pass |

### cloud, 2026-12-16 19:45 UTC (40 VUs, 30 s per scenario)

| Scenario | Requests | Errors | 429s | p50 ms | p95 ms | p99 ms | Overhead p50 ms | Overhead p95 ms |
|---|---|---|---|---|---|---|---|---|
| cache_miss | 3395 | 0.00% | 0 | 349.3 | 420.8 | 478.0 | 251.4 | 309.7 |
| cache_hit | 3889 | 0.00% | 0 | 325.4 | 399.6 | 441.2 | 227.0 | 298.1 |
| failing_provider | 5680 | 0.00% | 0 | 200.9 | 273.0 | 332.1 | 102.0 | 171.8 |
| over_limit | 335 | 0.00% | 239 | 191.5 | 204.2 | 207.8 | 92.5 | 99.4 |

| Target | Measured | Result |
|---|---|---|
| Gateway overhead p95, cache miss: under 100 ms | 309.7 ms | miss |
| Error rate, cache_miss: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, cache_hit: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, failing_provider: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, over_limit: under 1% (429s apart) | 0.00% (239 429s) | pass |

### cloud, 2026-12-16 19:42 UTC (10 VUs, 30 s per scenario)

| Scenario | Requests | Errors | 429s | p50 ms | p95 ms | p99 ms | Overhead p50 ms | Overhead p95 ms |
|---|---|---|---|---|---|---|---|---|
| cache_miss | 1564 | 0.00% | 0 | 188.7 | 202.0 | 267.0 | 90.3 | 96.0 |
| cache_hit | 1569 | 0.00% | 0 | 189.2 | 206.4 | 259.8 | 89.8 | 94.5 |
| failing_provider | 1584 | 0.00% | 0 | 188.1 | 200.4 | 251.4 | 90.2 | 95.7 |
| over_limit | 342 | 0.00% | 262 | 191.0 | 201.3 | 206.4 | 87.1 | 95.2 |

| Target | Measured | Result |
|---|---|---|
| Gateway overhead p95, cache miss: under 100 ms | 96.0 ms | pass |
| Error rate, cache_miss: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, cache_hit: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, failing_provider: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, over_limit: under 1% (429s apart) | 0.00% (262 429s) | pass |

### cloud, 2026-12-16 19:35 UTC (10 VUs, 30 s per scenario)

| Scenario | Requests | Errors | 429s | p50 ms | p95 ms | p99 ms | Overhead p50 ms | Overhead p95 ms |
|---|---|---|---|---|---|---|---|---|
| cache_miss | 1050 | 0.00% | 0 | 278.1 | 306.4 | 536.1 | 177.7 | 202.1 |
| cache_hit | 1078 | 0.00% | 0 | 277.2 | 298.0 | 340.8 | 177.5 | 194.1 |
| failing_provider | 1083 | 0.00% | 0 | 277.7 | 297.0 | 315.7 | 177.4 | 193.5 |
| over_limit | 251 | 0.00% | 191 | 273.3 | 288.6 | 294.8 | 173.1 | 181.5 |

| Target | Measured | Result |
|---|---|---|
| Gateway overhead p95, cache miss: under 100 ms | 202.1 ms | miss |
| Error rate, cache_miss: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, cache_hit: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, failing_provider: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, over_limit: under 1% (429s apart) | 0.00% (191 429s) | pass |

### cloud, 2026-12-16 19:28 UTC (40 VUs, 30 s per scenario)

| Scenario | Requests | Errors | 429s | p50 ms | p95 ms | p99 ms | Overhead p50 ms | Overhead p95 ms |
|---|---|---|---|---|---|---|---|---|
| cache_miss | 1718 | 1.05% | 0 | 370.0 | 477.7 | 10489.3 | 281.0 | 351.1 |
| cache_hit | 1969 | 0.00% | 0 | 674.0 | 826.9 | 927.6 | 587.7 | 734.6 |
| failing_provider | 1840 | 0.00% | 0 | 698.2 | 850.0 | 939.2 | 606.5 | 757.0 |
| over_limit | 256 | 0.00% | 196 | 265.1 | 285.7 | 296.8 | 176.2 | 192.8 |

| Target | Measured | Result |
|---|---|---|
| Gateway overhead p95, cache miss: under 100 ms | 351.1 ms | miss |
| Error rate, cache_miss: under 1% (429s apart) | 1.05% (0 429s) | miss |
| Error rate, cache_hit: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, failing_provider: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, over_limit: under 1% (429s apart) | 0.00% (196 429s) | pass |

### cloud, 2026-12-16 19:26 UTC (10 VUs, 30 s per scenario)

| Scenario | Requests | Errors | 429s | p50 ms | p95 ms | p99 ms | Overhead p50 ms | Overhead p95 ms |
|---|---|---|---|---|---|---|---|---|
| cache_miss | 1068 | 0.00% | 0 | 272.3 | 308.3 | 533.9 | 181.4 | 211.9 |
| cache_hit | 1097 | 0.00% | 0 | 271.4 | 292.6 | 306.6 | 182.4 | 201.6 |
| failing_provider | 1096 | 0.00% | 0 | 270.7 | 293.4 | 484.9 | 181.1 | 199.2 |
| over_limit | 242 | 0.00% | 122 | 265.8 | 278.0 | 291.5 | 176.4 | 181.7 |

| Target | Measured | Result |
|---|---|---|
| Gateway overhead p95, cache miss: under 100 ms | 211.9 ms | miss |
| Error rate, cache_miss: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, cache_hit: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, failing_provider: under 1% (429s apart) | 0.00% (0 429s) | pass |
| Error rate, over_limit: under 1% (429s apart) | 0.00% (122 429s) | pass |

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
