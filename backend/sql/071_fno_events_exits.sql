-- 1.1.0 (1) Market events calendar: RBI policy, budget, CPI, Fed, results, elections, holidays-eve — anything that moves
-- volatility on a known date. The options intelligence reads it as an input (EVENT regime, wider move distribution); the
-- operator adds rows by hand or imports a CSV (any source: exchange, RBI, a vendor). Changes are audited (cfg_audit_log).
CREATE TABLE IF NOT EXISTS fno_events (
    id UUID PRIMARY KEY,
    at TIMESTAMPTZ NOT NULL,                              -- when it happens (announcement time; 09:15 IST when only the day is known)
    name TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 200),
    kind TEXT NOT NULL CHECK (kind IN ('CENTRAL_BANK', 'BUDGET', 'INFLATION', 'GDP', 'FED', 'RESULTS', 'ELECTION', 'EXPIRY', 'GLOBAL', 'OTHER')),
    impact TEXT NOT NULL CHECK (impact IN ('HIGH', 'MEDIUM', 'LOW')),
    underlyings TEXT[] NOT NULL DEFAULT '{}',             -- empty: every underlying
    source TEXT NOT NULL DEFAULT 'manual',
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (at, name)
);
CREATE INDEX IF NOT EXISTS fno_events_at ON fno_events (at);

-- 1.1.0 (2) Enforced exits for an options basket: stop, target, trailing stop on the position's net value, and a time
-- exit. The scheduler checks them on every chain read and closes every open leg through the order engine and risk
-- (oms.flatten). Paper baskets are enforced by default; a broker basket only when the operator set enforce_at_broker.
-- Each trigger is recorded once (fno_basket_exits, insert-only) with the value that fired it.
ALTER TABLE fno_baskets ADD COLUMN IF NOT EXISTS exit_plan JSONB;
CREATE TABLE IF NOT EXISTS fno_basket_exits (
    basket_id UUID PRIMARY KEY REFERENCES fno_baskets(id),
    why TEXT NOT NULL CHECK (why IN ('STOP', 'TARGET', 'TRAIL', 'TIME', 'MANUAL')),
    net_value NUMERIC,
    peak_value NUMERIC,
    detail JSONB NOT NULL,
    order_ids UUID[] NOT NULL,
    actor TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
