-- Routing rules, the exact-match cache and the usage ledger (docs/TRD.md section 6).

-- steps: [{"provider": "...", "model": "...", "timeout_s": n}, ...], tried in order.
CREATE TABLE routes (
    name text PRIMARY KEY,
    steps jsonb NOT NULL CHECK (jsonb_typeof(steps) = 'array' AND jsonb_array_length(steps) > 0),
    cache_ttl_s integer NOT NULL DEFAULT 0 CHECK (cache_ttl_s >= 0),
    is_default boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX routes_one_default ON routes (is_default) WHERE is_default;

-- The rules that replace Phase 2's fixed route (D-025). The local rule is the default and falls
-- back to the fake provider; the hosted rule answers only with CITEGATE_ALLOW_HOSTED=true.
INSERT INTO routes (name, steps, cache_ttl_s, is_default) VALUES
    ('citetune-q4-half-flag4:4b',
     '[{"provider": "ollama", "model": "citetune-q4-half-flag4:4b", "timeout_s": 600},
       {"provider": "fake", "model": "fake", "timeout_s": 30}]', 3600, true),
    ('fake', '[{"provider": "fake", "model": "fake", "timeout_s": 30}]', 3600, false),
    ('claude-haiku-5-5',
     '[{"provider": "anthropic", "model": "claude-haiku-5-5", "timeout_s": 120}]', 3600, false);

-- hash covers the rule and the normalized request; only the response is stored, never the prompt.
CREATE TABLE cache_entries (
    hash text PRIMARY KEY,
    response jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);

-- One row per routed request. No prompt or response text (rule 2).
CREATE TABLE requests (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id text NOT NULL UNIQUE,
    key_id bigint NOT NULL REFERENCES api_keys (id),
    route text NOT NULL,
    model_answered text,
    attempts jsonb NOT NULL,
    status integer NOT NULL,
    input_tokens integer NOT NULL DEFAULT 0,
    output_tokens integer NOT NULL DEFAULT 0,
    cost_microusd bigint NOT NULL DEFAULT 0,
    latency_ms integer NOT NULL,
    cache_hit boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX requests_created_at ON requests (created_at);
