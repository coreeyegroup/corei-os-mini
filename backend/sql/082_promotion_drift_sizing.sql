-- 1.16.0 (DEC-163): Phase 4b — LIVE pilot caps, drift sequential test and action, sizing graphs executed.
-- cfg_deployments.pilot: {"max_quantity": "0.02", "max_loss": "50", "started_at", "set_by", "baseline_realised"} — each order
--   of the deployment is capped at max_quantity; a realised loss above max_loss (quote currency) measured from
--   baseline_realised (the result when the pilot was set) pauses it.
-- tr_settings.drift_action: ALERT (a person decides; the default) or PAUSE (the risk engine pauses a drifting deployment).
-- tr_settings.drift_cusum_k / drift_cusum_h: the CUSUM's allowance and alarm level, in standard deviations of the
--   backtest's per-lot trade results.
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS pilot JSONB;
ALTER TABLE tr_settings ADD COLUMN IF NOT EXISTS drift_action TEXT NOT NULL DEFAULT 'ALERT' CHECK (drift_action IN ('ALERT', 'PAUSE'));
ALTER TABLE tr_settings ADD COLUMN IF NOT EXISTS drift_cusum_k NUMERIC(10, 4) NOT NULL DEFAULT 0.5 CHECK (drift_cusum_k >= 0);
ALTER TABLE tr_settings ADD COLUMN IF NOT EXISTS drift_cusum_h NUMERIC(10, 4) NOT NULL DEFAULT 4 CHECK (drift_cusum_h > 0);
