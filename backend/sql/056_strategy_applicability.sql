-- 056 · Strategy applicability (release 0.75.0). Additive.
-- The instruments a strategy may run on, as registered instrument symbols. NULL or empty = any instrument (the earlier
-- behaviour). Enforced, not a hint: scans mark other pairs NOT APPLICABLE, desks leave them out, and a deployment on
-- another instrument is held (STRATEGY_NOT_APPLICABLE).
ALTER TABLE cfg_strategies ADD COLUMN IF NOT EXISTS applies_to TEXT[];
