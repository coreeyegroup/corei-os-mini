-- 1.27.0 (DEC-176, G-MD-04): the broker's own trading sessions per symbol, as the MT5 terminal reports them
-- (SymbolInfoSessionTrade, server time, with the server's UTC offset at the time of the push). Read-only facts: an
-- operator applies them to an instrument's trading hours (Configuration › Instruments › "Use the broker's hours").
ALTER TABLE md_symbol_catalog ADD COLUMN IF NOT EXISTS trading_hours JSONB;
