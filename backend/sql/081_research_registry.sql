-- 1.15.0 (DEC-162): experiment registry and overfitting control (S-4.2).
-- tr_backtests.data_hash: SHA-256 of the exact bars a run used (same data → same fingerprint); release: the COREI release
--   that produced it. tr_optimisations.data_hash, overfit: the probability of backtest overfitting of the grid.
-- Trials (how many tries preceded a run) are counted from these tables, per account, symbol, timeframe and algorithm.
ALTER TABLE tr_backtests ADD COLUMN IF NOT EXISTS data_hash TEXT;
ALTER TABLE tr_backtests ADD COLUMN IF NOT EXISTS release TEXT;
ALTER TABLE tr_optimisations ADD COLUMN IF NOT EXISTS data_hash TEXT;
ALTER TABLE tr_optimisations ADD COLUMN IF NOT EXISTS overfit JSONB;
CREATE INDEX IF NOT EXISTS tr_backtests_group ON tr_backtests (account_id, broker_symbol, timeframe, algorithm);
