-- 1.12.0 (DEC-156): three-way reconciliation of cash, fees and fill confirmation; performance net of costs.
--
-- pt_broker_deals.kind: what an MT5 deal is — TRADE, or a money movement (BALANCE deposits/withdrawals, CREDIT,
--   CHARGE, CORRECTION, BONUS, COMMISSION, INTEREST, DIVIDEND, TAX); only trades are positions or external trades.
-- pt_cash_anchors: the broker balance a cash check starts from (set automatically by the first read, re-set by the
--   owner with a reason). Expected balance = anchor + every broker deal since (profit, commission, swap, fee) +
--   recorded cash movements since.
-- pt_cash_movements: money the broker's history does not show (owner-recorded, with a reason).
-- New break kinds: CASH_MISMATCH, FEE_MISMATCH (broker charges vs the fee schedule in force), FILL_UNCONFIRMED (a
--   COREI fill with no broker deal behind it).
ALTER TABLE pt_broker_deals ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'TRADE';

CREATE TABLE IF NOT EXISTS pt_cash_anchors (
    account_id UUID PRIMARY KEY REFERENCES cfg_accounts(id) ON DELETE CASCADE,
    balance    NUMERIC(38, 12) NOT NULL,
    currency   TEXT,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    set_by     TEXT NOT NULL,
    reason     TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS pt_cash_movements (
    id          UUID PRIMARY KEY,
    account_id  UUID NOT NULL REFERENCES cfg_accounts(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('DEPOSIT', 'WITHDRAWAL', 'CORRECTION', 'CHARGE', 'CREDIT', 'INTEREST', 'TAX', 'OTHER')),
    amount      NUMERIC(38, 12) NOT NULL CHECK (amount <> 0),
    currency    TEXT NOT NULL CHECK (currency ~ '^[A-Z0-9]{2,10}$'),
    at          TIMESTAMPTZ NOT NULL,
    recorded_by TEXT NOT NULL,
    reason      TEXT NOT NULL CHECK (length(reason) BETWEEN 5 AND 500),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS pt_cash_movements_account ON pt_cash_movements (account_id, at);

ALTER TABLE pt_breaks DROP CONSTRAINT IF EXISTS pt_breaks_kind_check;
ALTER TABLE pt_breaks ADD CONSTRAINT pt_breaks_kind_check CHECK (kind IN ('POSITION_MISMATCH', 'MISSING_AT_BROKER', 'NOT_IN_COREI', 'EXTERNAL_TRADE',
    'FILL_MISSING', 'ORDER_STATE', 'CASH', 'INTERNAL_POSITION', 'CASH_MISMATCH', 'FEE_MISMATCH', 'FILL_UNCONFIRMED'));

ALTER TABLE tr_settings ADD COLUMN IF NOT EXISTS recon_cash_tolerance NUMERIC(38, 12) NOT NULL DEFAULT 0.05 CHECK (recon_cash_tolerance >= 0);
ALTER TABLE tr_settings ADD COLUMN IF NOT EXISTS recon_fee_tolerance_pct NUMERIC(10, 4) NOT NULL DEFAULT 5 CHECK (recon_fee_tolerance_pct >= 0);
ALTER TABLE tr_settings ADD COLUMN IF NOT EXISTS recon_confirm_minutes INTEGER NOT NULL DEFAULT 10 CHECK (recon_confirm_minutes BETWEEN 1 AND 1440);
