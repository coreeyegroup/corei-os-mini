-- 1.39.0 (DEC-191, MW-87): Signal Truth Engine, Combination Brain, Instrument cockpit and Command view.
--
-- Shared platform analytics (like intel_*): the research factory's cells are computed from shared market data and the
-- shared formula library, so every organisation reads the same evidence. Organisation-owned: settings overrides are
-- platform-wide (one research configuration), but watches, decisions, live predictions and saved views belong to one
-- organisation (tenant fill trigger + RLS, as every organisation-owned table since 105).

-- Research configuration (one row). Values are checked by the API (trading.truth.SettingsIn).
CREATE TABLE IF NOT EXISTS truth_settings (
    id          integer PRIMARY KEY CHECK (id = 1),
    value       jsonb NOT NULL DEFAULT '{}'::jsonb,
    version     integer NOT NULL DEFAULT 1,
    updated_by  text NOT NULL DEFAULT 'system',
    updated_at  timestamptz NOT NULL DEFAULT now()
);
INSERT INTO truth_settings(id) VALUES (1) ON CONFLICT DO NOTHING;

-- One factory run (nightly or on request).
CREATE TABLE IF NOT EXISTS truth_runs (
    id          uuid PRIMARY KEY,
    trigger     text NOT NULL CHECK (trigger IN ('NIGHTLY', 'MANUAL', 'TEST')),
    status      text NOT NULL CHECK (status IN ('RUNNING', 'DONE', 'FAILED')),
    scope       jsonb NOT NULL DEFAULT '{}'::jsonb,
    stats       jsonb NOT NULL DEFAULT '{}'::jsonb,
    error       text,
    started_by  text NOT NULL,
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS truth_runs_started ON truth_runs (started_at DESC);

-- One formula × instrument × timeframe: its measured truth and its status.
CREATE TABLE IF NOT EXISTS truth_cells (
    id            uuid PRIMARY KEY,
    kind          text NOT NULL,
    account_id    uuid NOT NULL,
    broker_symbol text NOT NULL,
    timeframe     text NOT NULL,
    params_hash   text NOT NULL DEFAULT 'default',
    status        text NOT NULL DEFAULT 'CANDIDATE'
                  CHECK (status IN ('NEEDS_DATA', 'CANDIDATE', 'VALIDATED', 'PRODUCTION', 'WATCH', 'RETIRED')),
    status_reason text NOT NULL DEFAULT '',
    fails         integer NOT NULL DEFAULT 0,
    n_events      integer NOT NULL DEFAULT 0,
    n_eff         numeric(14, 4) NOT NULL DEFAULT 0,
    p_tp1         numeric(8, 6),
    p_tp2         numeric(8, 6),
    p_sl          numeric(8, 6),
    p_timeout     numeric(8, 6),
    baseline_p    numeric(8, 6),
    edge_p        numeric(9, 6),
    exp_r         numeric(12, 6),
    edge_r        numeric(12, 6),
    t_stat        numeric(12, 4),
    q_value       numeric(10, 6),
    ece           numeric(8, 6),
    brier         numeric(8, 6),
    stability     numeric(8, 6),
    stats         jsonb NOT NULL DEFAULT '{}'::jsonb,
    events        jsonb NOT NULL DEFAULT '[]'::jsonb,
    last_bar      timestamptz,
    run_id        uuid REFERENCES truth_runs(id) ON DELETE SET NULL,
    updated_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (kind, account_id, broker_symbol, timeframe, params_hash)
);
CREATE INDEX IF NOT EXISTS truth_cells_instrument ON truth_cells (account_id, broker_symbol, timeframe);
CREATE INDEX IF NOT EXISTS truth_cells_status ON truth_cells (status);

-- Every status change, insert-only: who or what moved a cell, from what to what, and why.
CREATE TABLE IF NOT EXISTS truth_status_log (
    id         bigserial PRIMARY KEY,
    cell_id    uuid NOT NULL REFERENCES truth_cells(id) ON DELETE CASCADE,
    status_from text,
    status_to  text NOT NULL,
    reason     text NOT NULL,
    actor      text NOT NULL,
    at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS truth_status_log_cell ON truth_status_log (cell_id, at DESC);
CREATE OR REPLACE FUNCTION truth_status_log_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM truth_cells WHERE id = OLD.cell_id) THEN RETURN OLD; END IF;  -- cascade only
  RAISE EXCEPTION 'truth_status_log is insert-only';
END $$;
DROP TRIGGER IF EXISTS truth_status_log_immutable ON truth_status_log;
CREATE TRIGGER truth_status_log_immutable BEFORE UPDATE ON truth_status_log
    FOR EACH ROW EXECUTE FUNCTION truth_status_log_immutable();

-- Cockpit watches: an instrument the organisation follows, and what happens on each new closed bar.
CREATE TABLE IF NOT EXISTS cockpit_watches (
    id               uuid PRIMARY KEY,
    account_id       uuid NOT NULL REFERENCES cfg_accounts(id) ON DELETE CASCADE,   -- data source
    broker_symbol    text NOT NULL,
    timeframe        text NOT NULL,
    trade_account_id uuid REFERENCES cfg_accounts(id) ON DELETE SET NULL,           -- where approved orders go
    mode             text NOT NULL DEFAULT 'SHOW' CHECK (mode IN ('SHOW', 'ASK', 'AUTO')),
    pick             text NOT NULL DEFAULT 'AUTO' CHECK (pick IN ('AUTO', 'MANUAL')),
    kinds            text[] NOT NULL DEFAULT '{}',
    include_candidates boolean NOT NULL DEFAULT false,
    risk_pct         numeric(8, 4) NOT NULL DEFAULT 0.5 CHECK (risk_pct > 0 AND risk_pct <= 5),
    order_mode       text NOT NULL DEFAULT 'PAPER' CHECK (order_mode IN ('PAPER', 'BROKER')),
    status           text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'PAUSED')),
    mode_reason      text NOT NULL DEFAULT '',
    last_bar         timestamptz,
    version          integer NOT NULL DEFAULT 1,
    created_by       text NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_by       text NOT NULL,
    updated_at       timestamptz NOT NULL DEFAULT now(),
    tenant_id        uuid NOT NULL REFERENCES org_tenants(id),
    UNIQUE (tenant_id, account_id, broker_symbol, timeframe)
);

