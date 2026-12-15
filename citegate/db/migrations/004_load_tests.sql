-- Load-test summaries for the dashboard (docs/TRD.md section 8). Phase 7 writes real runs;
-- `python -m citegate.db seed-demo` adds synthetic ones (synthetic = true).
CREATE TABLE load_tests (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL,
    target text NOT NULL,
    run_at timestamptz NOT NULL DEFAULT now(),
    duration_s integer NOT NULL CHECK (duration_s > 0),
    requests integer NOT NULL CHECK (requests >= 0),
    error_rate double precision NOT NULL CHECK (error_rate BETWEEN 0 AND 1),
    p50_ms double precision NOT NULL,
    p95_ms double precision NOT NULL,
    p99_ms double precision NOT NULL,
    overhead_p50_ms double precision,
    synthetic boolean NOT NULL DEFAULT false
);
