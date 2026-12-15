# CiteGate

> **Work in progress.** This project is under construction and is not ready to use.

> **Demo data.** Every prompt, key name and request in tests, load tests and the evaluation is synthetic. No real personal or business data goes through this gateway.

CiteGate is an LLM gateway: one OpenAI-compatible endpoint between applications and model providers. For each request it checks the API key, applies a rate limit and a spending limit, looks in a cache, chooses a model with a routing rule, falls back to another model when the first one fails, and records cost, tokens and latency as a trace. A dashboard shows cost, latency and errors per key and per model. The cloud stack is built and removed with Terraform. The routing rules are evaluated with the agent from [CiteFlow](https://github.com/Nbhaskell/citeflow) and the fine-tuned model from [CiteTune](https://github.com/Nbhaskell/citetune).

**Hosted models are off unless `CITEGATE_ALLOW_HOSTED=true`, and every hosted call is checked against a spending limit before it is made.**

## Status

Phase 0 (repository and tooling) is in progress. The API answers `GET /api/status` only; the gateway routes, keys, limits, cache, tracing, dashboard and cloud deployment are built in Phases 1 to 9. See `docs/IMPLEMENTATION_PLAN.md`.

## Run it (Windows, PowerShell)

Needs Python 3.13 and Node.js 20.19 or newer.

## Documentation

Planning documents are in `docs/`. Start with `docs/PRD.md`, then `docs/TRD.md`. Decisions the plans do not cover are in `docs/DECISIONS.md`; risks, assumptions, issues and dependencies are in `docs/RAID.md`.

## License

MIT. See `LICENSE`.
