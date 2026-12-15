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
