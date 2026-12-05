-- 1.8.0 (DEC-151): firm-wide limits across accounts (G16), the per-exchange order rate (S-5.7) and the broker's own
-- trading permission per account (S-1.6).
--
-- Firm-wide limits: MAX_FIRM_GROSS_EXPOSURE and MAX_FIRM_NET_EXPOSURE add up every account of a book in the firm's
-- reporting currency (tr_settings.firm_currency, chosen by the owner; NULL until chosen, and the limits cannot be set
-- before it is).
--
-- Per-exchange order rate: exchanges count every place, modify and cancel of an API client per exchange in any
-- rolling second (India: 10 per second without separate registration). tr_exchange_sends records each one, so the
-- limit holds across processes and restarts. cfg_connections.exchange_orders_per_second sets it per connection;
-- NULL means the regulatory default for the adapter (10 for Indian broker APIs, none otherwise).
ALTER TABLE tr_settings ADD COLUMN IF NOT EXISTS firm_currency TEXT CHECK (firm_currency ~ '^[A-Z0-9]{2,10}$');

ALTER TABLE risk_limits DROP CONSTRAINT IF EXISTS risk_limits_kind_check;
ALTER TABLE risk_limits ADD CONSTRAINT risk_limits_kind_check CHECK (kind IN ('MAX_ORDER_QTY', 'MAX_POSITION_QTY', 'MAX_OPEN_ORDERS',
    'MAX_ORDERS_PER_MINUTE', 'MAX_DAILY_LOSS', 'MAX_DRAWDOWN_PCT', 'MAX_GROSS_EXPOSURE', 'MAX_INSTRUMENT_EXPOSURE', 'MAX_MARGIN_PCT',
    'MAX_VAR_PCT', 'MAX_ORDER_NOTIONAL', 'MAX_PRICE_DEVIATION_PCT', 'MAX_LEVERAGE', 'MAX_FIRM_GROSS_EXPOSURE', 'MAX_FIRM_NET_EXPOSURE'));
ALTER TABLE risk_limits DROP CONSTRAINT IF EXISTS risk_limits_firm_kinds_firm_scope;
ALTER TABLE risk_limits ADD CONSTRAINT risk_limits_firm_kinds_firm_scope
    CHECK (kind NOT IN ('MAX_FIRM_GROSS_EXPOSURE', 'MAX_FIRM_NET_EXPOSURE') OR scope = 'FIRM');

ALTER TABLE cfg_connections ADD COLUMN IF NOT EXISTS exchange_orders_per_second NUMERIC(10, 2)
    CHECK (exchange_orders_per_second IS NULL OR exchange_orders_per_second > 0);

CREATE TABLE IF NOT EXISTS tr_exchange_sends (
    connection_id UUID NOT NULL,
    exchange      TEXT NOT NULL CHECK (length(exchange) BETWEEN 1 AND 20),
    action        TEXT NOT NULL CHECK (action IN ('PLACE', 'MODIFY', 'CANCEL')),
    at            TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS tr_exchange_sends_window ON tr_exchange_sends (connection_id, exchange, at);

-- What the broker itself says about trading on each account (S-1.6): kept from MT5 book reads (TradeAllowed) and the
-- Upstox login (is_active, exchanges). LIVE orders need a record no older than permission_max_age_hours.
CREATE TABLE IF NOT EXISTS cfg_account_permissions (
    account_id      UUID PRIMARY KEY REFERENCES cfg_accounts(id) ON DELETE CASCADE,
    trading_allowed BOOLEAN NOT NULL,
    segments        TEXT[],
    source          TEXT NOT NULL CHECK (source IN ('MT5_BOOK_READ', 'UPSTOX_LOGIN')),
    detail          JSONB NOT NULL DEFAULT '{}'::jsonb,
    checked_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE tr_settings ADD COLUMN IF NOT EXISTS permission_max_age_hours INTEGER NOT NULL DEFAULT 24
    CHECK (permission_max_age_hours BETWEEN 1 AND 168);
