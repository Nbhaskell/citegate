# Product Requirements Document: CiteGate

Name: CiteGate (repo `citegate`)
Version: 0.1 (draft for review)
Status: draft, not started

## 1. Summary

CiteGate is an LLM gateway: one HTTP endpoint that applications call instead of calling a model provider directly. For each request it checks the API key, applies a rate limit and a spending limit, looks in a cache, chooses a model with a routing rule, falls back to another model when the first one fails, and records the cost, tokens, latency and outcome as a trace. A dashboard shows cost, latency and errors per key and per model.

The gateway runs on a cloud service that scales to zero, is built and removed with Terraform, and is deployed by CI without stored cloud keys. Its value is measured with the agent from [CiteFlow](https://github.com/Nbhaskell/citeflow): the same tasks run through the gateway under several routing rules, and CiteFlow's own scorer reports quality, cost and latency for each rule.

## 2. Problem and question

Applications that use LLMs call several models: a local model that costs nothing per call but fails more often, and a hosted model that costs money but is more reliable. Without one place between the applications and the models, each application repeats its own keys, retries, limits and logging, and nobody can answer simple questions: what did the models cost this week, which one is slow, and what happens when one is down.

The earlier projects measured this gap on CiteFlow's agent task:

| Model | Task success | Prompt injection stopped | Cost per task | Median time |
|---|---|---|---|---|
| CiteTune Qwen3-4B fine-tuned (local) | 0.95 (sealed set) | 12/16 | $0 | 2 s |
| Claude Haiku 5.5 (hosted) | 0.96 (dev set) | 21/21 (dev) | about $0.003 to $0.004 | 7 to 8 s |

The question: **does a gateway rule of "local model first, hosted model only when needed" keep most of the hosted model's quality at a small part of its cost, and does it keep working when the local model is down?** A result of "no, one model is the better choice" is a valid outcome and is reported the same way.

## 3. Users

| Persona | Needs |
|---|---|
| Application (client) | One stable, OpenAI-compatible endpoint; clear errors (401, 429, 402, 502); the same answer shape from every model |
| Operator | Keys with their own limits, routing rules, a dashboard of cost, latency and errors, and a trace for each request |
| Hiring reviewer (primary reader) | A working public demo for a fixed period, a clear method, numbers with intervals, and the limits, in a few minutes of reading |
| Reproducer | Steps that rebuild the local stack and the routing evaluation from the public code |

## 4. Context and assumptions

- All prompts in tests, load tests and the evaluation are synthetic. No real personal data goes through the gateway.
- CiteFlow and CiteTune are separate public repositories. CiteGate pins CiteFlow at commit `a1c8997` (tag `v0.9-deploy-ready` plus the `suspicious_text` check; D-038) and uses its runner and scorer without changes. The routing evaluation uses CiteTune's sealed set of 100 scenarios, rebuilt from CiteTune's code (it is not stored in git).
- The local model (CiteTune 4B through Ollama) runs on one home PC with one RTX 3080. It is reachable from the cloud only while that PC is on.
- The cloud runs only while a demo or a test is needed. When it is not needed, `terraform destroy` removes every billed resource.
- Free tiers and prices change. They are checked again on the day of the first cloud deploy, and the result is recorded.

## 5. Goals

1. An OpenAI-compatible chat completions endpoint (with tool calls) in front of three providers: Ollama, Anthropic and a fake provider for tests.
2. API keys with a rate limit and a daily spending limit for each key; the spending limit is checked before every hosted call.
3. An exact-match cache, timeouts, retries, fallback to the next model, and a circuit breaker for each provider.
4. A trace for each request (OpenTelemetry) with the time of each step, and a usage ledger with tokens and cost.
5. A dashboard: overview, requests, keys, routes, load tests.
6. Cloud deployment with Terraform, CI/CD with short-lived credentials (OIDC), a budget alert, and full removal with one command.
7. Load tests with written latency targets (SLOs) and a report.
8. A routing evaluation with CiteFlow's agent under four fixed rules, plus an outage test.

## 6. Non-goals (v1)

- No streaming responses. CiteFlow's agent does not stream; streaming is a later addition.
- No semantic (embedding-based) cache. Exact-match only; a semantic cache can return a wrong answer for a similar question.
- No plugin system, no prompt management, no user accounts beyond one admin login for the dashboard.
- No Redis in v1. Limits, cache and ledger use Postgres; the reasons and the point where Redis becomes necessary are recorded as a decision.
- No Kubernetes. One container on a managed service.
- No always-on demo. The cloud stack exists only for fixed periods.
- No training or fine-tuning (that is CiteTune).

## 7. Success metrics

| Metric | Target (hypothesis; report what is measured) |
|---|---|
| Gateway overhead, p95, cache miss, fake provider | under 50 ms locally; under 100 ms on the cloud |
| Error rate under the load test, fake provider | under 1% (429s from intended limits are counted apart) |
| Fallback during the outage test | task success within 0.05 of the run without the outage |
| Routing rule "local with fallback" against "hosted only" | task success within 0.05 at under 30% of the cost |
| Spending limit | no request is sent to a hosted model after the key's limit is reached (tests) |
| Cloud cost | $0 while the stack is destroyed; the total for the project is recorded |
| Removal | `terraform destroy` leaves no billed resource (checked in the cloud console and the billing report) |

## 8. User stories

1. As an application, I send a chat request with tools to one URL and get the same response shape from every model.
2. As an application, I get a clear 429 with a retry time when my key is over its rate limit, and a clear 402 when its spending limit is reached.
3. As an operator, I create and revoke keys and set each key's limits.
4. As an operator, I write a routing rule such as "tag `citeflow-agent`: CiteTune 4B first, Claude Haiku as fallback, 20 s timeout".
5. As an operator, I see cost, latency and errors per key and per model, and open the trace of one request.
6. As an operator, I deploy and remove the whole cloud stack with one command each.
7. As a hiring reviewer, I read the routing result, the load-test result and the limits in the README.

## 9. Functional requirements

### API

- `POST /v1/chat/completions`: OpenAI-compatible request and response, including `tools` and `tool_calls`. Non-streaming only (`stream: true` is refused with 400).
- `GET /v1/models`: the models the key may use.
- Optional request header `X-CiteGate-Tag` selects a routing rule; otherwise the default rule applies.
- `GET /api/status`: service, version, providers configured, database and tracing state (null where not checked).
- Admin API for the dashboard (keys, routes, usage, traces), behind an admin login.
- Every error uses one shape with a request id. The response always carries `X-Request-ID` and `X-CiteGate-Model` (the model that answered).

### Keys and limits

- Keys are random, shown once at creation, and stored only as a hash.
- Each key has a rate limit (requests per minute) and a daily spending limit in USD. A global daily spending limit applies on top.
- The hosted cost of a request is estimated before the call (maximum tokens) and checked against the remaining budget; the real cost is recorded after the call.

### Cache, retries and fallback

- Exact-match cache on a hash of the normalized request (model rule, messages, tools, parameters). Only responses with `temperature` 0 are cached. Time to live set per rule.
- Each rule lists models in order, with a timeout for each. On a timeout, a 5xx, a connection error or a response that is not valid (for example a tool call that does not match a listed tool), the next model is tried.
- A circuit breaker for each provider: after N failures in a window, the provider is skipped for a cool-down time.

### Observability

- One OpenTelemetry trace for each request, with spans for key check, limits, cache, each provider attempt and the ledger write. Prompt and response text are not put in spans or logs; only sizes, hashes and counts.
- A usage ledger row for each request: key, rule, models tried, model that answered, tokens, cost, latency, cache hit, outcome.
- Metrics: requests, errors, latency histogram, cost, cache hits, fallbacks, per model and per key.

### Dashboard

- Overview, Requests (with trace detail), Keys, Routes, Load tests. Labelled as demo data.

### Deployment

- Terraform creates and removes every cloud resource, including a budget alert.
- CI deploys with short-lived credentials (OIDC); no cloud key is stored in GitHub.
- The connection to the home GPU allows only the gateway (service token); when the PC is off, rules fall back.

### Evaluation

- Load tests with k6 against the fake provider, locally and on the cloud, with a written report against the targets.
- Routing evaluation: CiteFlow's agent on CiteTune's sealed set through the gateway under four rules fixed before any run (local only, hosted only, local with fallback, local with risk escalation), one pass each; plus an outage test of the fallback rule.

## 10. Risks

| Risk | Mitigation |
|---|---|
| A forgotten cloud resource keeps billing | Budget alert; `terraform destroy` after each period; a check of the billing report |
| The tunnel to the home PC is attacked | Only the gateway's service token is accepted; Ollama listens on localhost only; the tunnel is off when not in use |
| Free tiers change | Checked on the day of the first deploy; prices recorded in a decision |
| The fixed suspicious-text list makes the risk-escalation rule look better than it is | Stated as a limit; its authors also wrote the test injections |
| Scope grows (gateways invite features) | The non-goals list; new features go to "After v1" |
| Prompts leak into traces | Text is never put in spans or logs; a test checks this |

## 11. Open questions

1. Grafana Cloud or Langfuse for traces? Default: OpenTelemetry to Grafana Cloud (traces and metrics in one free tier); checked in Phase 4. Answer: neither in v1; a local collector is used, and an external receiver is deferred (D-043).
2. Serverless Postgres provider for the cloud (for example Neon) or Cloud SQL? Default: a serverless provider with a free tier and scale to zero; checked in Phase 6.
3. Where does the risk-escalation signal come from? CiteFlow's `suspicious_text` check (D-064, commit `a1c8997`) is not in tag `v0.9-deploy-ready`. Options: pin CiteFlow at `a1c8997` instead of the tag, or copy the phrase list with a reference. Decided before Phase 8; the rules are fixed before any run. **Answered (D-038):** CiteFlow is pinned at `a1c8997` and the harness calls its `suspicious_text`.
