-- 1.26.0 (DEC-175, CR-12 / MD-6): exact decimal prices, without rewriting the history tables.
-- Prices reach COREI as binary doubles (MT5 and most broker APIs send them so). The order path already turns each one
-- into an exact Decimal (its shortest round-trip decimal, then the instrument's tick) before risk, orders and fills.
-- These views give every other reader — exports, reconciliation, auditors, SQL console — the same exact NUMERIC
-- values: md_exact(x) is the stored double as a decimal of 15 significant digits (PostgreSQL float8 → numeric), which
-- removes binary noise (0.30000000000000004 → 0.3) and keeps every real price exactly (no price has more digits).
-- Converting the stored columns themselves (md_ticks, md_bars, md_latest) to NUMERIC stays an available option for a
-- later release: it rewrites every partition and moves 19 readers from float to Decimal arithmetic.
CREATE OR REPLACE FUNCTION md_exact(x DOUBLE PRECISION) RETURNS NUMERIC
    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$ SELECT x::numeric $$;

CREATE OR REPLACE VIEW md_latest_exact AS
    SELECT account_id, broker_symbol, md_exact(bid) AS bid, md_exact(ask) AS ask, md_exact(last) AS last,
           md_exact(ask) - md_exact(bid) AS spread, source_time, received_at, seq
    FROM md_latest;

CREATE OR REPLACE VIEW md_bars_exact AS
    SELECT account_id, broker_symbol, timeframe, bar_time, md_exact(open) AS open, md_exact(high) AS high, md_exact(low) AS low,
           md_exact(close) AS close, ticks, spread_avg, volume, source, complete
    FROM md_bars;
