-- 0.94.0: the F&O daily preparation per broker account — today's contract master (lot size, freeze quantity, expiries)
-- and the year's exchange holidays — run by the option-chain reader once the day's broker login is valid, after 08:45 IST.
-- One row per (trading day, account, step): the newest attempt's outcome. Every sync and import is also audited by the
-- functions that do it (FNO_CONTRACTS_SYNCED, INTEL_EVENTS); this table is the job's state, not the audit record.
CREATE TABLE IF NOT EXISTS fno_prep_runs (
    day DATE NOT NULL,                                  -- the IST trading day
    account_id UUID NOT NULL REFERENCES cfg_accounts(id) ON DELETE CASCADE,
    step TEXT NOT NULL CHECK (step IN ('CONTRACTS', 'HOLIDAYS')),
    ok BOOLEAN NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,           -- per underlying counts, or the error text
    attempts INTEGER NOT NULL DEFAULT 1 CHECK (attempts >= 1),
    at TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor TEXT NOT NULL,                                -- 'scheduler' or the operator who pressed Run now
    PRIMARY KEY (day, account_id, step)
);
