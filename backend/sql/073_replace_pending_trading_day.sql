-- 1.4.0 (DEC-148): the order lifecycle gains REPLACE_PENDING, and the daily loss follows a defined trading day.
--
-- REPLACE_PENDING (FIX OrdStatus E): an amendment of a real order is on record before the broker is asked. While it is
-- pending the order keeps its original terms (fills arrive on those terms); the requested terms wait in
-- pending_replace until the broker accepts (applied) or refuses (cleared). With no answer the order stays
-- REPLACE_PENDING and is looked up, never amended again blindly.
--
-- Trading day: the daily loss limit counts from the start of a trading day chosen by the owner (time zone and local
-- start time; default 00:00 UTC, which is the previous behaviour). Open positions count only their change since that
-- start, read from the minute equity record.
--
-- Four-eyes: loosening a LIVE risk limit becomes a change request (entity risk_limits).
DO $$
DECLARE c text;
BEGIN
    FOR c IN SELECT conname FROM pg_constraint WHERE conrelid = 'oms_orders'::regclass AND contype = 'c'
                                                  AND pg_get_constraintdef(oid) LIKE '%CANCEL_PENDING%' LOOP
        EXECUTE format('ALTER TABLE oms_orders DROP CONSTRAINT %I', c);
    END LOOP;
END $$;
ALTER TABLE oms_orders ADD CONSTRAINT oms_orders_state_check
    CHECK (state IN ('NEW', 'APPROVED', 'REJECTED', 'SUBMITTED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED', 'FILLED',
                     'CANCEL_PENDING', 'REPLACE_PENDING', 'CANCELLED', 'EXPIRED', 'UNKNOWN'));
ALTER TABLE oms_orders ADD COLUMN IF NOT EXISTS pending_replace JSONB;
ALTER TABLE oms_orders DROP CONSTRAINT IF EXISTS oms_orders_pending_replace_state;
ALTER TABLE oms_orders ADD CONSTRAINT oms_orders_pending_replace_state
    CHECK ((state = 'REPLACE_PENDING') = (pending_replace IS NOT NULL));

ALTER TABLE tr_settings ADD COLUMN IF NOT EXISTS trading_day_timezone TEXT NOT NULL DEFAULT 'UTC';
ALTER TABLE tr_settings ADD COLUMN IF NOT EXISTS trading_day_start TEXT NOT NULL DEFAULT '00:00'
    CHECK (trading_day_start ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$');

-- Loosening a risk limit that governs a LIVE account goes to a second Risk approver (four-eyes, R6).
ALTER TABLE cfg_change_requests DROP CONSTRAINT IF EXISTS cfg_change_requests_entity_check;
ALTER TABLE cfg_change_requests ADD CONSTRAINT cfg_change_requests_entity_check
    CHECK (entity IN ('connections', 'accounts', 'credential', 'md_plans', 'risk_limits'));
