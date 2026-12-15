# Decisions

Decisions the planning documents do not cover in full. Each entry says what was chosen and why. Newest last.

## Planning

### D-001. Postgres only in v1, no Redis
Chosen on 2026-12-15 while the planning documents were drafted. Rate limits, the cache and the spending ledger all live in Postgres. The spending budget must be durable and exact, so it needs a transactional store anyway; at demo scale (a few requests a second, one or two instances) a fixed-window counter and a cache table in the same database are fast enough, and one fewer service means one fewer account, secret and bill. Redis becomes the better choice when many instances share hot counters at high request rates; it is listed under "After v1" in the plan.

### D-002. Ports 8500 and 5178
The sibling projects use 8000 to 8400 for their APIs and 5173 to 5177 for their web dev servers, so CiteGate takes the next free pair: API `127.0.0.1:8500`, web `127.0.0.1:5178`.

## Phase 0

### D-003. Packages created, empty modules not
`TRD.md` section 3 lists the package folders. Each sub-package has an empty `__init__.py` so imports work, but no module files: each module is created in the phase that builds it, so there are no stubs that suggest work that does not exist. `evaluation/`, `loadtest/` and `infra/` are created in the phases that fill them.

### D-004. LF line endings
`.gitattributes` sets `eol=lf` for text files, so Windows checkouts and Linux CI see the same bytes.

### D-005. Assistant-instruction files untracked
`CLAUDE.md`, `CLAUDE.local.md` and `.claude/` are git-ignored, as in the sibling projects.

