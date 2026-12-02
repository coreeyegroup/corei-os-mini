-- 0.88.0: Indian F&O foundation and option chain intelligence.
--
-- fno_rules: exchange rules as DATED data (lot size, freeze quantity, weekly / monthly expiry weekday, strike step). The
-- rule in force on a date is the row with the latest effective_from on or before it. Rules change by circular several times
-- a year; storing them by date keeps live checks current and lets every past calculation use the rule of its own date.
-- A wrong row is never edited: a correcting row with its own source is added (audited in cfg_audit_log).
CREATE TABLE IF NOT EXISTS fno_rules (
    id UUID PRIMARY KEY,
    exchange TEXT NOT NULL CHECK (exchange IN ('NSE', 'BSE', 'MCX')),
    underlying TEXT NOT NULL,                     -- NIFTY, BANKNIFTY, SENSEX … or * for every underlying of the exchange
    field TEXT NOT NULL CHECK (field IN ('LOT_SIZE', 'FREEZE_QTY', 'WEEKLY_EXPIRY_DOW', 'MONTHLY_EXPIRY_DOW', 'STRIKE_STEP', 'TICK_SIZE')),
    value TEXT NOT NULL,                          -- an exact decimal, or the ISO weekday 1 (Mon) … 7 (Sun)
    effective_from DATE NOT NULL,                 -- for lot sizes: the first expiry the value applies to
    source TEXT NOT NULL,                         -- the circular or document
    note TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (exchange, underlying, field, effective_from)
);

