-- 1.26.0 (DEC-175, CR-15): whether a deployment's size was chosen by a person or left at the default.
-- The default (FIXED_QTY 1) stays available; COREI now records that it was a default, shows the money at risk, and
-- an evidence profile can require an explicit size before activation (require_explicit_size; INSTITUTIONAL on).
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS sizing_source TEXT
    CHECK (sizing_source IS NULL OR sizing_source IN ('DEFAULT', 'EXPLICIT'));
