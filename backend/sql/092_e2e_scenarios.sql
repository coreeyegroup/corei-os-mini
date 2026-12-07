-- 1.26.0 (DEC-175, CR-19): an end-to-end check names its scenario. FLOW (as before: open, fill, close, flat, lineage,
-- reconciled) and RISK_REFUSAL (a deliberate, audited kill switch on the deployment: the strategy's signal must be
-- refused with a reason and no order may be sent; the switch is released again when the check engaged it).
ALTER TABLE tr_e2e_runs ADD COLUMN IF NOT EXISTS scenario TEXT NOT NULL DEFAULT 'FLOW'
    CHECK (scenario IN ('FLOW', 'RISK_REFUSAL'));
