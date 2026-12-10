-- 1.37.0 (DEC-189): strategy lifecycle — archive, restore and permanent delete of strategies made for a test or by mistake.
-- Why: a strategy could only be ACTIVE or RETIRED; tests and mistakes stayed in every list for ever.
-- What:
--   * ARCHIVED status: hidden from lists by default, read-only, restorable (archived_from remembers ACTIVE or RETIRED).
--   * cfg_strategy_tombstones: one insert-only row per permanently deleted strategy (who, when, why, how many versions
--     and how many research trials it had), so deleting a failed strategy never hides how many tries were made.
--   * si_case_events stays append-only, with one narrow exception: the permanent-delete transaction sets
--     corei.purge_strategy to that strategy's id and may delete that strategy's own case events, nothing else.
-- Must never: allow deleting a strategy that had a deployment, an approval or an order (enforced by the API in the same
--   transaction); let tombstones be changed or removed; widen the case-event exception beyond the purged strategy.

ALTER TABLE cfg_strategies DROP CONSTRAINT IF EXISTS cfg_strategies_status_check;
ALTER TABLE cfg_strategies ADD CONSTRAINT cfg_strategies_status_check CHECK (status IN ('ACTIVE', 'RETIRED', 'ARCHIVED'));
ALTER TABLE cfg_strategies ADD COLUMN IF NOT EXISTS archived_at timestamptz;
ALTER TABLE cfg_strategies ADD COLUMN IF NOT EXISTS archived_by text;
ALTER TABLE cfg_strategies ADD COLUMN IF NOT EXISTS archive_reason text NOT NULL DEFAULT '' CHECK (length(archive_reason) <= 500);
ALTER TABLE cfg_strategies ADD COLUMN IF NOT EXISTS archived_from text CHECK (archived_from IN ('ACTIVE', 'RETIRED'));

CREATE TABLE IF NOT EXISTS cfg_strategy_tombstones (
    id          uuid PRIMARY KEY,
    strategy_id uuid NOT NULL,
    code        text NOT NULL,
    name        text NOT NULL,
    versions    integer NOT NULL DEFAULT 0,
    trials      integer NOT NULL DEFAULT 0,
    backtests   integer NOT NULL DEFAULT 0,
    reason      text NOT NULL CHECK (length(btrim(reason)) >= 5),
    detail      jsonb NOT NULL DEFAULT '{}',
    deleted_by  text NOT NULL,
    deleted_at  timestamptz NOT NULL DEFAULT now(),
    tenant_id   uuid NOT NULL REFERENCES org_tenants(id)
);
CREATE INDEX IF NOT EXISTS cfg_strategy_tombstones_tenant ON cfg_strategy_tombstones (tenant_id, deleted_at DESC);

CREATE OR REPLACE FUNCTION cfg_strategy_tombstones_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'cfg_strategy_tombstones is insert-only'; END $$;
DROP TRIGGER IF EXISTS cfg_strategy_tombstones_immutable ON cfg_strategy_tombstones;
CREATE TRIGGER cfg_strategy_tombstones_immutable BEFORE UPDATE OR DELETE ON cfg_strategy_tombstones
    FOR EACH ROW EXECUTE FUNCTION cfg_strategy_tombstones_immutable();

-- The organisation's rows only, as every organisation-owned table since 105.
DROP TRIGGER IF EXISTS corei_tenant_fill ON cfg_strategy_tombstones;
CREATE TRIGGER corei_tenant_fill BEFORE INSERT ON cfg_strategy_tombstones FOR EACH ROW EXECUTE FUNCTION corei_tenant_fill();
ALTER TABLE cfg_strategy_tombstones ENABLE ROW LEVEL SECURITY;
ALTER TABLE cfg_strategy_tombstones FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS corei_tenant ON cfg_strategy_tombstones;
CREATE POLICY corei_tenant ON cfg_strategy_tombstones USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id));

CREATE OR REPLACE FUNCTION si_case_events_append_only() RETURNS trigger AS $si$
BEGIN
    IF TG_OP = 'DELETE' AND OLD.strategy_id::text = current_setting('corei.purge_strategy', true) THEN
        RETURN OLD;   -- 1.37.0: only inside the permanent delete of this very strategy
    END IF;
    RAISE EXCEPTION 'si_case_events is append-only';
END;
$si$ LANGUAGE plpgsql;
