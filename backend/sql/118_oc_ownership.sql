-- 1.42.0 (DEC-203): option-chain reads belong to the organisation that made them; exchange rules are shared reference data.
-- Why: the audit of 16 Dec 2026 found an individual customer seeing the developer's option chain. Stored chain reads
-- (oc_snapshots) had no organisation, so "stored reads only" returned the newest read of anyone — and with it history,
-- term structure, levels, the forecast report and the strategy builder's prices. Re-showing one organisation's broker feed
-- to another is also redistribution of exchange data. Scheduled reads (oc_watch) could be changed by id across
-- organisations. The other way round, the dated exchange rules (lot size, expiry weekday, freeze) had become the home
-- organisation's only, so customers' F&O checks saw no lot size.
-- What: oc_snapshots and oc_watch carry their organisation (taken from the account that read; else the session's; else
-- home) under the same row-level security as the rest. fno_rules: everyone reads the home organisation's rules (the
-- platform maintains them) plus their own; each organisation writes only its own (overrides).
-- Must never: drop or rewrite a stored read; let one organisation read another's chain; hide the shared exchange rules.

-- oc_snapshots is append-only (a trigger refuses updates): the one-off fill below runs with that trigger paused, in this
-- migration's own transaction, and only sets the new column.
ALTER TABLE oc_snapshots DISABLE TRIGGER oc_snapshots_no_update;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['oc_snapshots', 'oc_watch'] LOOP
    EXECUTE format('ALTER TABLE %I ADD COLUMN IF NOT EXISTS tenant_id uuid REFERENCES org_tenants(id)', t);
    EXECUTE format('UPDATE %I x SET tenant_id = a.tenant_id FROM cfg_accounts a WHERE x.tenant_id IS NULL AND a.id = x.account_id', t);
    EXECUTE format('UPDATE %I SET tenant_id = %L WHERE tenant_id IS NULL', t, '00000000-0000-0000-0000-000000000001');
    EXECUTE format('ALTER TABLE %I ALTER COLUMN tenant_id SET NOT NULL', t);
    EXECUTE format('DROP TRIGGER IF EXISTS corei_tenant_fill ON %I', t);
    EXECUTE format('CREATE TRIGGER corei_tenant_fill BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION corei_tenant_fill(%L, %L)', t, 'account_id', 'cfg_accounts');
    EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (tenant_id)', t || '_tenant', t);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS corei_tenant ON %I', t);
    EXECUTE format('CREATE POLICY corei_tenant ON %I USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id))', t);
  END LOOP;
END $$;

ALTER TABLE oc_snapshots ENABLE TRIGGER oc_snapshots_no_update;

CREATE INDEX IF NOT EXISTS oc_snapshots_tenant_chain ON oc_snapshots (tenant_id, underlying, expiry, taken_at DESC);

-- Exchange rules: shared reference (home organisation) + each organisation's own overrides.
DROP POLICY IF EXISTS corei_tenant ON fno_rules;
DROP POLICY IF EXISTS corei_tenant_read ON fno_rules;
DROP POLICY IF EXISTS corei_tenant_write ON fno_rules;
CREATE POLICY corei_tenant_read ON fno_rules FOR SELECT
  USING (corei_tenant_visible(tenant_id) OR tenant_id = '00000000-0000-0000-0000-000000000001'::uuid);
CREATE POLICY corei_tenant_write ON fno_rules FOR ALL USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id));
ALTER TABLE fno_rules DROP CONSTRAINT IF EXISTS fno_rules_exchange_underlying_field_effective_from_key;
CREATE UNIQUE INDEX IF NOT EXISTS fno_rules_tenant_key ON fno_rules (tenant_id, exchange, underlying, field, effective_from);
