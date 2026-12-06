-- 1.17.0 (DEC-164): exposure by risk factor across accounts (S-5.2) and options risk per underlying (S-5.3).
-- risk_limits.factor: the factor a FIRM limit is on — CURRENCY:<ccy>, ASSET_CLASS:<class>, UNDERLYING:<symbol> or
--   SECTOR:<name>. New kinds: MAX_FACTOR_GROSS / MAX_FACTOR_NET (firm currency) and MAX_OPTION_DELTA (units of the
--   underlying), MAX_OPTION_GAMMA (units per point), MAX_OPTION_VEGA (currency per volatility point) on an UNDERLYING.
-- cfg_instruments.sector: optional grouping for SECTOR factors (empty = no sector factor).
ALTER TABLE risk_limits ADD COLUMN IF NOT EXISTS factor TEXT CHECK (factor IS NULL OR factor ~ '^(CURRENCY|ASSET_CLASS|UNDERLYING|SECTOR):[A-Z0-9._/-]{1,40}$');
ALTER TABLE risk_limits DROP CONSTRAINT IF EXISTS risk_limits_kind_check;
ALTER TABLE risk_limits ADD CONSTRAINT risk_limits_kind_check CHECK (kind IN ('MAX_ORDER_QTY', 'MAX_POSITION_QTY', 'MAX_OPEN_ORDERS',
    'MAX_ORDERS_PER_MINUTE', 'MAX_DAILY_LOSS', 'MAX_DRAWDOWN_PCT', 'MAX_GROSS_EXPOSURE', 'MAX_INSTRUMENT_EXPOSURE', 'MAX_MARGIN_PCT',
    'MAX_VAR_PCT', 'MAX_ORDER_NOTIONAL', 'MAX_PRICE_DEVIATION_PCT', 'MAX_LEVERAGE', 'MAX_FIRM_GROSS_EXPOSURE', 'MAX_FIRM_NET_EXPOSURE',
    'MAX_FACTOR_GROSS', 'MAX_FACTOR_NET', 'MAX_OPTION_DELTA', 'MAX_OPTION_GAMMA', 'MAX_OPTION_VEGA'));
ALTER TABLE risk_limits DROP CONSTRAINT IF EXISTS risk_limits_factor_kinds;
ALTER TABLE risk_limits ADD CONSTRAINT risk_limits_factor_kinds CHECK (
    (kind IN ('MAX_FACTOR_GROSS', 'MAX_FACTOR_NET', 'MAX_OPTION_DELTA', 'MAX_OPTION_GAMMA', 'MAX_OPTION_VEGA')) = (factor IS NOT NULL)
    AND (kind NOT IN ('MAX_FACTOR_GROSS', 'MAX_FACTOR_NET', 'MAX_OPTION_DELTA', 'MAX_OPTION_GAMMA', 'MAX_OPTION_VEGA') OR scope = 'FIRM')
    AND (kind NOT IN ('MAX_OPTION_DELTA', 'MAX_OPTION_GAMMA', 'MAX_OPTION_VEGA') OR factor LIKE 'UNDERLYING:%'));
ALTER TABLE cfg_instruments ADD COLUMN IF NOT EXISTS sector TEXT CHECK (sector IS NULL OR sector ~ '^[A-Z0-9._/-]{1,40}$');