### D-006. Pinned dependencies in two files; ruff and strict mypy
Python 3.13 in `.venv`. Runtime packages are pinned from `pip freeze` in `requirements.txt`; development tools (pytest, ruff, mypy, httpx2 for FastAPI's test client) in `requirements-dev.txt`, which includes `requirements.txt`. Same file names, versions and lint rules as CiteFlow: ruff line length 100 with `E, F, I, B, UP, SIM, RUF`, `web` and `docs` excluded; mypy strict with the pydantic plugin. Phase 0 installs only FastAPI, uvicorn and pydantic-settings; httpx2 moves to the runtime file in Phase 1, when the providers use it. Other packages (Anthropic SDK, psycopg, OpenTelemetry) are added in the phase that uses them, each after a license check.

### D-007. License check of the Python environment
All 32 installed packages were checked on 2026-12-15 with the project-prep license report: MIT, BSD, Apache-2.0 and PSF licenses, and one weak-copyleft package, `pathspec` 1.1.1 (MPL-2.0), a dependency of mypy. It is a development tool that is not shipped or changed, so it is accepted on the same terms as the development-only MPL-2.0 packages in CiteFlow.

### D-008. Settings and the status route before the gateway exists
`config.py` has one `Settings` class; each field is bound to the variable name in `TRD.md` section 9, and empty values fall back to the defaults, so a blank line in `.env` never switches anything on. Phase 0 has only the two settings that exist: `CITEGATE_OLLAMA_URL` (http or https only) and `CITEGATE_ALLOW_HOSTED` (false by default). The app is built by `create_app(settings)`, so tests never read a developer's `.env`. The API binds to `127.0.0.1:8500` as a constant, because there are no keys or logins until Phases 2 and 5. `GET /api/status` reports the parts that exist and `null` for providers, database, tracing and spend, which are built later, so nothing is reported as working before it is checked.

### D-009. Web skeleton, proxy and generated API types
The web app is written by hand from CiteFlow's Phase 0 skeleton (no `npm create`), with the same pinned versions as CiteFlow: React 19.3.1, Vite 8.3.7, TypeScript 5.9.3, Vitest 5.1.0, ESLint 10. The Vite dev server on `127.0.0.1:5178` proxies `/api` to the API on `127.0.0.1:8500`, so the browser sees one origin and the API needs no CORS settings. The proxy uses the object form with `changeOrigin: false`, which keeps the browser's Host header; CiteFlow needed this for its Origin check on writes, and CiteGate's admin API gets the same check in Phase 5. API types are generated from the app's OpenAPI schema (`python -m tools.export_openapi`, then `npm run gen:api`); both files are committed, and a test fails when `web/openapi.json` is stale. The page shows the status, a loading state, an error state, the demo-data label and a hosted-model label. Checked in the browser through the proxy on 2026-12-15.

### D-010. License check of the web packages
All 236 installed npm packages were checked on 2026-12-15. Three need a note, the same three as in CiteFlow: `caniuse-lite` (CC-BY-4.0, browser support data) and `lightningcss` with its Windows binary (MPL-2.0), all pulled in by Vite as development tools and not shipped in the built app's code. Accepted on the same terms as in CiteFlow.

### D-011. Environment check
`tools/check_env.py` is CiteFlow's check, cut to what CiteGate needs: Python 3.13, Node.js, Docker with a running engine (Postgres runs in Docker from Phase 2), Ollama, and the CiteTune model `citetune-q4-half-flag4:4b`. That model is not on the Ollama registry, so the hint points to CiteTune's reproduction steps instead of an `ollama pull` command. Standard library only, so it runs before the virtual environment exists; all machine access goes through an injected `Probes` object, so its tests need no network or binaries. It never installs anything and exits 0 unless `--strict`. Terraform and k6 are not checked here: they are fetched into `.tools/` with pinned checksums in the phases that use them.

### D-012. Personal-information guard
`tools/check_personal_info.py` and the `pre-commit` and `commit-msg` hooks are the same as in CiteFlow and CiteTune. The pre-commit hook checks staged files for personal email addresses, local user paths, assistant attribution lines and, in Markdown, wording that names a person as the actor and first person; the commit-msg hook checks the commit message for attribution lines and first person. A role inside the product and a user story ("As an operator, I ...") are allowed. CI runs the check on every tracked file. It reports file, line and label but never the matched text. It does not catch every possible personal detail (for example a name in a sentence), so the pre-publish checklist reviews the repository again before it is made public.

### D-013. Secret scan with a pinned gitleaks
`tools/secret_scan.py` downloads gitleaks 8.30.1 (MIT; the latest release on 2026-12-15) from its GitHub release into the git-ignored `.tools/` folder and checks it against SHA-256 values pinned in the script, so nothing is installed outside the project and a changed download is refused. The pre-commit hook scans staged files; CI scans the full history. `.gitleaks.toml` extends gitleaks' built-in rules and adds no allowlist. Findings are redacted, so a found secret is never printed. A missing gitleaks fails the hook instead of skipping it. The first full-history scan (6 commits) found nothing.

### D-014. CI
`.github/workflows/ci.yml` is CiteFlow's workflow: a Python job (ruff check, ruff format check, mypy, pytest, the personal-information check on every tracked file, and the gitleaks scan of the full history, which needs `fetch-depth: 0`) and a web job (ESLint, TypeScript, Vitest, and a regenerate-and-diff of the API types). Actions are at major version 7 (`checkout` 7.0.1, `setup-python` 7.1.0 and `setup-node` 7.2.0 were the latest on 2026-12-15). No job needs a model, a database or a network service. The same commands pass locally, and the pinned requirements install into a fresh virtual environment with `pip check` clean.

### D-015. First CI result and Phase 0 acceptance
The private repository `Nbhaskell/citegate` was created on 2026-12-15. The first CI run on commit `5dd440d` passed: Python job 24 s, web job 12 s. Phase 0 acceptance checked on 2026-12-15: 93 Python tests and 7 web tests pass; ruff, ruff format, mypy, ESLint and TypeScript are clean; `/api/status` answers and the web page shows it through the proxy; the environment check reports every item present; the hooks refused a fake email and user path, a token-shaped string, an attribution line and first-person wording. Phase 1 has not started.

### D-016. Phase 1 dependencies and their licenses
httpx2 2.18.1 (with httpcore2 and truststore) moved from `requirements-dev.txt` to `requirements.txt`, as planned in D-006, because the Ollama provider uses it at run time. The Anthropic SDK 2.21.0 was added on 2026-12-15 with its new dependencies `jiter` 0.19.0 (MIT), `docstring_parser` 0.18.0 (MIT) and `sniffio` 1.3.1 (MIT or Apache-2.0); the SDK itself is Apache-2.0 and is built on httpx2. No copyleft package was added. The Anthropic prices in `citegate/providers/prices.py` are CiteFlow's table, checked against the published prices on 2026-12-15; the Haiku 5.5 cache-read price is not published in the checked source, so it is set to the input price, which is never below the real one.

### D-017. One fixed route, the request's model, and no hosted step in Phase 1
The fixed route has two steps: `citetune-q4-half-flag4:4b` through Ollama (timeout 600 s, as CiteFlow's own Ollama provider) and `fake`. The request's `model` field picks the step, and `GET /v1/models` lists them; an unknown model gets 404 `model_not_found`. The Anthropic provider is built and tested with a fake client, but is not in the route: a hosted call must reserve its maximum cost against a budget before it is made, and budgets come in Phase 2. Providers return a `Completion` (message, finish reason, tokens, real cost) instead of the OpenAI response, so cost stays out of the OpenAI body; the API returns it in `X-CiteGate-Cost-Microusd`, next to `X-Request-ID` and `X-CiteGate-Model`. The fake provider has a fixed reply and a small made-up price (`fake` in the price table), so a cost that is not 0 can be followed end to end. Every error has one shape (`error.message`, `type`, `code`, `request_id`, and `attempts` for 502); validation errors name the fields but never repeat their values, so no prompt text is echoed. `stream: true` gets 400 `stream_not_supported`. The Ollama provider keeps CiteFlow's context settings (`num_ctx` 32,768, a size check that refuses instead of cutting, and `think` for models that support it); the reasoning text is not returned, because the OpenAI shape has no field for it.

### D-018. CiteFlow harness
`evaluation/citeflow_gateway.py` implements CiteFlow's `ModelProvider` by calling `/v1/chat/completions` over HTTP and calls CiteFlow's own `header`, `run_one` and `load_run` (as CiteTune's sealed runner does). It runs in CiteFlow's virtual environment with `PYTHONPATH=.tools\citeflow`, from a clone at tag `v0.9-deploy-ready` (commit `a81626d`); CiteFlow files are not edited. `evaluation/` has no `__init__.py`, so it does not hide CiteFlow's own `evaluation` package. The translation functions import nothing from CiteFlow, so CiteGate's tests and mypy check them; mypy ignores the missing CiteFlow modules. CiteFlow's `Provider` enum has only `ollama`, `anthropic` and `fake`, and its database checks the value, so the run file names the provider behind the gateway (`ollama` or `fake`) and the model is `citegate/<model>`; the scorer reads cost from each record, not from the name. The cost of each call comes from the `X-CiteGate-Cost-Microusd` header. Run files go to the git-ignored `data/runs/`.
