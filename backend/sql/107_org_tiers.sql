-- 1.34.0 (DEC-183): an organisation can move from the shared tables to its own schema, or to a dedicated database
-- (its own COREI instance), by an automated, logged procedure: pause → copy → verify → switch, with rollback.
-- Shared tables keep a moved organisation's original rows (insert-only audit rows are never deleted) but hide them from
-- everyone else; the organisation's own requests and jobs read and write its schema.

ALTER TABLE org_tenants ADD COLUMN IF NOT EXISTS isolation_target text;
ALTER TABLE org_tenants ADD COLUMN IF NOT EXISTS isolation_url text;
ALTER TABLE org_tenants ADD COLUMN IF NOT EXISTS isolation_since timestamptz;

CREATE TABLE IF NOT EXISTS org_tier_moves (
    id            uuid PRIMARY KEY,
    tenant_id     uuid NOT NULL REFERENCES org_tenants(id),
    from_tier     text NOT NULL CHECK (from_tier IN ('POOLED', 'SCHEMA', 'DATABASE')),
    to_tier       text NOT NULL CHECK (to_tier IN ('POOLED', 'SCHEMA', 'DATABASE')),
    target        text NOT NULL,
    state         text NOT NULL DEFAULT 'PLANNED' CHECK (state IN ('PLANNED', 'RUNNING', 'SWITCHED', 'ROLLED_BACK', 'FAILED')),
    steps         jsonb NOT NULL DEFAULT '[]',
    verification  jsonb NOT NULL DEFAULT '{}',
    reason        text NOT NULL,
    requested_by  text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz
);
CREATE INDEX IF NOT EXISTS org_tier_moves_tenant ON org_tier_moves(tenant_id, created_at DESC);

-- Row visibility: as before (request organisation, all for the platform, everything for system jobs), and a moved
-- organisation's rows in the shared tables are hidden unless the statement runs inside that organisation's own tier
-- (corei.tier = on, set by the application with the schema search path). corei.moved lists moved organisations.
CREATE OR REPLACE FUNCTION corei_tenant_visible(t uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT (COALESCE(current_setting('corei.tenant_id', true), '') = ''
          OR current_setting('corei.tenant_all', true) = 'on'
          OR t::text = current_setting('corei.tenant_id', true))
     AND (COALESCE(current_setting('corei.tier', true), '') = 'on'
          OR position(t::text IN COALESCE(current_setting('corei.moved', true), '')) = 0)
$$;
