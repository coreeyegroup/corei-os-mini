-- 1.25.0 (DEC-174, G-06): the backtest that justified a deployment, stored on the deployment.
-- Before 1.25.0 nothing linked a running deployment to the research it came from: approval chose the newest backtest
-- of the version on any instrument, and the paper proposal carried no run. Now the proposal names its evidence run (or
-- COREI picks the best match for this version, instrument and timeframe), the deployment shows how the run differs
-- from what it trades, and drift compares against it.
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS evidence_backtest_id UUID REFERENCES tr_backtests(id) ON DELETE SET NULL;
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS evidence_source TEXT
    CHECK (evidence_source IS NULL OR evidence_source IN ('CHOSEN', 'MATCHED', 'BACKFILLED'));

-- Existing deployments: the newest backtest of the same version on the same instrument and effective timeframe.
UPDATE cfg_deployments d SET evidence_backtest_id = m.id, evidence_source = 'BACKFILLED'
  FROM (SELECT DISTINCT ON (d2.id) d2.id AS deployment_id, b.id
          FROM cfg_deployments d2
          JOIN cfg_strategy_versions v ON v.id = d2.strategy_version_id
          JOIN tr_backtests b ON b.strategy_version_id = d2.strategy_version_id
                             AND b.instrument_id = d2.instrument_id
                             AND b.timeframe = COALESCE(d2.timeframe, v.parameters->>'timeframe', 'H1')
         WHERE d2.evidence_backtest_id IS NULL
         ORDER BY d2.id, b.created_at DESC) m
 WHERE d.id = m.deployment_id AND d.evidence_backtest_id IS NULL;
