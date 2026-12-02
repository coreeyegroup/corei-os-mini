ALTER TABLE ws_runs
    ADD COLUMN IF NOT EXISTS run_environment TEXT CHECK (run_environment IN ('OBSERVE', 'PAPER', 'DEMO', 'LIVE')),
    ADD COLUMN IF NOT EXISTS activation_hold JSONB;
