# Technical Requirements Document: CiteGate

Version: 0.1 (draft for review). Read with `docs/PRD.md`.

## 1. Architecture overview

```
client (CiteFlow harness, curl, k6)
   |  POST /v1/chat/completions   Authorization: Bearer <key>   X-CiteGate-Tag: <rule>
   v
CiteGate API (FastAPI, one container)
   1. key check        hash lookup in Postgres
   2. limits           rate limit window + spending budget (Postgres, one transaction)
   3. cache            exact-match lookup (Postgres table, TTL)
   4. route            rule -> ordered list of models, each with a timeout
   5. provider calls   Ollama | Anthropic | fake; fallback + circuit breaker
   6. ledger + trace   usage row (Postgres), OpenTelemetry spans and metrics
   v
response (OpenAI shape) + X-Request-ID + X-CiteGate-Model

Dashboard (React) -> admin API (/api/admin/*, session login) -> Postgres ledger
Traces and metrics -> OTLP exporter -> local collector (or any OTLP/HTTP receiver)

Cloud: Cloud Run (gateway + dashboard in one image) | serverless Postgres | Secret Manager
       | Artifact Registry | budget alert | all made by Terraform, deployed by GitHub Actions (OIDC)
Home PC: Ollama (CiteTune 4B) on 127.0.0.1 <- Cloudflare Tunnel <- Access service token (gateway only)
```

Local development runs the same container next to Postgres and an OpenTelemetry collector in Docker Compose, and Ollama on the host.

## 2. Technology choices

| Part | Choice | Reason |
|---|---|---|
| Language and API | Python 3.13, FastAPI, uvicorn, pydantic, pydantic-settings | Same as the sibling projects |
| HTTP client | httpx2 (as in CiteFlow) | Timeouts and a fake transport for tests |
| Hosted provider | `anthropic` SDK | Same as CiteFlow; prices from a table in code |
| Database | Postgres 17 (Docker locally; serverless Postgres in the cloud); asyncpg (D-021); SQL migrations | One shared store for limits, cache and ledger across instances |
| Tracing | OpenTelemetry SDK and OTLP exporter | Vendor-neutral; any OTLP/HTTP receiver can be set (only the local collector is checked, D-043) |
| Web | React 19, TypeScript, Vite, Vitest, ESLint; Cite design system | Same as CiteFlow |
| Container | One Docker image, non-root, health check | Same pattern as CiteFlow D-060 |
| Cloud | Google Cloud Run (scale to zero, billed per use), Secret Manager, Artifact Registry | One managed container service; removal by Terraform |
| Infrastructure as code | Terraform, pinned version, binary fetched into `.tools/` with a pinned SHA-256 | Nothing installed outside the project |
| CI/CD | GitHub Actions; Workload Identity Federation (OIDC) for deploys | No stored cloud keys |
| Tunnel | Cloudflare Tunnel with an Access service token | No open port on the home network |
| Load tests | k6, binary fetched into `.tools/` with a pinned SHA-256 | Scripted, repeatable, a JSON summary |

No LangChain, LiteLLM or other gateway library: the gateway is the project. Every dependency's license is checked before it is added (no AGPL or other copyleft; weak copyleft needs a recorded decision).

## 3. Components

```
citegate/
  __init__.py, __main__.py      version; runs uvicorn on 127.0.0.1:8500
  config.py                     Settings (CITEGATE_*)
  api/
    app.py                      create_app(settings); /v1 routes; /api/status
    admin.py                    admin routes and login (Phase 5)
    errors.py                   one error shape, request id
    schemas.py                  OpenAI-compatible request and response models
  auth/keys.py                  key creation (shown once), hashing, lookup
  limits/                       rate limit, spending budget
  cache/                        request hash, lookup, store, TTL
  routing/                      rules, fallback, circuit breaker
  providers/                    base protocol, ollama.py, anthropic.py, fake.py, prices.py
  ledger/                       usage rows, cost
  telemetry/                    OpenTelemetry setup, span helpers, metrics
  db/                           connect, migrations/*.sql, migrate CLI
evaluation/                     CiteFlow harness, routing rules, report (Phase 8)
loadtest/                       k6 scripts and report writer (Phase 7)
infra/                          Terraform (Phase 6)
web/                            dashboard (Phase 5)
tools/                          check_env.py, export_openapi.py, check_personal_info.py,
                                secret_scan.py, fetch helpers for terraform and k6
tests/
docs/                           PRD, TRD, IMPLEMENTATION_PLAN, DECISIONS, RAID
```

Ports: API `127.0.0.1:8500`, web dev server `127.0.0.1:5178` (siblings use 8000 to 8400 and 5173 to 5177).

## 4. Request lifecycle

