-- 055 · Trade ideas and selection (release 0.73.0). Additive.
-- 1. A deployment's selection policy (what to pass, which one, when, how much; set by its workspace desk). '{}' = off:
--    decisions pass exactly as before.
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS selection JSONB NOT NULL DEFAULT '{}';
-- 2. The trade idea a runtime signal carried: trend strength per timeframe, the multi-timeframe probability, entry,
--    stop, target, reward-to-risk, the strategy's measured hit rate and expected R, and the selection verdict.
ALTER TABLE tr_signals ADD COLUMN IF NOT EXISTS idea JSONB;
