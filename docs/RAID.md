# RAID log

Risks, assumptions, issues and dependencies for CiteGate. Review at the end of each phase. Closed items stay in the table with their closing date. Decisions go in `DECISIONS.md`, not here.

Started 2026-12-15, in Phase 0.

## Risks

Something that may happen and would hurt the project.

| Id | Risk | Likelihood | Impact | Mitigation | Status |
|---|---|---|---|---|---|
| R-01 | A forgotten cloud resource keeps billing | Medium | High | Budget alert from Terraform; `terraform destroy` after each cloud period; check the billing report (Phases 6 and 9) | Open |
| R-02 | The tunnel to the home PC exposes Ollama | Low | High | Cloudflare Access service token accepted only from the gateway; Ollama on `127.0.0.1`; tunnel off when not in use | Open |
| R-03 | Free tiers and prices change before Phase 6 | Medium | Low | Check prices on the day of the first deploy and record them | Open |
| R-04 | Prompt or response text leaks into traces or logs | Medium | High | No text in spans or logs by design; canary test (Phase 4) | Open |
| R-05 | Scope grows (streaming, semantic cache, plugins) | Medium | Medium | Non-goals in `PRD.md` section 6; extra ideas go to "After v1" | Open |
| R-06 | The risk-escalation rule looks better than it is, because the same authors wrote the phrase list and the test injections | High | Medium | State it as a limit in the Phase 8 report | Open |
| R-07 | First cloud deploy (IAM, OIDC) takes longer than planned | Medium | Medium | Follow the deploy steps in small checked parts; the local stack stays usable | Open |
| R-08 | A copyleft dependency is added by mistake | Low | Medium | License check in each phase that adds a package | Open |
| R-09 | A hosted route loses Claude's thinking blocks between turns, because the OpenAI shape has no field for them, so tool-use turns may fail or change behavior | Medium | Medium | Test a hosted tool-use conversation before the Phase 8 hosted runs; keep local routes as the default | Open |

## Assumptions

Something taken as true for planning. Check each one; if it turns out false, move it to Issues.

| Id | Assumption | How it is checked | Status |
|---|---|---|---|
| A-01 | CiteFlow's runner accepts a provider object, so a harness can run it through the gateway without editing CiteFlow | Phase 1: one dev scenario end to end | Closed 2026-12-15: `dev-clean_match-01` ran through the gateway on the local model and the fake provider with CiteFlow's `run_one` and an unedited checkout (D-020) |
| A-02 | CiteFlow's scorer reads cost correctly from runs made through the gateway | Phase 1: score one run file | Closed 2026-12-15: the scorer reads cost from each record; the fake run showed $0.0024 for 20 calls. The provider name must still be `ollama`, `anthropic` or `fake` (D-018) |
| A-03 | CiteTune's sealed set rebuilds with the same SHA-256 | Phase 8: rebuild and compare | Open |
| A-04 | Postgres alone meets the latency targets at demo load (D-001) | Phase 7 load test | Checked (D-035): locally yes (overhead p95 25 ms); on the cloud on the line (96 to 101 ms against 100 ms), set by about five database calls of 22 ms each |

## Issues

Something that is wrong now and needs action.

| Id | Issue | Action | Status |
|---|---|---|---|

## Dependencies

Something outside the project that the work needs.

| Id | Dependency | Needed by | Status |
|---|---|---|---|
| D-01 | CiteFlow, public, pinned commit | Phase 1 | Available (commit `a1c8997`, D-038) |
| D-02 | CiteTune code and the local model `citetune-q4-half-flag4:4b` in Ollama | Phase 1 | Available |
| D-03 | Anthropic API key with billing | Phase 1 | Available (from CiteFlow) |
| D-04 | Google Cloud account with billing on | Phase 6 | Available (used in three cloud periods, D-041) |
| D-05 | Cloudflare account (tunnel and Access) | Phase 6 | Not set up |
| D-06 | Grafana Cloud account (or the chosen trace receiver) | Phase 4 | Not set up |
| D-07 | Serverless Postgres account | Phase 6 | Not set up |
| D-08 | Jira space for CiteGate | Phase 0 | Available (space GATE, created 2026-12-15; one epic per phase, GATE-1 to GATE-10) |