1. Read `Authorization: Bearer`. Unknown or revoked key: 401. The key's hash is looked up; the key itself is never logged.
2. Validate the body against the OpenAI-compatible schema. `stream: true`: 400.
3. Rate limit: a fixed one-minute window counter per key in Postgres (`INSERT ... ON CONFLICT ... RETURNING`). Over the limit: 429 with `Retry-After`.
4. Cache: hash of the normalized body and the rule name. Hit: return the stored response, record a ledger row with cost 0 and `cache_hit = true`.
5. Route: the rule named by `X-CiteGate-Tag`; without the header, the rule named like the request's `model`, else the default rule (D-025). An unknown tag: 404. The rule gives an ordered list of `(provider, model, timeout_s)`.
6. For each model in order: skip it if its circuit is open; for a hosted model, reserve the maximum cost against the key's and the global daily budget in one transaction (not enough budget: 402, no call made); call it with its timeout; on success, validate the response (tool calls name listed tools and carry JSON arguments) and stop; on failure, record the attempt, update the circuit and try the next model.
7. All models failed: 502 with the list of attempts (no provider text).
8. Write the ledger row (real tokens and cost; the unused reservation is released), end the trace, and return the response with `X-Request-ID`, `X-CiteGate-Model` and `X-CiteGate-Cost-Microusd`.

## 5. Providers

```python
class Provider(Protocol):
    name: str
    def max_cost_microusd(self, request: ChatRequest, model: str) -> int: ...
    async def complete(self, request: ChatRequest, model: str, timeout_s: float) -> Completion: ...
```

`Completion` holds the assistant message, the finish reason, the token counts and the real cost in micro-dollars; the API layer builds the OpenAI response from it and adds the cost in the `X-CiteGate-Cost-Microusd` header (D-017).

- **Ollama:** translate to and from `/api/chat` (tools included), so the provider works with any Ollama version the siblings use. Cost 0.
- **Anthropic:** translate OpenAI messages and tools to the Messages API and back. Prices from a table in code for each allowed model; an unknown model is refused. Off unless `CITEGATE_ALLOW_HOSTED=true`.
- **Fake:** fixed or scripted responses, a set delay and a set failure rate; used by tests and load tests.

## 6. Data model (Postgres)

| Table | Columns (main) |
|---|---|
| `api_keys` | id, name, key_hash, rate_per_minute, daily_limit_microusd, created_at, revoked_at |
| `rate_windows` | key_id, window_start, count |
| `budget_days` | scope (key id or global), day, reserved_microusd, spent_microusd |
| `routes` | name, steps (JSON: provider, model, timeout_s), cache_ttl_s, is_default |
| `cache_entries` | hash, response (JSON), created_at, expires_at |
| `requests` | id, request_id, key_id, route, model_answered, attempts (JSON), status, input_tokens, output_tokens, cost_microusd, latency_ms, cache_hit, created_at |
| `admin_users` | id, username, password_hash |

Money is stored as integer micro-dollars, as in CiteFlow. Prompt and response text are stored only in `cache_entries`, and only for cacheable requests; the ledger stores no text.

## 7. Observability

- Spans: `gateway.request` with children `auth`, `limits`, `cache`, `provider.attempt` (one per attempt: provider, model, outcome, tokens), `ledger`.
- Attributes never hold prompt or response text; a test fails if a known canary string from a request appears in any exported span or log line.
- Metrics: `citegate.requests`, `citegate.errors`, `citegate.latency` (histogram), `citegate.cost_microusd`, `citegate.cache_hits`, `citegate.fallbacks`, labelled by model, route and key name.
- Locally an OpenTelemetry collector prints to the console; in the cloud no receiver is connected, so tracing is off there (D-043). With no endpoint set, tracing is off and `/api/status` says so.

## 8. API

| Method and path | Auth | Purpose |
|---|---|---|
| `POST /v1/chat/completions` | API key | Chat with tools, non-streaming |
| `GET /v1/models` | API key | Models the key's rules can reach |
| `GET /api/status` | none | Service state; null for parts not checked |
| `POST /api/admin/login`, `POST /api/admin/logout`, `GET /api/admin/session` | none / session | Dashboard login (argon2, signed cookie, rate-limited) and the session check |
| `GET /api/admin/overview` | session | Totals for a time range |
| `GET /api/admin/requests`, `GET /api/admin/requests/{id}` | session | Ledger rows and one request with its attempts |
| `GET/POST/DELETE /api/admin/keys` | session | List, create (key shown once), revoke |
| `GET /api/admin/routes`, `PUT /api/admin/routes/{name}` | session | Routing rules: list, create or replace one |
| `GET /api/admin/loadtests` | session | Stored load-test summaries |

