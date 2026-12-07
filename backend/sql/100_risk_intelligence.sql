-- 1.28.0 (DEC-177): Risk intelligence — the gate becomes a loop: profile → budgets → gate → live monitor and trading
-- states → response playbooks → review. Additive only: every existing limit, switch and decision row keeps working.

-- Limits: three more scopes (desk, broker, user), new kinds, warning ladder, soft limits, adaptive tightening,
-- temporary limits (expiry), effective-from, manual/strategy applicability, and the budget that produced a limit.
ALTER TABLE risk_limits DROP CONSTRAINT IF EXISTS risk_limits_scope_check;
ALTER TABLE risk_limits ADD CONSTRAINT risk_limits_scope_check
    CHECK (scope IN ('FIRM', 'ACCOUNT', 'STRATEGY', 'INSTRUMENT', 'DEPLOYMENT', 'DESK', 'BROKER', 'USER'));
ALTER TABLE risk_limits DROP CONSTRAINT IF EXISTS risk_limits_kind_check;
ALTER TABLE risk_limits ADD CONSTRAINT risk_limits_kind_check CHECK (kind IN ('MAX_ORDER_QTY', 'MAX_POSITION_QTY', 'MAX_OPEN_ORDERS',
    'MAX_ORDERS_PER_MINUTE', 'MAX_DAILY_LOSS', 'MAX_DRAWDOWN_PCT', 'MAX_GROSS_EXPOSURE', 'MAX_INSTRUMENT_EXPOSURE', 'MAX_MARGIN_PCT',
    'MAX_VAR_PCT', 'MAX_ORDER_NOTIONAL', 'MAX_PRICE_DEVIATION_PCT', 'MAX_LEVERAGE', 'MAX_FIRM_GROSS_EXPOSURE', 'MAX_FIRM_NET_EXPOSURE',
    'MAX_FACTOR_GROSS', 'MAX_FACTOR_NET', 'MAX_OPTION_DELTA', 'MAX_OPTION_GAMMA', 'MAX_OPTION_VEGA',
    'MAX_OPEN_POSITIONS', 'MAX_TRADES_PER_DAY', 'MAX_LOSING_STREAK', 'MIN_SECONDS_BETWEEN_TRADES', 'MAX_CONCENTRATION_PCT',
    'MAX_BROKER_EXPOSURE', 'MAX_SPREAD_PCT', 'MAX_ES_PCT', 'MAX_RISK_PER_TRADE_PCT', 'MAX_HOLDING_MINUTES', 'MAX_STRESS_LOSS_PCT'));
ALTER TABLE risk_limits ADD COLUMN IF NOT EXISTS warn_levels JSONB NOT NULL DEFAULT '[50, 80, 95]';
ALTER TABLE risk_limits ADD COLUMN IF NOT EXISTS hard BOOLEAN NOT NULL DEFAULT true;        -- false = warn only (soft)
ALTER TABLE risk_limits ADD COLUMN IF NOT EXISTS adaptive JSONB;                             -- {"on": true, "floor": 0.5}
ALTER TABLE risk_limits ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;                    -- temporary limit
ALTER TABLE risk_limits ADD COLUMN IF NOT EXISTS effective_from TIMESTAMPTZ;
ALTER TABLE risk_limits ADD COLUMN IF NOT EXISTS applies_to TEXT NOT NULL DEFAULT 'BOTH' CHECK (applies_to IN ('BOTH', 'MANUAL', 'STRATEGY'));
ALTER TABLE risk_limits ADD COLUMN IF NOT EXISTS budget_id UUID;
DROP INDEX IF EXISTS risk_limits_one;
CREATE UNIQUE INDEX IF NOT EXISTS risk_limits_one ON risk_limits (scope, COALESCE(target_id, '00000000-0000-0000-0000-000000000000'::uuid), kind,
    COALESCE(factor, ''), applies_to) WHERE expires_at IS NULL;

ALTER TABLE risk_decisions ADD COLUMN IF NOT EXISTS explain TEXT;

