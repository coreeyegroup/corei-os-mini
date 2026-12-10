-- 1.39.0 (DEC-191): installation-wide versus per-organisation data.
-- Why: the audit of an individual's login (11 Dec 2026) found watchlists, alert rules (and their fires), option-chain plans
-- and governance evidence kept in one copy for every organisation: a customer's watchlist appeared to the developer and
-- the option-chain journal listed every organisation's plans. These tables now carry their organisation under the same
-- row-level security as the rest (corei_tenant_visible); rows written before 1.39.0 belong to the home organisation.
-- Also: an owner who joined by invitation was stored as an ordinary member (the Owner role was right) — repaired; and
-- cfg_user_renames keeps every login rename (old → new) so history stays readable.
-- Must never: drop a row; weaken row-level security; change who can sign in.

DO $$
DECLARE t text; parent text[];
BEGIN
  FOREACH t IN ARRAY ARRAY['intel_watchlists', 'intel_rules', 'intel_rule_fires', 'oc_plans', 'gov_evidence'] LOOP
    EXECUTE format('ALTER TABLE %I ADD COLUMN IF NOT EXISTS tenant_id uuid REFERENCES org_tenants(id)', t);
    EXECUTE format('UPDATE %I SET tenant_id = %L WHERE tenant_id IS NULL', t, '00000000-0000-0000-0000-000000000001');
    EXECUTE format('ALTER TABLE %I ALTER COLUMN tenant_id SET NOT NULL', t);
    EXECUTE format('DROP TRIGGER IF EXISTS corei_tenant_fill ON %I', t);
    IF t = 'intel_rule_fires' THEN   -- a fire belongs to its rule's organisation (the engine runs for every organisation)
      EXECUTE format('CREATE TRIGGER corei_tenant_fill BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION corei_tenant_fill(%L, %L)', t, 'rule_id', 'intel_rules');
    ELSE
      EXECUTE format('CREATE TRIGGER corei_tenant_fill BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION corei_tenant_fill()', t);
    END IF;
    EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (tenant_id)', t || '_tenant', t);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS corei_tenant ON %I', t);
    EXECUTE format('CREATE POLICY corei_tenant ON %I USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id))', t);
  END LOOP;
END $$;

-- Names are unique within an organisation, not across the platform.
ALTER TABLE intel_watchlists DROP CONSTRAINT IF EXISTS intel_watchlists_name_key;
ALTER TABLE intel_rules DROP CONSTRAINT IF EXISTS intel_rules_name_key;
CREATE UNIQUE INDEX IF NOT EXISTS intel_watchlists_tenant_name ON intel_watchlists (tenant_id, name);
CREATE UNIQUE INDEX IF NOT EXISTS intel_rules_tenant_name ON intel_rules (tenant_id, name);

-- Owners stored as members (owner invitations before 1.39.0).
UPDATE org_memberships m SET kind = 'OWNER'
 WHERE m.kind <> 'OWNER' AND m.status = 'ACTIVE'
   AND EXISTS (SELECT 1 FROM org_grants g WHERE g.membership_id = m.id AND g.role_code = 'OWNER' AND g.status = 'ACTIVE');

CREATE TABLE IF NOT EXISTS cfg_user_renames (
    id         uuid PRIMARY KEY,
    user_id    uuid NOT NULL REFERENCES cfg_users(id),
    old_name   text NOT NULL,
    new_name   text NOT NULL,
    renamed_by text NOT NULL,
    reason     text NOT NULL,
    renamed_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS cfg_user_renames_old ON cfg_user_renames (old_name);
