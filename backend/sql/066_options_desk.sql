-- 0.91.0: Options desk (India) — weekly series by date, scheduled chain reads, the options plan log, and pruning of old
-- per-strike rows (metrics and intelligence are kept for ever).

-- WEEKLY_SERIES: does this underlying list weekly contracts (1) or monthly only (0), as of a date. Since the SEBI framework
-- of 20 Nov 2024 one benchmark per exchange keeps weeklies: NIFTY (NSE) and SENSEX (BSE).
ALTER TABLE fno_rules DROP CONSTRAINT IF EXISTS fno_rules_field_check;
ALTER TABLE fno_rules ADD CONSTRAINT fno_rules_field_check
    CHECK (field IN ('LOT_SIZE', 'FREEZE_QTY', 'WEEKLY_EXPIRY_DOW', 'MONTHLY_EXPIRY_DOW', 'STRIKE_STEP', 'TICK_SIZE', 'WEEKLY_SERIES'));
INSERT INTO fno_rules (id, exchange, underlying, field, value, effective_from, source, note, created_by) VALUES
 ('6e0f0000-0000-4000-8000-000000000011', 'NSE', '*', 'WEEKLY_SERIES', '0', '2024-11-20', 'SEBI circular 1 Oct 2024 (one weekly benchmark per exchange)', 'monthly only', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000012', 'NSE', 'NIFTY', 'WEEKLY_SERIES', '1', '2000-01-01', 'SEBI circular 1 Oct 2024', 'NSE weekly benchmark', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000013', 'BSE', '*', 'WEEKLY_SERIES', '0', '2024-11-20', 'SEBI circular 1 Oct 2024 (one weekly benchmark per exchange)', 'monthly only', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000014', 'BSE', 'SENSEX', 'WEEKLY_SERIES', '1', '2000-01-01', 'SEBI circular 1 Oct 2024', 'BSE weekly benchmark', 'migration')
ON CONFLICT DO NOTHING;

-- oc_watch: a chain the server reads on a schedule during market hours (the collector's option-chain reader), so history,
-- report cards and desks do not depend on an open screen.
CREATE TABLE IF NOT EXISTS oc_watch (
    id UUID PRIMARY KEY,
    underlying TEXT NOT NULL,
    expiry_rule TEXT NOT NULL DEFAULT 'NEAREST' CHECK (expiry_rule ~ '^(NEAREST|CURRENT_WEEK|NEXT_WEEK|CURRENT_MONTH|NEXT_MONTH|MIN_DAYS:[0-9]{1,3})$'),
    account_id UUID NOT NULL REFERENCES cfg_accounts(id),
    every_s INTEGER NOT NULL DEFAULT 60 CHECK (every_s BETWEEN 15 AND 3600),
    enabled BOOLEAN NOT NULL DEFAULT true,
    desk_id UUID,                                 -- the options desk that asked for it, if any
    last_run_at TIMESTAMPTZ,
    last_ok_at TIMESTAMPTZ,
    last_expiry DATE,
    last_error TEXT,
    runs INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE (underlying, expiry_rule, account_id)
);

-- oc_plans: every options plan the desk computed (append-only): the chain read it used, the settings, the decision with its
-- reasons, the legs and the exact payoff. A plan is evidence, not an order.
CREATE TABLE IF NOT EXISTS oc_plans (
    id UUID PRIMARY KEY,
    desk_id UUID,
    underlying TEXT NOT NULL,
    expiry DATE NOT NULL,
    snapshot_id UUID NOT NULL REFERENCES oc_snapshots(id),
    taken_at TIMESTAMPTZ NOT NULL,                -- the chain read's time (event time), not the machine clock
    decision TEXT NOT NULL,
    structure TEXT,
    plan JSONB NOT NULL,
    settings JSONB NOT NULL,
    actor TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS oc_plans_desk ON oc_plans (desk_id, created_at DESC);
CREATE OR REPLACE FUNCTION oc_plans_append_only() RETURNS trigger AS $p$
BEGIN
    RAISE EXCEPTION 'oc_plans is append-only';
END;
$p$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS oc_plans_no_change ON oc_plans;
CREATE TRIGGER oc_plans_no_change BEFORE UPDATE OR DELETE ON oc_plans FOR EACH ROW EXECUTE FUNCTION oc_plans_append_only();

-- Pruning: per-strike rows of old reads may be emptied (once, by the nightly job); nothing else of a read can change.
ALTER TABLE oc_snapshots ADD COLUMN IF NOT EXISTS rows_pruned BOOLEAN NOT NULL DEFAULT false;
CREATE OR REPLACE FUNCTION oc_snapshots_append_only() RETURNS trigger AS $oc$
BEGIN
    IF NEW.rows_pruned AND NOT OLD.rows_pruned AND NEW.rows = '[]'::jsonb
       AND (NEW.id, NEW.underlying, NEW.expiry, NEW.taken_at, NEW.source, NEW.account_id, NEW.spot, NEW.forward, NEW.metrics, NEW.intel, NEW.actor)
           IS NOT DISTINCT FROM (OLD.id, OLD.underlying, OLD.expiry, OLD.taken_at, OLD.source, OLD.account_id, OLD.spot, OLD.forward, OLD.metrics, OLD.intel, OLD.actor) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'oc_snapshots is append-only';
END;
$oc$ LANGUAGE plpgsql;
