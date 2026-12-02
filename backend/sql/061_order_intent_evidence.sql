ALTER TABLE oms_orders ADD COLUMN IF NOT EXISTS ticket_origin JSONB;
ALTER TABLE oms_orders ADD COLUMN IF NOT EXISTS decision_quote JSONB;
ALTER TABLE oms_orders ADD COLUMN IF NOT EXISTS submitted_terms JSONB;

CREATE TABLE IF NOT EXISTS ei_evaluations (
    id UUID PRIMARY KEY,
    operator TEXT NOT NULL,
    evaluated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    profile JSONB NOT NULL,
    evidence JSONB NOT NULL
);

CREATE TABLE IF NOT EXISTS oms_ticket_requests (
    first_client_order_id TEXT PRIMARY KEY REFERENCES oms_orders(client_order_id),
    actor TEXT NOT NULL,
    request JSONB NOT NULL,
    order_ids UUID[] NOT NULL CHECK (cardinality(order_ids) > 0)
);
