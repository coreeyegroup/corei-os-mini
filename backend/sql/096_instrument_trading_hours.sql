-- 1.26.0 (DEC-175, CR-21 / G-MD-04): an instrument's own trading hours, when they differ from its market's session.
-- Example: a broker's CFD on an index that trades 01:05–23:55 server time, or a commodity with a daily break.
-- NULL (default) = the market's session and holidays only, as before. When set, both must be open.
-- Shape: {"zone": "Europe/Athens", "windows": [{"days": [1,2,3,4,5], "open": "01:05", "close": "23:55"}, …]}
-- days: ISO weekday 1 = Monday … 7 = Sunday; a window whose close is before its open runs past midnight.
ALTER TABLE cfg_instruments ADD COLUMN IF NOT EXISTS trading_hours JSONB;