-- Trading state per scope: ACTIVE (no row), REDUCING, HALTED, FLATTEN. The tightest covering state applies.
CREATE TABLE IF NOT EXISTS risk_states (
    id              UUID PRIMARY KEY,
    scope           TEXT NOT NULL CHECK (scope IN ('FIRM', 'ACCOUNT', 'STRATEGY', 'INSTRUMENT', 'DEPLOYMENT', 'DESK', 'BROKER', 'USER')),
    target_id       UUID,
    state           TEXT NOT NULL CHECK (state IN ('CAUTION', 'REDUCING', 'HALTED', 'FLATTEN')),
    size_factor     NUMERIC(6, 4) CHECK (size_factor IS NULL OR (size_factor > 0 AND size_factor <= 1)),
    cancel_working  TEXT NOT NULL DEFAULT 'RISK_ADDING' CHECK (cancel_working IN ('NONE', 'RISK_ADDING', 'ALL')),
    trigger         TEXT NOT NULL,
    reason          TEXT NOT NULL CHECK (length(reason) BETWEEN 3 AND 500),
    set_by          TEXT NOT NULL,
    since           TIMESTAMPTZ NOT NULL DEFAULT now(),
    auto_release_at TIMESTAMPTZ,
    playbook_code   TEXT,
    version         INTEGER NOT NULL DEFAULT 1,
    CHECK ((scope = 'FIRM') = (target_id IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS risk_states_one ON risk_states (scope, COALESCE(target_id, '00000000-0000-0000-0000-000000000000'::uuid));

-- Everything the loop noticed or did: warnings, state changes, signals, actions. Insert-only.
CREATE TABLE IF NOT EXISTS risk_events (
    id         UUID PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind       TEXT NOT NULL CHECK (kind IN ('WARNING', 'BREACH', 'STATE', 'SIGNAL', 'BEHAVIOUR', 'ACTION', 'MODEL', 'HEALTH', 'REPORT')),
    level      TEXT NOT NULL CHECK (level IN ('INFO', 'WARN', 'CRITICAL')),
    scope      TEXT,
    target_id  UUID,
    limit_kind TEXT,
    value      NUMERIC(38, 12),
    threshold  NUMERIC(38, 12),
    pct        NUMERIC(12, 4),
    message    TEXT NOT NULL,
    data       JSONB NOT NULL DEFAULT '{}',
    case_id    UUID
);
CREATE INDEX IF NOT EXISTS risk_events_recent ON risk_events (at DESC);

-- Latest utilisation of every limit at every scope it applies to (overwritten each tick).
CREATE TABLE IF NOT EXISTS risk_utilisation (
    scope      TEXT NOT NULL,
    target_id  UUID NOT NULL,
    mode       TEXT NOT NULL,
    kind       TEXT NOT NULL,
    value      NUMERIC(38, 12) NOT NULL,
    threshold  NUMERIC(38, 12) NOT NULL,
    pct        NUMERIC(12, 4) NOT NULL,
    level      INTEGER NOT NULL DEFAULT 0,              -- highest warning level crossed (0 = none)
    limit_id   UUID,
    projection_minutes INTEGER,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (scope, target_id, mode, kind)
);

-- Response playbooks: a trigger and ordered steps. Built-in ones are seeded and may be edited or switched off.
CREATE TABLE IF NOT EXISTS risk_playbooks (
    id         UUID PRIMARY KEY,
    code       TEXT NOT NULL UNIQUE CHECK (code ~ '^[A-Z][A-Z0-9_]{1,63}$'),
    name       TEXT NOT NULL,
    trigger    JSONB NOT NULL,
    steps      JSONB NOT NULL,
    modes      TEXT[] NOT NULL DEFAULT ARRAY['RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL', 'CUSTOM'],
    enabled    BOOLEAN NOT NULL DEFAULT true,
    built_in   BOOLEAN NOT NULL DEFAULT false,
    version    INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Each step a playbook ran (or waits to run for approval). trigger_key makes a step run once per trigger.
CREATE TABLE IF NOT EXISTS risk_actions (
    id            UUID PRIMARY KEY,
    trigger_key   TEXT NOT NULL,
    step_no       INTEGER NOT NULL,
    playbook_code TEXT NOT NULL,
    action        TEXT NOT NULL,
    scope         TEXT,
    target_id     UUID,
    status        TEXT NOT NULL CHECK (status IN ('DONE', 'WAITING', 'APPROVED', 'REJECTED', 'SKIPPED', 'FAILED')),
    detail        JSONB NOT NULL DEFAULT '{}',
    decided_by    TEXT,
    at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    due_at        TIMESTAMPTZ,
    UNIQUE (trigger_key, step_no)
);

-- Risk profile (appetite), insert-only versions; the newest is in force.
CREATE TABLE IF NOT EXISTS risk_profiles (
    id         UUID PRIMARY KEY,
    version    INTEGER NOT NULL UNIQUE,
    mode       TEXT NOT NULL CHECK (mode IN ('RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL', 'CUSTOM')),
    values     JSONB NOT NULL,
    reason     TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Budget tree: amounts per scope; children never exceed their parent; applying a node writes its limit.
CREATE TABLE IF NOT EXISTS risk_budgets (
    id         UUID PRIMARY KEY,
    parent_id  UUID REFERENCES risk_budgets(id) ON DELETE CASCADE,
    scope      TEXT NOT NULL CHECK (scope IN ('FIRM', 'ACCOUNT', 'STRATEGY', 'INSTRUMENT', 'DEPLOYMENT', 'DESK', 'BROKER', 'USER')),
    target_id  UUID,
    kind       TEXT NOT NULL CHECK (kind IN ('MAX_DAILY_LOSS', 'MAX_GROSS_EXPOSURE', 'MAX_VAR_PCT', 'MAX_DRAWDOWN_PCT')),
    amount     NUMERIC(38, 12) NOT NULL CHECK (amount >= 0),
    method     TEXT NOT NULL DEFAULT 'AMOUNT' CHECK (method IN ('AMOUNT', 'PERCENT_OF_PARENT', 'EQUAL')),
    note       TEXT NOT NULL DEFAULT '',
    version    INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((scope = 'FIRM') = (target_id IS NULL))
);

-- Breach cases: one per breach or state change, worked to closure with a cause and lessons.
CREATE TABLE IF NOT EXISTS risk_cases (
    id          UUID PRIMARY KEY,
    opened_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    status      TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'ACKNOWLEDGED', 'CLOSED')),
    severity    TEXT NOT NULL CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    scope       TEXT,
    target_id   UUID,
    title       TEXT NOT NULL,
    cause       TEXT CHECK (cause IS NULL OR cause IN ('MARKET_MOVE', 'SIZING', 'MODEL', 'OPERATIONAL', 'BEHAVIOUR', 'LIMIT_SETTING', 'OTHER')),
    owner       TEXT,
    notes       JSONB NOT NULL DEFAULT '[]',
    lessons     TEXT,
    due_at      TIMESTAMPTZ,
    closed_at   TIMESTAMPTZ,
    closed_by   TEXT,
    version     INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS risk_cases_open ON risk_cases (status, opened_at DESC);

CREATE TABLE IF NOT EXISTS risk_whatifs (
    id         UUID PRIMARY KEY,
    name       TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    input      JSONB NOT NULL,
    result     JSONB NOT NULL
);

-- Model runs (VaR methods, backtests, gap risk, reverse stress), reproducible by their input hash.
CREATE TABLE IF NOT EXISTS risk_model_runs (
    id          UUID PRIMARY KEY,
    kind        TEXT NOT NULL,
    account_id  UUID,
    inputs_hash TEXT NOT NULL,
    params      JSONB NOT NULL DEFAULT '{}',
    result      JSONB NOT NULL,
    created_by  TEXT NOT NULL,
    at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS risk_model_runs_recent ON risk_model_runs (kind, at DESC);

CREATE TABLE IF NOT EXISTS risk_reports (
    id         UUID PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN ('DAILY', 'WEEKLY', 'ON_DEMAND')),
    trading_day DATE NOT NULL,
    content    JSONB NOT NULL,
    created_by TEXT NOT NULL,
    at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Each monitor tick (health of the risk system itself); only the newest 2,000 are kept.
CREATE TABLE IF NOT EXISTS risk_monitor_runs (
    id        UUID PRIMARY KEY,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    holder    TEXT NOT NULL,
    ms        INTEGER NOT NULL,
    accounts  INTEGER NOT NULL,
    events    INTEGER NOT NULL,
    errors    JSONB NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS risk_monitor_runs_recent ON risk_monitor_runs (at DESC);

ALTER TABLE risk_stress_scenarios ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'HYPOTHETICAL'
    CHECK (kind IN ('HYPOTHETICAL', 'HISTORICAL_STYLE', 'EVENT', 'VOLATILITY'));

-- Risk intelligence settings (one policy row; every value editable in Risk › Risk settings).
INSERT INTO cfg_policies(key, value, updated_by) VALUES ('risk_intelligence', '{
  "mode": "PROFESSIONAL",
  "monitor_seconds": 5,
  "warn_channels_level": 80,
  "projection": true,
  "degraded_state": "REDUCING",
  "auto_release_next_day": false,
  "release_needs_second_person_live": true,
  "default_cancel_on_halt": "RISK_ADDING",
  "ops_signals": {"UNKNOWN_ORDER": "REDUCING", "RECON_BREAK": "REDUCING", "FEED_FROZEN": "REDUCING"},
  "behaviour": {"on": false, "trades_per_hour": 10, "losing_streak": 3, "cooldown_minutes": 30},
  "no_trade_windows": [],
  "square_off": [],
  "event_block": {"on": false, "before_minutes": 15, "after_minutes": 15, "importance": "HIGH"},
  "adaptive_lookback": {"short": 20, "long": 250},
  "report_time": "18:00",
  "backtest_days": 250
}'::jsonb, 'system') ON CONFLICT (key) DO NOTHING;

-- Scenario library (R16): illustrative scenarios in the style of past episodes. The moves are round, illustrative
-- numbers chosen for testing a book — they are NOT the recorded history of those episodes and say so in the name.
INSERT INTO risk_stress_scenarios(id, name, description, shocks, builtin, created_by, updated_by, kind) VALUES
 ('5e000000-0000-0000-0000-000000000101', 'Illustrative: equity crash (2008-style)', 'Indices and equities −20%, metals +5%, USD pairs −4% (illustrative, not recorded history)',
  '[{"match": "ASSET_CLASS", "value": "INDEX", "pct": "-20"}, {"match": "ASSET_CLASS", "value": "EQUITY", "pct": "-20"}, {"match": "ASSET_CLASS", "value": "METAL", "pct": "5"}, {"match": "CURRENCY", "value": "USD", "pct": "-4"}]',
  true, 'system', 'system', 'HISTORICAL_STYLE'),
 ('5e000000-0000-0000-0000-000000000102', 'Illustrative: risk-off week (2020-style)', 'Everything −12%, metals −6% (illustrative)',
  '[{"match": "ASSET_CLASS", "value": "METAL", "pct": "-6"}, {"match": "ALL", "value": "", "pct": "-12"}]', true, 'system', 'system', 'HISTORICAL_STYLE'),
 ('5e000000-0000-0000-0000-000000000103', 'Illustrative: franc de-peg day (2015-style)', 'Pairs quoted in CHF move 15% (illustrative)',
  '[{"match": "CURRENCY", "value": "CHF", "pct": "-15"}]', true, 'system', 'system', 'HISTORICAL_STYLE'),
 ('5e000000-0000-0000-0000-000000000104', 'Event: central-bank surprise', 'Pairs in the surprising currency −2.5%, metals +2% (illustrative)',
  '[{"match": "CURRENCY", "value": "USD", "pct": "-2.5"}, {"match": "ASSET_CLASS", "value": "METAL", "pct": "2"}]', true, 'system', 'system', 'EVENT'),
 ('5e000000-0000-0000-0000-000000000105', 'Volatility ×3: everything −3 sigma', 'Everything −7% (about three daily sigmas for a broad book; illustrative)',
  '[{"match": "ALL", "value": "", "pct": "-7"}]', true, 'system', 'system', 'VOLATILITY'),
 ('5e000000-0000-0000-0000-000000000106', 'India: budget-day gap', 'INR-quoted instruments −5% at the open (illustrative)',
  '[{"match": "CURRENCY", "value": "INR", "pct": "-5"}]', true, 'system', 'system', 'EVENT')
ON CONFLICT DO NOTHING;
