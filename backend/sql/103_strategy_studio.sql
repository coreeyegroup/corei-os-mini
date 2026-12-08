-- 1.31.0 Strategy Studio re-architecture (DEC-180): one definition per strategy version (schema 2), revisions of a
-- draft, one research-job record for every research engine, run overrides with an expiry, options-structure paper runs,
-- the decision pipeline per deployment and its steps in the decision trace. Nothing is dropped or renamed.

ALTER TABLE si_definitions ADD COLUMN IF NOT EXISTS schema_version int NOT NULL DEFAULT 1;
ALTER TABLE si_definitions ADD COLUMN IF NOT EXISTS definition jsonb;          -- the whole v2 definition (layers + logic + plan + test settings)

CREATE TABLE IF NOT EXISTS studio_revisions (
    id uuid PRIMARY KEY,
    strategy_version_id uuid NOT NULL REFERENCES cfg_strategy_versions(id) ON DELETE CASCADE,
    number int NOT NULL,
    definition jsonb NOT NULL,
    hash text NOT NULL,
    view text NOT NULL DEFAULT 'CODE' CHECK (view IN ('GUIDED', 'RULES', 'GRAPH', 'CODE', 'OPTIONS', 'ASSISTANT', 'IMPORT')),
    note text NOT NULL DEFAULT '',
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (strategy_version_id, number)
);

CREATE TABLE IF NOT EXISTS studio_research_jobs (
    id uuid PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('BACKTEST', 'SCAN', 'CAMPAIGN', 'OPTIMISE', 'WALK_FORWARD', 'ROBUSTNESS', 'REGIME', 'CAPACITY',
                                      'OTHER_MARKETS', 'VALIDATION', 'FUNNEL', 'CHALLENGER')),
    strategy_id uuid REFERENCES cfg_strategies(id) ON DELETE CASCADE,
    strategy_version_id uuid REFERENCES cfg_strategy_versions(id) ON DELETE CASCADE,
    logic_hash text NOT NULL DEFAULT '',
    inputs_hash text NOT NULL DEFAULT '',
    window_from timestamptz,
    window_to timestamptz,
    status text NOT NULL DEFAULT 'QUEUED' CHECK (status IN ('QUEUED', 'RUNNING', 'DONE', 'FAILED')),
    verdict text NOT NULL DEFAULT '' CHECK (verdict IN ('', 'PASS', 'FAIL', 'WARN', 'INFO')),
    params jsonb NOT NULL DEFAULT '{}',
    result jsonb NOT NULL DEFAULT '{}',
    source_table text NOT NULL DEFAULT '',
    source_id uuid,
    error text NOT NULL DEFAULT '',
    trial boolean NOT NULL DEFAULT true,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS studio_research_jobs_strategy ON studio_research_jobs(strategy_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS studio_research_jobs_source ON studio_research_jobs(source_table, source_id) WHERE source_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS si_overrides (
    id uuid PRIMARY KEY,
    deployment_id uuid NOT NULL REFERENCES cfg_deployments(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('WEIGHT', 'PAUSE', 'NOTE')),
    value jsonb NOT NULL DEFAULT '{}',
    previous jsonb NOT NULL DEFAULT '{}',
    reason text NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'EXPIRED', 'ENDED')),
    ended_at timestamptz,
    ended_by text
);
CREATE INDEX IF NOT EXISTS si_overrides_active ON si_overrides(status, expires_at);

CREATE TABLE IF NOT EXISTS si_structure_runs (
    id uuid PRIMARY KEY,
    strategy_version_id uuid REFERENCES cfg_strategy_versions(id) ON DELETE SET NULL,
    underlying text NOT NULL,
    mode text NOT NULL DEFAULT 'PAPER' CHECK (mode IN ('PAPER', 'LIVE')),
    status text NOT NULL DEFAULT 'PLANNED' CHECK (status IN ('PLANNED', 'OPENING', 'OPEN', 'HALTED', 'CLOSED')),
    structure text NOT NULL,
    legs jsonb NOT NULL DEFAULT '[]',
    limits jsonb NOT NULL DEFAULT '{}',
    greeks jsonb NOT NULL DEFAULT '{}',
    events jsonb NOT NULL DEFAULT '[]',
    pnl numeric(28, 8) NOT NULL DEFAULT 0,
    reason text NOT NULL DEFAULT '',
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- The decision pipeline of a deployment (SI-4): each stage ON, ADVISORY (recorded, never blocks) or OFF; empty = defaults.
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS pipeline jsonb NOT NULL DEFAULT '{}';
-- One step per pipeline stage, and the per-condition values of the rule, for "why" (SI-16).
ALTER TABLE si_traces ADD COLUMN IF NOT EXISTS steps jsonb NOT NULL DEFAULT '[]';
