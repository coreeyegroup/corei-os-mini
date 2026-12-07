-- 1.30.0 strategy intelligence: one strategy case per strategy (stages Idea → Retired with gates G0–G6), one five-layer
-- definition per version, research runs beyond the backtest (robustness, regime, capacity), gate results, live
-- metrics with health and edge decay, champion/challenger, strategy portfolio proposals and decision traces.

CREATE TABLE IF NOT EXISTS si_cases (
    strategy_id       UUID PRIMARY KEY REFERENCES cfg_strategies(id) ON DELETE RESTRICT,
    stage             TEXT NOT NULL DEFAULT 'IDEA' CHECK (stage IN ('IDEA', 'DRAFT', 'RESEARCH', 'VALIDATED', 'PAPER', 'PILOT', 'LIVE', 'PAUSED', 'RETIRED')),
    hypothesis        TEXT NOT NULL DEFAULT '' CHECK (length(hypothesis) <= 2000),
    expected_regime   TEXT NOT NULL DEFAULT '' CHECK (length(expected_regime) <= 500),
    failure_condition TEXT NOT NULL DEFAULT '' CHECK (length(failure_condition) <= 1000),
    owner             TEXT,
    mode              TEXT CHECK (mode IN ('RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL')),   -- NULL = the policy's mode
    box_type          TEXT NOT NULL DEFAULT '' CHECK (box_type IN ('', 'WHITE', 'BLACK')),
    algo_id           TEXT NOT NULL DEFAULT '' CHECK (length(algo_id) <= 80),
    logic_hash        TEXT,
    allowed_regimes   JSONB NOT NULL DEFAULT '[]',
    tags              TEXT[] NOT NULL DEFAULT '{}',
    version           INTEGER NOT NULL DEFAULT 1,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS si_case_events (
    id          UUID PRIMARY KEY,
    strategy_id UUID NOT NULL REFERENCES cfg_strategies(id) ON DELETE RESTRICT,
    kind        TEXT NOT NULL CHECK (kind IN ('CREATED', 'STAGE', 'GATE', 'WAIVER', 'DECAY', 'HEALTH', 'PROPOSAL', 'APPROVAL', 'NOTE',
                                              'COMPLIANCE', 'RETIRE', 'PORTFOLIO', 'CHALLENGER', 'REGIME', 'RESEARCH')),
    from_stage  TEXT,
    to_stage    TEXT,
    gate        TEXT,
    data        JSONB NOT NULL DEFAULT '{}',
    actor       TEXT NOT NULL,
    reason      TEXT NOT NULL DEFAULT '',
    at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS si_case_events_case ON si_case_events (strategy_id, at DESC);
CREATE OR REPLACE FUNCTION si_case_events_append_only() RETURNS trigger AS $si$
BEGIN
    RAISE EXCEPTION 'si_case_events is append-only';
END;
$si$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS si_case_events_no_change ON si_case_events;
CREATE TRIGGER si_case_events_no_change BEFORE UPDATE OR DELETE ON si_case_events FOR EACH ROW EXECUTE FUNCTION si_case_events_append_only();

CREATE TABLE IF NOT EXISTS si_definitions (
    strategy_version_id UUID PRIMARY KEY REFERENCES cfg_strategy_versions(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL DEFAULT 'RULES' CHECK (kind IN ('RULES', 'GRAPH', 'OPTIONS_STRUCTURE')),
    layers      JSONB NOT NULL,          -- universe, signal, sizing, risk, execution
    hash        TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS si_runs (
    id                  UUID PRIMARY KEY,
    kind                TEXT NOT NULL CHECK (kind IN ('ROBUSTNESS', 'REGIME', 'CAPACITY', 'CHALLENGER', 'OPTIONS', 'PORTFOLIO')),
    strategy_id         UUID REFERENCES cfg_strategies(id) ON DELETE SET NULL,
    strategy_version_id UUID,
    backtest_id         UUID,
    inputs_hash         TEXT NOT NULL,
    params              JSONB NOT NULL DEFAULT '{}',
    result              JSONB NOT NULL,
    created_by          TEXT NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS si_runs_recent ON si_runs (strategy_id, kind, created_at DESC);

CREATE TABLE IF NOT EXISTS si_gate_results (
    id          UUID PRIMARY KEY,
    strategy_id UUID NOT NULL REFERENCES cfg_strategies(id) ON DELETE CASCADE,
    gate        TEXT NOT NULL CHECK (gate IN ('G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6')),
    passed      BOOLEAN NOT NULL,
    checks      JSONB NOT NULL,
    mode        TEXT NOT NULL,
    evaluated_by TEXT NOT NULL,
    at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS si_gate_results_case ON si_gate_results (strategy_id, gate, at DESC);

CREATE TABLE IF NOT EXISTS si_live_metrics (
    deployment_id UUID PRIMARY KEY REFERENCES cfg_deployments(id) ON DELETE CASCADE,
    strategy_id   UUID NOT NULL,
    trades        INTEGER NOT NULL DEFAULT 0,
    metrics       JSONB NOT NULL DEFAULT '{}',
    health        INTEGER NOT NULL DEFAULT 100 CHECK (health BETWEEN 0 AND 100),
    health_parts  JSONB NOT NULL DEFAULT '{}',
    decay         TEXT NOT NULL DEFAULT 'OK' CHECK (decay IN ('OK', 'WATCH', 'DECAY', 'NO_DATA')),
    decay_since   TIMESTAMPTZ,
    shortfall     JSONB NOT NULL DEFAULT '{}',
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS si_challengers (
    id                     UUID PRIMARY KEY,
    champion_deployment_id UUID NOT NULL REFERENCES cfg_deployments(id) ON DELETE CASCADE,
    challenger_version_id  UUID NOT NULL REFERENCES cfg_strategy_versions(id) ON DELETE CASCADE,
    status                 TEXT NOT NULL DEFAULT 'RUNNING' CHECK (status IN ('RUNNING', 'PROMOTE', 'KEEP', 'ENDED')),
    started_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at               TIMESTAMPTZ,
    result                 JSONB NOT NULL DEFAULT '{}',
    created_by             TEXT NOT NULL,
    reason                 TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS si_portfolio (
    id          UUID PRIMARY KEY,
    method      TEXT NOT NULL,
    weights     JSONB NOT NULL,        -- [{deployment_id, strategy, weight_pct, applied_weight}]
    stats       JSONB NOT NULL DEFAULT '{}',
    status      TEXT NOT NULL DEFAULT 'PROPOSED' CHECK (status IN ('PROPOSED', 'APPROVED', 'REJECTED')),
    proposed_by TEXT NOT NULL,
    decided_by  TEXT,
    decided_at  TIMESTAMPTZ,
    reason      TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS si_traces (
    id             UUID PRIMARY KEY,
    at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    deployment_id  UUID NOT NULL,
    signal_id      UUID,
    outcome        TEXT NOT NULL,
    stage          TEXT NOT NULL,
    target         TEXT,
    current_qty    NUMERIC(38, 12),
    target_qty     NUMERIC(38, 12),
    reasons        JSONB NOT NULL DEFAULT '[]',
    context        JSONB NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS si_traces_dep ON si_traces (deployment_id, at DESC);

CREATE TABLE IF NOT EXISTS si_monitor_runs (
    id          UUID PRIMARY KEY,
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    holder      TEXT NOT NULL,
    ms          INTEGER NOT NULL,
    deployments INTEGER NOT NULL,
    events      INTEGER NOT NULL,
    errors      JSONB NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS si_monitor_runs_at ON si_monitor_runs (at DESC);
