-- 1.19.0 (DEC-166): one strategy on several timeframes for the same account and instrument (S-4.6, WS-10).
-- cfg_deployments.timeframe: NULL runs the strategy version's own timeframe; a value overrides it for this deployment
--   only (every other parameter stays the version's). Each timeframe is its own deployment: own signals, position,
--   pilot and drift. Account- and instrument-level risk limits are shared, as they already were across strategies.
-- The deployment key becomes (strategy, instrument, account, timeframe); the version's own timeframe is stored as NULL
--   by the API, so the same run cannot be deployed twice.
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS timeframe TEXT
    CHECK (timeframe IS NULL OR timeframe IN ('M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'));
ALTER TABLE cfg_deployments DROP CONSTRAINT IF EXISTS cfg_deployments_strategy_id_instrument_id_account_id_key;
CREATE UNIQUE INDEX IF NOT EXISTS cfg_deployments_key ON cfg_deployments (strategy_id, instrument_id, account_id, COALESCE(timeframe, ''));
