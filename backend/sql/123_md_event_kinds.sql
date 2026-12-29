-- 123 · Release 1.47.1 · The market-data event list accepts every kind the collector writes.
-- Why: 1.40.7 added the event CLOCK_UNSURE (a broker clock measured from old ticks is kept, and said so) without adding
-- it here. On 27 Dec 2026, at the first market opening after a long closure, the database refused that event; the
-- collector undid and rewrote its whole backlog once a second for 3.5 hours and the recovery archive filled the disk.
-- A fixture now compares this list with every kind in the code. Additive: no kind is removed, no row is changed.
ALTER TABLE md_events DROP CONSTRAINT IF EXISTS md_events_kind_check;
ALTER TABLE md_events ADD CONSTRAINT md_events_kind_check CHECK (kind IN ('CONNECTED', 'DISCONNECTED', 'GAP', 'STALE', 'FROZEN', 'SPIKE',
    'LATENCY', 'SPREAD', 'DEVIATION', 'FEED_SWITCH', 'FEED_RESTORED', 'BACKFILL', 'ARCHIVE', 'VERIFY', 'BACKUP', 'DISK', 'BACKLOG', 'ERROR',
    'CLOCK_MEASURED', 'CONFIG_CHANGED', 'CLOCK_SKEW', 'SYMBOL_INVALID', 'BACKFILL_HELD', 'FEED_FROZEN', 'FEED_DISPUTE', 'GAP_SCAN', 'LEASE',
    'CLOCK_UNSURE'));
