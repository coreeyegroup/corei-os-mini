-- 0.76.0: an alert names what it is about (order, deployment, scan run, plan, account, instrument), so the alert history
-- and webhooks lead to the exact record. Additive; NULL on older rows.
ALTER TABLE cfg_alert_outbox ADD COLUMN IF NOT EXISTS refs JSONB;
