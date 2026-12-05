-- 1.14.0 (DEC-159): operations — encrypted off-site backup copies, recorded restore drills, alert escalation, retention.
--
-- md_backups.kind OFFSITE: the nightly encrypted copy of the newest database dump sent by COREI_OFFSITE_COMMAND.
-- ops_restore_drills: every restore rehearsal (scripts/restore-rehearsal.sh) — backup age (RPO), restore time (RTO),
--   row-count comparison; Health warns when the last good drill is older than 35 days.
-- cfg_alert_outbox.escalated_at: a CRITICAL alert that could not be delivered is escalated once to every active channel.
-- Policy ops_retention_days (default 180, at least 30): how long operational noise is kept (market-data events,
--   delivered alerts, API usage, webhook deliveries, latency checks, data-quality minutes). Orders, fills, positions,
--   risk decisions, reconciliation evidence and the audit log are never purged.
ALTER TABLE md_backups DROP CONSTRAINT IF EXISTS md_backups_kind_check;
ALTER TABLE md_backups ADD CONSTRAINT md_backups_kind_check CHECK (kind IN ('DATABASE', 'FILES', 'OFFSITE'));

CREATE TABLE IF NOT EXISTS ops_restore_drills (
    id                 BIGSERIAL PRIMARY KEY,
    at                 TIMESTAMPTZ NOT NULL DEFAULT now(),
    ok                 BOOLEAN NOT NULL,
    dump               TEXT,
    backup_age_minutes NUMERIC(12, 2),
    restore_seconds    NUMERIC(12, 2),
    tables             JSONB NOT NULL DEFAULT '{}'::jsonb,
    actor              TEXT NOT NULL,
    error              TEXT
);

ALTER TABLE cfg_alert_outbox ADD COLUMN IF NOT EXISTS escalated_at TIMESTAMPTZ;

INSERT INTO cfg_policies (key, value, updated_by) VALUES ('ops_retention_days', '180'::jsonb, 'system') ON CONFLICT (key) DO NOTHING;
