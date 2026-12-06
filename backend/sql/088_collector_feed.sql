-- 1.24.1 (DEC-173): how a source delivers (for example UPSTOX_V3_STREAM or UPSTOX_REST_POLL), saved with the
-- collector status so Market data › source › Details can show it (the collector knew it; the row had no column).
ALTER TABLE md_collector_status ADD COLUMN IF NOT EXISTS feed TEXT;