## 9. Configuration

| Variable | Default | Notes |
|---|---|---|
| `CITEGATE_DATABASE_URL` | none | Postgres URL; required to serve `/v1` |
| `CITEGATE_OLLAMA_URL` | `http://127.0.0.1:11434` | http or https only |
| `CITEGATE_OLLAMA_ACCESS_ID`, `CITEGATE_OLLAMA_ACCESS_SECRET` | empty | Cloudflare Access service token for the tunnel; both or neither |
| `CITEGATE_WEB_DIR` | empty | Built dashboard to serve at `/`; set in the container image |
| `CITEGATE_ALLOW_HOSTED` | `false` | Must be true before any Anthropic call |
| `ANTHROPIC_API_KEY` | empty | Never logged |
| `CITEGATE_GLOBAL_DAILY_LIMIT_USD` | `1.00` | On top of each key's limit |
| `CITEGATE_OTLP_ENDPOINT`, `CITEGATE_OTLP_HEADERS` | empty | Empty: tracing off |
| `CITEGATE_ADMIN_PASSWORD_HASH` | empty | Argon2 hash of the one dashboard password; empty: no login |
| `CITEGATE_SESSION_SECRET` | empty | At least 32 characters; required when deployed |
| `CITEGATE_DEPLOYED` | `false` | True: secure cookies, required secrets, listen on `0.0.0.0` inside the container only |

## 10. Deployment (Phase 6)

- Terraform state in a Cloud Storage bucket created by a one-time bootstrap step (documented); everything else in `infra/`.
- Resources: Artifact Registry repository, Cloud Run service (min instances 0, max instances small, concurrency set), service account with least privilege, Secret Manager secrets, Workload Identity pool and provider for GitHub, budget with an alert.
- Serverless Postgres (Neon, free plan) is created by hand (D-031); its direct URL goes to Secret Manager.
- `docs/DEPLOY.md`: bootstrap, apply, deploy, check, destroy, and how to confirm in the billing report that nothing is left.

## 11. Evaluation (Phases 7 and 8)

- **Load tests:** k6 scenarios against the fake provider (cache miss, cache hit, over-limit key, one provider failing), locally and on Cloud Run, including a cold start from zero. The report gives p50, p95, p99, error rate and the overhead the gateway adds, against the targets in PRD section 7.
- **Routing evaluation:** a harness in `evaluation/` imports CiteFlow at its pinned commit, implements CiteFlow's `ModelProvider` protocol by calling the gateway's `/v1/chat/completions`, and calls CiteFlow's own run and score functions (CiteFlow's runner accepts a provider object), as CiteTune's sealed runner did. CiteFlow files are not edited. The test set is CiteTune's sealed set (100 scenarios), rebuilt from CiteTune's code and checked against its recorded SHA-256. Four rules are written down before any run; one pass each; plus one outage run.
- CiteFlow's `Provider` enum accepts only `ollama`, `anthropic` and `fake`, and its database checks the value, so the harness names the provider behind the gateway and puts the gateway in the model name (`citegate/<model>`). The scorer reads cost from each record, not from the name; checked on one dev scenario in Phase 1 (D-018).

## 12. Security

- Keys stored as hashes; admin passwords with argon2; signed session cookies; login rate limit; an Origin check on admin writes (as in CiteFlow).
- No prompt or response text in logs or spans.
- Hosted calls are off by default and limited by budgets checked before the call.
- The tunnel accepts only the Access service token; Ollama binds to `127.0.0.1`.
- Secrets live in `.env` locally (git-ignored) and in Secret Manager in the cloud. gitleaks scans the full history in CI.
- `CITEGATE_DEPLOYED=true` refuses to start without the required secrets.

## 13. Testing strategy

- Unit tests with the fake provider and a fake transport for Ollama and Anthropic: translation both ways, limits, cache, fallback order, circuit breaker, budget reservation and release, error shapes.
- Database tests against a real Postgres (Docker locally, a service container in CI), marked so they are skipped with a clear message when no test database is set.
- A canary test that no request text reaches spans or logs.
- Web: Vitest and Testing Library, as in CiteFlow.
- Terraform: `terraform fmt -check` and `terraform validate` in CI (no cloud access in CI tests).

## 14. Open technical questions

1. Rate limit window: fixed one-minute window (simple, a burst at the edge) or sliding? Default fixed; recorded as a decision.
2. Normalizing requests for the cache key: decided in Phase 3 (D-025): the rule name, messages, tools, temperature and max_tokens; `model` and unknown fields such as `user` are left out.
3. Cloud Run concurrency and max instances for the demo: decided in Phase 7 (D-035): region `us-east5` next to the database, concurrency 20, max instances 2, min instances 0.
