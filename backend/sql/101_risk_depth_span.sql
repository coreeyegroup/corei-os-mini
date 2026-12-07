-- 1.29.0 risk intelligence, part 2: order-book depth, India SPAN-style margin, enforced custom risk graphs, two new
-- limit kinds (share of visible depth, minutes to exit), correlation and Monte Carlo model runs.

-- Order-book depth (latest per symbol): levels as [[price, quantity, orders], ...], best first. Written by the
-- market-data collector when the source gives depth (Upstox quotes: 5 levels) or by the depth API for other sources.
CREATE TABLE IF NOT EXISTS md_depth (
    account_id    UUID NOT NULL,
    broker_symbol TEXT NOT NULL,
    bids          JSONB NOT NULL,
    asks          JSONB NOT NULL,
    levels        INTEGER NOT NULL,
    source        TEXT NOT NULL DEFAULT 'COLLECTOR',
    received_at   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (account_id, broker_symbol)
);

-- SPAN-style parameters per underlying (R9). The values seeded here are ILLUSTRATIVE starting points, not the
-- clearing corporation's figures: replace them from the exchange's SPAN risk parameter file (Risk › SPAN margin).
CREATE TABLE IF NOT EXISTS risk_span_params (
    underlying           TEXT PRIMARY KEY,                 -- '*' is the default for any other underlying
    price_scan_pct       NUMERIC(10, 4) NOT NULL CHECK (price_scan_pct > 0 AND price_scan_pct <= 50),
    vol_scan_pct         NUMERIC(10, 4) NOT NULL CHECK (vol_scan_pct >= 0 AND vol_scan_pct <= 100),
    short_option_min_pct NUMERIC(10, 4) NOT NULL CHECK (short_option_min_pct >= 0 AND short_option_min_pct <= 50),
    exposure_pct         NUMERIC(10, 4) NOT NULL CHECK (exposure_pct >= 0 AND exposure_pct <= 50),
    extreme_multiple     NUMERIC(10, 4) NOT NULL DEFAULT 2 CHECK (extreme_multiple >= 1 AND extreme_multiple <= 5),
    extreme_cover        NUMERIC(10, 4) NOT NULL DEFAULT 0.35 CHECK (extreme_cover > 0 AND extreme_cover <= 1),
    default_vol_pct      NUMERIC(10, 4) NOT NULL DEFAULT 15 CHECK (default_vol_pct > 0 AND default_vol_pct <= 300),
    source               TEXT NOT NULL DEFAULT 'ILLUSTRATIVE',
    version              INTEGER NOT NULL DEFAULT 1,
    updated_by           TEXT NOT NULL DEFAULT 'system',
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO risk_span_params(underlying, price_scan_pct, vol_scan_pct, short_option_min_pct, exposure_pct, default_vol_pct) VALUES
 ('NIFTY', 6, 4, 3, 2, 14), ('BANKNIFTY', 7, 4, 3, 2, 16), ('FINNIFTY', 7, 4, 3, 2, 16), ('MIDCPNIFTY', 8, 4, 3, 2, 18),
 ('NIFTYNXT50', 8, 4, 3, 2, 18), ('SENSEX', 6, 4, 3, 2, 14), ('BANKEX', 7, 4, 3, 2, 16), ('SENSEX50', 6, 4, 3, 2, 14),
 ('*', 12, 6, 5, 3.5, 30)
ON CONFLICT (underlying) DO NOTHING;

ALTER TABLE risk_limits DROP CONSTRAINT IF EXISTS risk_limits_kind_check;
ALTER TABLE risk_limits ADD CONSTRAINT risk_limits_kind_check CHECK (kind IN ('MAX_ORDER_QTY', 'MAX_POSITION_QTY', 'MAX_OPEN_ORDERS',
    'MAX_ORDERS_PER_MINUTE', 'MAX_DAILY_LOSS', 'MAX_DRAWDOWN_PCT', 'MAX_GROSS_EXPOSURE', 'MAX_INSTRUMENT_EXPOSURE', 'MAX_MARGIN_PCT',
    'MAX_VAR_PCT', 'MAX_ORDER_NOTIONAL', 'MAX_PRICE_DEVIATION_PCT', 'MAX_LEVERAGE', 'MAX_FIRM_GROSS_EXPOSURE', 'MAX_FIRM_NET_EXPOSURE',
    'MAX_FACTOR_GROSS', 'MAX_FACTOR_NET', 'MAX_OPTION_DELTA', 'MAX_OPTION_GAMMA', 'MAX_OPTION_VEGA',
    'MAX_OPEN_POSITIONS', 'MAX_TRADES_PER_DAY', 'MAX_LOSING_STREAK', 'MIN_SECONDS_BETWEEN_TRADES', 'MAX_CONCENTRATION_PCT',
    'MAX_BROKER_EXPOSURE', 'MAX_SPREAD_PCT', 'MAX_ES_PCT', 'MAX_RISK_PER_TRADE_PCT', 'MAX_HOLDING_MINUTES', 'MAX_STRESS_LOSS_PCT',
    'MAX_DEPTH_SHARE_PCT', 'MAX_EXIT_MINUTES', 'MAX_SPAN_MARGIN_PCT'));

-- Custom risk graphs (G-13): bindings made before 1.29.0 were advisory by promise; they stay advisory until a Risk
-- approver switches each one to ENFORCE. New bindings enforce unless marked ADVISORY.
UPDATE calc_bindings SET parameters = parameters || '{"mode": "ADVISORY"}'::jsonb
 WHERE kind = 'RISK_CHECK' AND NOT (parameters ? 'mode');

-- Utilisation of non-account scopes keeps which account was the closest to its limit.
ALTER TABLE risk_utilisation ADD COLUMN IF NOT EXISTS account_id UUID;
