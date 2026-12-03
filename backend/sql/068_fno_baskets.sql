-- 0.95.0: an options basket — the legs of one F&O selection or plan sent as one request through risk and the order
-- engine (paper first). The orders themselves live in oms_orders (one per leg slice, each with its own idempotent client
-- order id); this row ties them together so the desk can show the basket's progress and, when a leg fails after others
-- filled, unwind the filled legs. Insert-only for its request; order states are read from oms_orders.
CREATE TABLE IF NOT EXISTS fno_baskets (
    id UUID PRIMARY KEY,
    ticket_key TEXT NOT NULL UNIQUE CHECK (ticket_key ~ '^[A-Za-z0-9_-]{8,64}$'),   -- the screen's key: a double click is one basket
    account_id UUID NOT NULL REFERENCES cfg_accounts(id),
    mode TEXT NOT NULL CHECK (mode IN ('PAPER', 'BROKER')),
    underlying TEXT NOT NULL,
    expiry DATE NOT NULL,
    plan_id UUID REFERENCES oc_plans(id),
    snapshot_id UUID,                                    -- the option-chain read the prices came from
    request JSONB NOT NULL,                              -- legs, sizes, limits, slices and checks as sent
    order_ids UUID[] NOT NULL,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS fno_baskets_recent ON fno_baskets (created_at DESC);