-- Facts verified 2 Dec 2026 (sources in docs/plans/fno-option-chain-intelligence-plan-2026-12-02.md). Freeze limits are not
-- seeded: NSE revised them five times in 2026; they come from the broker's contract master each day (fno_contracts).
INSERT INTO fno_rules (id, exchange, underlying, field, value, effective_from, source, note, created_by) VALUES
 ('6e0f0000-0000-4000-8000-000000000001', 'NSE', 'NIFTY', 'LOT_SIZE', '75', '2024-11-20', 'SEBI Oct 2024 framework (contract size from 20 Nov 2024)', 'the lot replaced on 31 Dec 2025 (NSE circular 3 Oct 2025: present lot 75)', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000002', 'NSE', 'NIFTY', 'LOT_SIZE', '65', '2025-12-31', 'NSE circular 3 Oct 2025', 'first weekly expiry 06-Jan-2026; existing quarterlies revised EOD 30-Dec-2025', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000003', 'NSE', 'BANKNIFTY', 'LOT_SIZE', '35', '2025-04-25', 'NSE circular 31 Mar 2025', 'new contracts from 25 Apr 2025; until the 2025-12-30 expiry', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000004', 'NSE', 'BANKNIFTY', 'LOT_SIZE', '30', '2025-12-31', 'NSE circular 3 Oct 2025', 'first monthly 27-Jan-2026', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000006', 'NSE', 'FINNIFTY', 'LOT_SIZE', '60', '2025-12-31', 'NSE circular 3 Oct 2025', '', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000007', 'NSE', 'MIDCPNIFTY', 'LOT_SIZE', '140', '2025-04-25', 'NSE circular 31 Mar 2025', 'new contracts from 25 Apr 2025; until the 2025-12-30 expiry', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000008', 'NSE', 'MIDCPNIFTY', 'LOT_SIZE', '120', '2025-12-31', 'NSE circular 3 Oct 2025', '', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000009', 'NSE', 'NIFTYNXT50', 'LOT_SIZE', '25', '2025-12-31', 'NSE circular 3 Oct 2025', 'unchanged at 25', 'migration'),
 ('6e0f0000-0000-4000-8000-00000000000a', 'NSE', '*', 'WEEKLY_EXPIRY_DOW', '4', '2000-01-01', 'NSE practice before SEBI circular 26 May 2025', 'Thursday', 'migration'),
 ('6e0f0000-0000-4000-8000-00000000000b', 'NSE', '*', 'WEEKLY_EXPIRY_DOW', '2', '2025-09-01', 'SEBI circular 26 May 2025; NSE approval 17 Jun 2025', 'Tuesday, contracts expiring on or after 1 Sep 2025', 'migration'),
 ('6e0f0000-0000-4000-8000-00000000000c', 'NSE', '*', 'MONTHLY_EXPIRY_DOW', '4', '2000-01-01', 'NSE practice before SEBI circular 26 May 2025', 'last Thursday', 'migration'),
 ('6e0f0000-0000-4000-8000-00000000000d', 'NSE', '*', 'MONTHLY_EXPIRY_DOW', '2', '2025-09-01', 'SEBI circular 26 May 2025', 'last Tuesday', 'migration'),
 ('6e0f0000-0000-4000-8000-00000000000e', 'BSE', '*', 'WEEKLY_EXPIRY_DOW', '2', '2000-01-01', 'BSE practice before 1 Sep 2025', 'Tuesday', 'migration'),
 ('6e0f0000-0000-4000-8000-00000000000f', 'BSE', '*', 'WEEKLY_EXPIRY_DOW', '4', '2025-09-01', 'SEBI approval 17 Jun 2025', 'Thursday', 'migration'),
 ('6e0f0000-0000-4000-8000-000000000010', 'BSE', '*', 'MONTHLY_EXPIRY_DOW', '4', '2025-09-01', 'SEBI circular 26 May 2025', 'last Thursday', 'migration')
ON CONFLICT DO NOTHING;

-- fno_contracts: the broker's contract master (futures and options), refreshed daily; the source of today's lot size,
-- freeze quantity and tick for each contract, and of the expiry list.
CREATE TABLE IF NOT EXISTS fno_contracts (
    instrument_key TEXT PRIMARY KEY,              -- the broker's key, e.g. NSE_FO|37668
    source TEXT NOT NULL,                         -- UPSTOX …
    exchange TEXT NOT NULL,
    segment TEXT NOT NULL,
    underlying TEXT NOT NULL,                     -- NIFTY, BANKNIFTY, RELIANCE …
    underlying_key TEXT NOT NULL,                 -- NSE_INDEX|Nifty 50 …
    underlying_type TEXT NOT NULL DEFAULT '',
    instrument_type TEXT NOT NULL CHECK (instrument_type IN ('CE', 'PE', 'FUT')),
    expiry DATE NOT NULL,
    strike NUMERIC(20, 4),
    lot_size NUMERIC(20, 4) NOT NULL,
    freeze_qty NUMERIC(20, 4),
    tick_size NUMERIC(20, 6),
    trading_symbol TEXT NOT NULL DEFAULT '',
    weekly BOOLEAN NOT NULL DEFAULT false,
    seen_on DATE NOT NULL,                        -- the trading day the master listed it
    synced_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS fno_contracts_chain ON fno_contracts (underlying, expiry, instrument_type, strike);

-- oc_snapshots: one option chain as read (with COREI's own IV and greeks next to the broker's) and its intelligence.
-- Insert-only evidence: report cards and history are computed from these rows.
CREATE TABLE IF NOT EXISTS oc_snapshots (
    id UUID PRIMARY KEY,
    underlying TEXT NOT NULL,
    expiry DATE NOT NULL,
    taken_at TIMESTAMPTZ NOT NULL,                -- when the chain was read (the broker gives no per-strike time)
    source TEXT NOT NULL,
    account_id UUID,
    spot NUMERIC(20, 6),
    forward NUMERIC(20, 6),
    rows JSONB NOT NULL,
    metrics JSONB NOT NULL,
    intel JSONB NOT NULL,
    actor TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS oc_snapshots_chain ON oc_snapshots (underlying, expiry, taken_at DESC);
CREATE INDEX IF NOT EXISTS oc_snapshots_underlying ON oc_snapshots (underlying, taken_at DESC);

CREATE OR REPLACE FUNCTION oc_snapshots_append_only() RETURNS trigger AS $oc$
BEGIN
    RAISE EXCEPTION 'oc_snapshots is append-only';
END;
$oc$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS oc_snapshots_no_update ON oc_snapshots;
CREATE TRIGGER oc_snapshots_no_update BEFORE UPDATE ON oc_snapshots FOR EACH ROW EXECUTE FUNCTION oc_snapshots_append_only();

-- oc_participant_oi: NSE's end-of-day participant-wise open interest (Client, DII, FII, Pro), contracts.
CREATE TABLE IF NOT EXISTS oc_participant_oi (
    trade_date DATE NOT NULL,
    participant TEXT NOT NULL CHECK (participant IN ('CLIENT', 'DII', 'FII', 'PRO')),
    fut_index_long BIGINT NOT NULL, fut_index_short BIGINT NOT NULL,
    fut_stock_long BIGINT NOT NULL, fut_stock_short BIGINT NOT NULL,
    opt_index_call_long BIGINT NOT NULL, opt_index_put_long BIGINT NOT NULL,
    opt_index_call_short BIGINT NOT NULL, opt_index_put_short BIGINT NOT NULL,
    opt_stock_call_long BIGINT NOT NULL, opt_stock_put_long BIGINT NOT NULL,
    opt_stock_call_short BIGINT NOT NULL, opt_stock_put_short BIGINT NOT NULL,
    source TEXT NOT NULL,
    imported_by TEXT NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (trade_date, participant)
);
