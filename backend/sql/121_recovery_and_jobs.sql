-- 1.46.0 (DEC-210): Part 1 · Recovery and disk — durable results for nightly steps and for open operating problems.
-- Why: a nightly step that failed was only written to the log and the run still ended as success (OPS-03); a problem
-- that lasts (a full disk, a late backup, a failed step) must reach a person once, not every cycle and not never.
-- What:
--   ops_job_runs    one row per step of every scheduled run: when, how it ended (OK, FAILED, NOT_SET_UP, SKIPPED) and why.
--                   Health shows the last run step by step; the run exits non-zero when any step FAILED.
--   ops_conditions  one row per open problem, by a stable key: when it started, when a person was last told, when it
--                   ended. The alert loop tells once at the start, again after ops_alert_repeat_hours, once at the end.
--   Policies        md_backup_late_hours (26): a good database backup older than this is late and a catch-up backup is due.
--                   md_backup_min_free_gb (5): room that must stay free after a dump; below it the backup is deferred.
--                   ops_alert_repeat_hours (24): how often an open problem is repeated.
-- Must never: hold secrets; be used to decide trading. Additive only: no existing table or row is changed.

CREATE TABLE IF NOT EXISTS ops_job_runs (
    id          BIGSERIAL PRIMARY KEY,
    run_id      UUID NOT NULL,
    job         TEXT NOT NULL,
    step        TEXT NOT NULL,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    status      TEXT NOT NULL DEFAULT 'RUNNING' CHECK (status IN ('RUNNING', 'OK', 'FAILED', 'NOT_SET_UP', 'SKIPPED')),
    error       TEXT,
    detail      JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS ops_job_runs_recent ON ops_job_runs (job, started_at DESC);

CREATE TABLE IF NOT EXISTS ops_conditions (
    key        TEXT PRIMARY KEY,
    severity   TEXT NOT NULL CHECK (severity IN ('WARNING', 'CRITICAL')),
    title      TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '',
    first_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    alerted_at TIMESTAMPTZ,
    cleared_at TIMESTAMPTZ
);

INSERT INTO cfg_policies (key, value, updated_by) VALUES
    ('md_backup_late_hours', '26'::jsonb, 'system'),
    ('md_backup_min_free_gb', '5'::jsonb, 'system'),
    ('ops_alert_repeat_hours', '24'::jsonb, 'system')
ON CONFLICT (key) DO NOTHING;