-- One decision of the brain on one closed bar of a watch.
CREATE TABLE IF NOT EXISTS cockpit_decisions (
    id           uuid PRIMARY KEY,
    watch_id     uuid NOT NULL REFERENCES cockpit_watches(id) ON DELETE CASCADE,
    bar_time     timestamptz NOT NULL,
    decision     text NOT NULL CHECK (decision IN ('TAKE', 'SKIP', 'ABSTAIN')),
    side         text CHECK (side IN ('BUY', 'SELL')),
    p_final      numeric(8, 6),
    edge_r       numeric(12, 6),
    plan         jsonb NOT NULL DEFAULT '{}'::jsonb,
    why          jsonb NOT NULL DEFAULT '{}'::jsonb,
    state        text NOT NULL CHECK (state IN ('SHOWN', 'PENDING', 'PLACED', 'REJECTED', 'EXPIRED', 'FAILED', 'SKIPPED')),
    state_reason text NOT NULL DEFAULT '',
    orders       uuid[] NOT NULL DEFAULT '{}',
    decided_by   text,
    decided_at   timestamptz,
    expires_at   timestamptz,
    outcome      jsonb,
    created_at   timestamptz NOT NULL DEFAULT now(),
    tenant_id    uuid NOT NULL REFERENCES org_tenants(id),
    UNIQUE (watch_id, bar_time)
);
CREATE INDEX IF NOT EXISTS cockpit_decisions_state ON cockpit_decisions (state, created_at DESC);

-- Live truth: every prediction made on a live bar, matched with what happened (L7).
CREATE TABLE IF NOT EXISTS truth_live (
    id           uuid PRIMARY KEY,
    cell_id      uuid REFERENCES truth_cells(id) ON DELETE CASCADE,
    watch_id     uuid REFERENCES cockpit_watches(id) ON DELETE CASCADE,
    account_id   uuid NOT NULL,
    broker_symbol text NOT NULL,
    timeframe    text NOT NULL,
    bar_time     timestamptz NOT NULL,
    side         text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    p_pred       numeric(8, 6) NOT NULL,
    sl_atr       numeric(10, 4) NOT NULL,
    tp1_atr      numeric(10, 4) NOT NULL,
    tp2_atr      numeric(10, 4) NOT NULL,
    horizon      integer NOT NULL,
    outcome      text CHECK (outcome IN ('TP1', 'TP2', 'SL', 'TIMEOUT')),
    hit          boolean,
    r            numeric(12, 6),
    resolved_at  timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now(),
    tenant_id    uuid NOT NULL REFERENCES org_tenants(id),
    CHECK ((cell_id IS NULL) <> (watch_id IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS truth_live_once ON truth_live (tenant_id, COALESCE(cell_id, watch_id), bar_time);
CREATE INDEX IF NOT EXISTS truth_live_open ON truth_live (resolved_at) WHERE resolved_at IS NULL;

-- Command view: saved views (columns, filters, grouping) per person, optionally shared with the organisation.
CREATE TABLE IF NOT EXISTS ops_saved_views (
    id         uuid PRIMARY KEY,
    owner      text NOT NULL,
    name       text NOT NULL CHECK (length(btrim(name)) BETWEEN 2 AND 80),
    lens       text NOT NULL CHECK (lens IN ('PERSON', 'BROKER', 'STRATEGY', 'RISK', 'EXECUTION')),
    config     jsonb NOT NULL DEFAULT '{}'::jsonb,
    shared     boolean NOT NULL DEFAULT false,
    pinned     boolean NOT NULL DEFAULT false,
    version    integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    tenant_id  uuid NOT NULL REFERENCES org_tenants(id),
    UNIQUE (tenant_id, owner, name)
);

-- Organisation-owned tables: tenant fill + row-level security.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['cockpit_watches', 'cockpit_decisions', 'truth_live', 'ops_saved_views'] LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS corei_tenant_fill ON %I', t);
    EXECUTE format('CREATE TRIGGER corei_tenant_fill BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION corei_tenant_fill()', t);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS corei_tenant ON %I', t);
    EXECUTE format('CREATE POLICY corei_tenant ON %I USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id))', t);
  END LOOP;
END $$;

-- Orders the cockpit places carry their own source.
ALTER TABLE oms_orders DROP CONSTRAINT IF EXISTS oms_orders_source_check;
ALTER TABLE oms_orders ADD CONSTRAINT oms_orders_source_check CHECK (source IN ('RUNTIME', 'MANUAL', 'FLATTEN', 'COPY', 'RECONCILE', 'PROTECT', 'REALIGN', 'COCKPIT'));
