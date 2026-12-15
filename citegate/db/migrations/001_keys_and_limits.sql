-- Keys, rate windows and daily budgets (docs/TRD.md section 6). Money is integer micro-dollars.

CREATE TABLE api_keys (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE,
    key_hash text NOT NULL UNIQUE,
    rate_per_minute integer NOT NULL CHECK (rate_per_minute > 0),
    daily_limit_microusd bigint NOT NULL CHECK (daily_limit_microusd >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz
);

CREATE TABLE rate_windows (
    key_id bigint NOT NULL REFERENCES api_keys (id),
    window_start timestamptz NOT NULL,
    count integer NOT NULL,
    PRIMARY KEY (key_id, window_start)
);

-- scope is 'global' or 'key:<id>'; reserved is held for calls in flight, spent is settled.
CREATE TABLE budget_days (
    scope text NOT NULL,
    day date NOT NULL,
    reserved_microusd bigint NOT NULL DEFAULT 0 CHECK (reserved_microusd >= 0),
    spent_microusd bigint NOT NULL DEFAULT 0 CHECK (spent_microusd >= 0),
    PRIMARY KEY (scope, day)
);
