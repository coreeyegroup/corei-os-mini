-- 1.34.0 (DEC-183): codes and names are unique inside one organisation, not across the platform.
-- Before: two organisations could not both have an account "MAIN", a connection "IBKR_LIVE", a strategy "TREND",
-- a playbook "DAILY_LOSS" or a firm-wide limit / kill switch / trading state (one per platform). After: each
-- organisation has its own namespace; the same code in two organisations is two different records.
-- Safe to re-run: every step checks the catalogue first. No row is updated (append-only tables stay untouched).

DO $codes$
DECLARE
  r record;
BEGIN
  -- unique constraints: (code) → (tenant_id, code)
  FOR r IN SELECT * FROM (VALUES
      ('calc_graphs', 'calc_graphs_code_key', 'code'),
      ('cfg_account_groups', 'cfg_account_groups_code_key', 'code'),
      ('cfg_accounts', 'cfg_accounts_code_key', 'code'),
      ('cfg_connections', 'cfg_connections_code_key', 'code'),
      ('cfg_strategies', 'cfg_strategies_code_key', 'code'),
      ('ei_profiles', 'ei_profiles_code_key', 'code'),
      ('int_clients', 'int_clients_code_key', 'code'),
      ('risk_playbooks', 'risk_playbooks_code_key', 'code'),
      ('risk_profiles', 'risk_profiles_version_key', 'version'),
      ('risk_stress_scenarios', 'risk_stress_scenarios_name_key', 'name'),
      ('sig_definitions', 'sig_definitions_code_key', 'code')) AS v(tbl, old_name, col)
  LOOP
    IF to_regclass(r.tbl) IS NULL THEN CONTINUE; END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = r.old_name AND conrelid = to_regclass(r.tbl)) THEN
      EXECUTE format('ALTER TABLE %I DROP CONSTRAINT %I', r.tbl, r.old_name);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = r.tbl || '_tenant_' || r.col || '_key' AND conrelid = to_regclass(r.tbl)) THEN
      EXECUTE format('ALTER TABLE %I ADD CONSTRAINT %I UNIQUE (tenant_id, %I)', r.tbl, r.tbl || '_tenant_' || r.col || '_key', r.col);
    END IF;
  END LOOP;
END $codes$;

-- partial unique indexes: one firm-wide (no target) row per organisation, not per platform
DROP INDEX IF EXISTS risk_kill_one_engaged;
CREATE UNIQUE INDEX IF NOT EXISTS risk_kill_one_engaged_org ON risk_kill_switches
  (tenant_id, scope, COALESCE(target_id, '00000000-0000-0000-0000-000000000000'::uuid)) WHERE engaged;
DROP INDEX IF EXISTS risk_limits_one;
CREATE UNIQUE INDEX IF NOT EXISTS risk_limits_one_org ON risk_limits
  (tenant_id, scope, COALESCE(target_id, '00000000-0000-0000-0000-000000000000'::uuid), kind, COALESCE(factor, ''::text), applies_to) WHERE expires_at IS NULL;
DROP INDEX IF EXISTS risk_states_one;
CREATE UNIQUE INDEX IF NOT EXISTS risk_states_one_org ON risk_states
  (tenant_id, scope, COALESCE(target_id, '00000000-0000-0000-0000-000000000000'::uuid));
DROP INDEX IF EXISTS calc_bindings_one_active;
CREATE UNIQUE INDEX IF NOT EXISTS calc_bindings_one_active_org ON calc_bindings (tenant_id, kind, target) WHERE active;

-- The organisation a statement acts for: the request's (row-level security context), else the home organisation
-- (background jobs and records made before organisations existed). Lookups by code use it so they stay exact even for
-- a database role that bypasses row-level security.
CREATE OR REPLACE FUNCTION corei_ctx_tenant() RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT COALESCE(NULLIF(current_setting('corei.tenant_id', true), ''), '00000000-0000-0000-0000-000000000001')::uuid
$$;
