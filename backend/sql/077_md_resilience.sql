-- 1.11.0 (DEC-155): market-data resilience (Phase 2c of the solution blueprint).
--
-- md_collection_plans.feed_rank: the order of an instrument's trading feeds for failover (1 = first choice; NULL =
--   PRIMARY first, then BACKUP). md_feed_state.frozen: no source had a healthy price, so new risk on the instrument
--   is refused until one recovers.
-- md_leases: one collector holds the lease and collects; a second collector on another host waits on standby and
--   takes over when the lease expires (PostgreSQL row, no Redis).
-- md_gaps: the nightly gap scan's findings per plan and day — minutes the market was open with no stored bar — and
--   whether a backfill was queued.
ALTER TABLE md_collection_plans ADD COLUMN IF NOT EXISTS feed_rank SMALLINT CHECK (feed_rank IS NULL OR feed_rank BETWEEN 1 AND 99);
ALTER TABLE md_feed_state ADD COLUMN IF NOT EXISTS frozen BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE md_feed_state ADD COLUMN IF NOT EXISTS frozen_since TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS md_leases (
    name        TEXT PRIMARY KEY CHECK (length(name) BETWEEN 1 AND 80),
    holder      TEXT NOT NULL CHECK (length(holder) BETWEEN 1 AND 120),
    acquired_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    renewed_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS md_gaps (
    plan_id          UUID NOT NULL REFERENCES md_collection_plans(id) ON DELETE CASCADE,
    day              DATE NOT NULL,
    expected_minutes INTEGER NOT NULL,
    stored_minutes   INTEGER NOT NULL,
    missing          JSONB NOT NULL DEFAULT '[]'::jsonb,
    backfill_queued  BOOLEAN NOT NULL DEFAULT false,
    checked_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (plan_id, day)
);

ALTER TABLE md_events DROP CONSTRAINT IF EXISTS md_events_kind_check;
ALTER TABLE md_events ADD CONSTRAINT md_events_kind_check CHECK (kind IN ('CONNECTED', 'DISCONNECTED', 'GAP', 'STALE', 'FROZEN', 'SPIKE',
    'LATENCY', 'SPREAD', 'DEVIATION', 'FEED_SWITCH', 'FEED_RESTORED', 'BACKFILL', 'ARCHIVE', 'VERIFY', 'BACKUP', 'DISK', 'BACKLOG', 'ERROR',
    'CLOCK_MEASURED', 'CONFIG_CHANGED', 'CLOCK_SKEW', 'SYMBOL_INVALID', 'BACKFILL_HELD', 'FEED_FROZEN', 'FEED_DISPUTE', 'GAP_SCAN', 'LEASE'));
