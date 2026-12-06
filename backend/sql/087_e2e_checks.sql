-- 1.24.0 (DEC-172): end-to-end checks — one checked run of the whole flow on a deployment (price → signal → risk →
-- order → fill → position → close → flat → reconciled), each step timed. Insert-and-update by the check itself;
-- a passed run also writes a gov_evidence row (gap E2E-FLOW).
CREATE TABLE IF NOT EXISTS tr_e2e_runs (
    id             UUID PRIMARY KEY,
    deployment_id  UUID NOT NULL REFERENCES cfg_deployments(id) ON DELETE CASCADE,
    track          TEXT NOT NULL CHECK (track IN ('PAPER', 'DEMO', 'LIVE')),
    outcome        TEXT NOT NULL DEFAULT 'RUNNING' CHECK (outcome IN ('RUNNING', 'PASSED', 'FAILED')),
    steps          JSONB NOT NULL DEFAULT '[]'::jsonb,
    started_by     TEXT NOT NULL,
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at    TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS tr_e2e_runs_recent ON tr_e2e_runs (started_at DESC);
