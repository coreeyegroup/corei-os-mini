-- 105 · Organisations, memberships, role grants and isolation (1.33.0, DEC-182).
-- Why: COREI serves the platform team (developer login), individuals and firms from one installation. Every record belongs
-- to an organisation (tenant); a person acts through a membership and role grants; PostgreSQL row-level security keeps each
-- organisation's rows invisible to the others even if an application filter is missed.
-- Idempotent (all migrations re-run on every deploy). The existing firm becomes the HOME organisation; nothing is removed.
-- Must never: drop or rewrite existing rows; leave a tenant column empty; hide rows from background jobs (no tenant context
-- = system context, which sees every organisation).

CREATE TABLE IF NOT EXISTS org_tenants (
    id            uuid PRIMARY KEY,
    code          text NOT NULL UNIQUE CHECK (code ~ '^[A-Za-z0-9_-]{2,40}$'),
    name          text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    kind          text NOT NULL CHECK (kind IN ('INDIVIDUAL', 'FIRM')),
    status        text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'SUSPENDED', 'ARCHIVED')),
    plan          text NOT NULL DEFAULT 'STANDARD',
    limits        jsonb NOT NULL DEFAULT '{}',
    features      jsonb NOT NULL DEFAULT '{}',
    isolation     text NOT NULL DEFAULT 'POOLED' CHECK (isolation IN ('POOLED', 'SCHEMA', 'DATABASE')),
    jurisdiction  text NOT NULL DEFAULT 'GLOBAL',
    registration  jsonb NOT NULL DEFAULT '{}',
    base_currency text NOT NULL DEFAULT 'USD' CHECK (base_currency ~ '^[A-Z]{3,5}$'),
    settings      jsonb NOT NULL DEFAULT '{}',
    origin        text NOT NULL DEFAULT 'PLATFORM' CHECK (origin IN ('MIGRATION', 'PLATFORM', 'SIGNUP', 'INVITE')),
    created_by    text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    version       integer NOT NULL DEFAULT 1
);
INSERT INTO org_tenants(id, code, name, kind, origin, created_by)
VALUES ('00000000-0000-0000-0000-000000000001', 'HOME', 'Home organisation', 'FIRM', 'MIGRATION', 'migration')
ON CONFLICT (id) DO NOTHING;

-- People who joined an organisation hold their roles as grants; their classic role list may be empty.
ALTER TABLE cfg_users DROP CONSTRAINT IF EXISTS cfg_users_roles_check;
ALTER TABLE cfg_users ADD CONSTRAINT cfg_users_roles_check CHECK (roles <@ ARRAY['ADMIN', 'TRADING_OPS', 'RISK_APPROVER', 'OBSERVER']::text[]);
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS platform_roles text[] NOT NULL DEFAULT '{}';
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS email text;
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS home_tenant_id uuid REFERENCES org_tenants(id);
ALTER TABLE cfg_sessions ADD COLUMN IF NOT EXISTS tenant_id uuid REFERENCES org_tenants(id) ON DELETE SET NULL;
-- The developer login: whoever administered the original firm becomes the platform owner (every access, every control).
UPDATE cfg_users SET platform_roles = ARRAY['PLATFORM_OWNER']
 WHERE 'ADMIN' = ANY(roles) AND platform_roles = '{}' AND NOT EXISTS (SELECT 1 FROM org_tenants WHERE origin <> 'MIGRATION');

CREATE TABLE IF NOT EXISTS org_memberships (
    id          uuid PRIMARY KEY,
    tenant_id   uuid NOT NULL REFERENCES org_tenants(id),
    user_id     uuid NOT NULL REFERENCES cfg_users(id),
    kind        text NOT NULL DEFAULT 'MEMBER' CHECK (kind IN ('OWNER', 'MEMBER', 'DELEGATE')),
    status      text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('INVITED', 'ACTIVE', 'SUSPENDED', 'ENDED')),
    invited_by  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    ended_at    timestamptz,
    UNIQUE (tenant_id, user_id)
);

-- Roles: platform templates (tenant_id NULL) and an organisation's own roles. Permissions are codes from the catalogue.
CREATE TABLE IF NOT EXISTS org_roles (
    id           uuid PRIMARY KEY,
    tenant_id    uuid REFERENCES org_tenants(id),
    code         text NOT NULL CHECK (code ~ '^[A-Z][A-Z0-9_]{1,40}$'),
    name         text NOT NULL,
    description  text NOT NULL DEFAULT '',
    permissions  text[] NOT NULL DEFAULT '{}',
    created_by   text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    version      integer NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS org_roles_code ON org_roles (COALESCE(tenant_id, '00000000-0000-0000-0000-000000000000'), code);

CREATE TABLE IF NOT EXISTS org_grants (
    id            uuid PRIMARY KEY,
    tenant_id     uuid NOT NULL REFERENCES org_tenants(id),
    membership_id uuid NOT NULL REFERENCES org_memberships(id),
    role_code     text NOT NULL,
    scope_kind    text NOT NULL DEFAULT 'TENANT' CHECK (scope_kind IN ('TENANT', 'GROUP', 'ACCOUNT')),
    scope_ids     uuid[] NOT NULL DEFAULT '{}',
    status        text NOT NULL DEFAULT 'PROPOSED' CHECK (status IN ('PROPOSED', 'ACTIVE', 'REJECTED', 'SUSPENDED', 'ENDED')),
    origin        text NOT NULL DEFAULT 'GRANT' CHECK (origin IN ('LEGACY', 'GRANT', 'DELEGATION', 'SIGNUP', 'PLATFORM')),
    starts_at     timestamptz NOT NULL DEFAULT now(),
    ends_at       timestamptz,
    proposed_by   text NOT NULL,
    approved_by   text,
    approved_at   timestamptz,
    reviewed_at   timestamptz,
    reason        text NOT NULL DEFAULT '',
    sod_note      text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    CHECK (ends_at IS NULL OR ends_at > starts_at)
);
CREATE INDEX IF NOT EXISTS org_grants_member ON org_grants (membership_id, status);

-- Separation of duties: role pairs one person may not hold together (BLOCK), may with a warning (WARN), or may when a
-- second person reviews daily (COMPENSATE). tenant_id NULL = the platform's minimum rules, which an organisation cannot relax.
CREATE TABLE IF NOT EXISTS org_sod_rules (
    id          uuid PRIMARY KEY,
    tenant_id   uuid REFERENCES org_tenants(id),
    role_a      text NOT NULL,
    role_b      text NOT NULL,
    mode        text NOT NULL CHECK (mode IN ('BLOCK', 'WARN', 'COMPENSATE')),
    note        text NOT NULL DEFAULT '',
    created_by  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (role_a <> role_b)
);

CREATE TABLE IF NOT EXISTS org_invites (
    id           uuid PRIMARY KEY,
    tenant_id    uuid REFERENCES org_tenants(id),        -- NULL: an invitation to create a new firm
    code_hash    bytea NOT NULL UNIQUE,
    purpose      text NOT NULL CHECK (purpose IN ('JOIN', 'NEW_FIRM', 'NEW_INDIVIDUAL')),
    role_code    text,
    note         text NOT NULL DEFAULT '',
    created_by   text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    used_by      text,
    used_at      timestamptz
);

CREATE TABLE IF NOT EXISTS org_platform_settings (
    key         text PRIMARY KEY,
    value       jsonb NOT NULL,
    updated_by  text NOT NULL DEFAULT 'migration',
    updated_at  timestamptz NOT NULL DEFAULT now(),
    version     integer NOT NULL DEFAULT 1
);
INSERT INTO org_platform_settings(key, value) VALUES
 ('onboarding', '{"owner_family": true, "in_house": true, "invited_firms": true, "public_individuals": false, "public_firms": false, "by_jurisdiction": {}}'),
 ('access_transparency', '{"default": "OPEN", "individual": "NOTIFY", "firm": "NOTIFY", "home": "OPEN"}'),
 ('ceilings', '{"live_trading": {"INDIVIDUAL": true, "FIRM": true}, "self_approval_modes": ["SECOND_PERSON", "COOLING_OFF", "PAPER_ONLY", "DAILY_REVIEW"], "four_eyes_forced_for_firms": false, "max_members": {"INDIVIDUAL": 10, "FIRM": 1000}}'),
 ('catalogue_writes', '{"mode": "PLATFORM_ONLY"}'),
 ('home_admins_are_platform', 'true'),
 ('duty_sets', '{"FULL": ["FIRM_ADMIN", "SECURITY_OFFICER", "PORTFOLIO_MANAGER", "TRADER", "QUANT", "RISK_MANAGER", "COMPLIANCE", "OPERATIONS", "AUDITOR"], "LEAN": ["FIRM_ADMIN", "TRADER", "RISK_MANAGER", "AUDITOR"], "SINGLE_OWNER": ["OWNER"], "INDIVIDUAL": ["OWNER", "FAMILY_VIEWER", "DELEGATE_TRADER"]}'),
 ('access_review_days', '90')
ON CONFLICT (key) DO NOTHING;

CREATE TABLE IF NOT EXISTS org_jurisdictions (
    code        text PRIMARY KEY CHECK (code ~ '^[A-Z]{2,8}$'),
    name        text NOT NULL,
    rules       jsonb NOT NULL DEFAULT '{}',
    notes       text NOT NULL DEFAULT '',
    updated_by  text NOT NULL DEFAULT 'migration',
    updated_at  timestamptz NOT NULL DEFAULT now()
);
-- Rule profiles are data, edited by the platform; these are starting points, not legal advice.
INSERT INTO org_jurisdictions(code, name, rules, notes) VALUES
 ('GLOBAL', 'No specific jurisdiction', '{"static_ip_required": false, "algo_id_required": false, "licensed_modes": []}', 'Default profile.'),
 ('IN', 'India', '{"static_ip_required": true, "algo_id_required": true, "client_categories": ["OWN", "FAMILY", "CLIENT"], "licensed_modes": ["public_individuals", "public_firms"], "registrations": ["RA", "IA", "PMS", "BROKER_ALGO_PROVIDER", "STOCK_BROKER"]}', 'SEBI retail algo framework (Feb 2025) and exchange circulars: static IP per API key, algo IDs; serving others needs a registration.'),
 ('US', 'United States', '{"static_ip_required": false, "algo_id_required": false, "licensed_modes": ["public_individuals", "public_firms"], "registrations": ["RIA", "BROKER_DEALER", "CTA"]}', 'Advising or trading for others may need SEC/CFTC/NFA registration.'),
 ('GB', 'United Kingdom', '{"static_ip_required": false, "algo_id_required": false, "licensed_modes": ["public_individuals", "public_firms"], "registrations": ["FCA"]}', 'Managing or arranging for others needs FCA permission.'),
 ('EU', 'European Union', '{"static_ip_required": false, "algo_id_required": true, "licensed_modes": ["public_individuals", "public_firms"], "registrations": ["MIFID_FIRM", "CASP"]}', 'MiFID II algorithmic trading flags; MiCA for crypto services.'),
 ('SG', 'Singapore', '{"static_ip_required": false, "algo_id_required": false, "licensed_modes": ["public_individuals", "public_firms"], "registrations": ["CMS", "DPT"]}', 'MAS licences for capital markets and digital payment tokens.'),
 ('AE', 'United Arab Emirates', '{"static_ip_required": false, "algo_id_required": false, "licensed_modes": ["public_individuals", "public_firms"], "registrations": ["SCA", "DFSA", "VARA"]}', 'Regulator depends on the zone (onshore, DIFC, ADGM, VARA for virtual assets).')
ON CONFLICT (code) DO NOTHING;

-- Every time a platform person enters an organisation, and every consent, is recorded here (insert-only by design).
CREATE TABLE IF NOT EXISTS org_access_log (
    id         uuid PRIMARY KEY,
    at         timestamptz NOT NULL DEFAULT now(),
    actor      text NOT NULL,
    tenant_id  uuid REFERENCES org_tenants(id),
    action     text NOT NULL,
    mode       text,
    emergency  boolean NOT NULL DEFAULT false,
    reason     text NOT NULL DEFAULT '',
    detail     jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS org_access_log_tenant ON org_access_log (tenant_id, at DESC);

CREATE TABLE IF NOT EXISTS org_consents (
    id            uuid PRIMARY KEY,
    tenant_id     uuid NOT NULL REFERENCES org_tenants(id),
    requested_by  text NOT NULL,
    reason        text NOT NULL,
    minutes       integer NOT NULL DEFAULT 120 CHECK (minutes BETWEEN 5 AND 10080),
    status        text NOT NULL DEFAULT 'REQUESTED' CHECK (status IN ('REQUESTED', 'APPROVED', 'REJECTED')),
    decided_by    text,
    decided_at    timestamptz,
    valid_until   timestamptz,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS org_notices (
    id         uuid PRIMARY KEY,
    tenant_id  uuid NOT NULL REFERENCES org_tenants(id),
    at         timestamptz NOT NULL DEFAULT now(),
    kind       text NOT NULL,
    text       text NOT NULL,
    data       jsonb NOT NULL DEFAULT '{}',
    read_by    text,
    read_at    timestamptz
);

-- Self-approvals allowed by an organisation's policy, kept for the daily review.
CREATE TABLE IF NOT EXISTS org_self_approvals (
    id           uuid PRIMARY KEY,
    tenant_id    uuid NOT NULL REFERENCES org_tenants(id),
    actor        text NOT NULL,
    mode         text NOT NULL,
    subject      text NOT NULL DEFAULT '',
    at           timestamptz NOT NULL DEFAULT now(),
    reviewed_by  text,
    reviewed_at  timestamptz
);

-- Existing people become members of HOME, and their current roles become LEGACY grants (same scope as today).
INSERT INTO org_memberships(id, tenant_id, user_id, kind, invited_by)
SELECT md5('home-member-' || u.id::text)::uuid, '00000000-0000-0000-0000-000000000001', u.id, 'MEMBER', 'migration'
  FROM cfg_users u ON CONFLICT (tenant_id, user_id) DO NOTHING;
UPDATE cfg_users SET home_tenant_id = '00000000-0000-0000-0000-000000000001' WHERE home_tenant_id IS NULL;
INSERT INTO org_grants(id, tenant_id, membership_id, role_code, scope_kind, scope_ids, status, origin, proposed_by, approved_by, approved_at, reason)
SELECT md5('legacy-' || u.id::text || '-' || r)::uuid, '00000000-0000-0000-0000-000000000001', m.id, r,
       CASE WHEN r IN ('TRADING_OPS', 'RISK_APPROVER') AND u.trade_account_scope IS NOT NULL THEN 'ACCOUNT' ELSE 'TENANT' END,
       CASE WHEN r IN ('TRADING_OPS', 'RISK_APPROVER') AND u.trade_account_scope IS NOT NULL THEN u.trade_account_scope ELSE '{}' END,
       'ACTIVE', 'LEGACY', 'migration', 'migration', now(), 'role held before organisations (1.33.0)'
  FROM cfg_users u JOIN org_memberships m ON m.user_id = u.id AND m.tenant_id = '00000000-0000-0000-0000-000000000001',
       unnest(u.roles) AS r
ON CONFLICT (id) DO NOTHING;

-- ---------- isolation: a tenant column, filled from the parent record, guarded by row-level security ----------

CREATE OR REPLACE FUNCTION corei_tenant_visible(t uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT COALESCE(current_setting('corei.tenant_id', true), '') = ''
      OR current_setting('corei.tenant_all', true) = 'on'
      OR t::text = current_setting('corei.tenant_id', true)
$$;

CREATE OR REPLACE FUNCTION corei_tenant_fill() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent_tenant uuid; ctx text;
BEGIN
  IF NEW.tenant_id IS NOT NULL THEN RETURN NEW; END IF;
  IF TG_NARGS = 2 THEN
    EXECUTE format('SELECT tenant_id FROM %I WHERE id = ($1).%I', TG_ARGV[1], TG_ARGV[0]) INTO parent_tenant USING NEW;
  END IF;
  ctx := current_setting('corei.tenant_id', true);
  NEW.tenant_id := COALESCE(parent_tenant, NULLIF(ctx, '')::uuid, '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN NEW;
END $$;

DO $$
DECLARE
  t text; link text; parent text; cols text[];
  -- Shared platform data: instruments, providers, market data, reference data, market intelligence, option chains,
  -- platform bookkeeping and the access model itself. Everything else belongs to one organisation.
  platform text[] := ARRAY['cfg_instruments', 'cfg_providers', 'cfg_fx_rates', 'cfg_users', 'cfg_sessions', 'cfg_user_prefs',
    'cfg_policies', 'cfg_bridge_nodes', 'cfg_latency_checks', 'corei_market_data_assessments', 'corei_paper_runs',
    'fno_contracts', 'fno_events', 'infra_data_edits', 'ops_restore_drills', 'gov_evidence', 'risk_span_params',
    'tr_settings', 'si_monitor_runs', 'risk_monitor_runs', 'schema_migrations', 'cfg_execution_controls'];
  links text[][] := ARRAY[['account_id', 'cfg_accounts'], ['connection_id', 'cfg_connections'], ['deployment_id', 'cfg_deployments'],
    ['strategy_id', 'cfg_strategies'], ['strategy_version_id', 'cfg_strategy_versions'], ['order_id', 'oms_orders'],
    ['workspace_id', 'ws_workspaces']];
  i int;
BEGIN
  FOR t IN SELECT table_name FROM information_schema.tables
            WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'
              AND table_name NOT LIKE 'org\_%' AND table_name NOT LIKE 'md\_%' AND table_name NOT LIKE 'ref\_%'
              AND table_name NOT LIKE 'intel\_%' AND table_name NOT LIKE 'oc\_%'
              AND NOT (table_name = ANY(platform))
  LOOP
    -- A constant default fills existing rows without rewriting them and without firing row triggers (insert-only
    -- tables such as the audit log and order events refuse UPDATE); the default is then dropped so the fill trigger
    -- decides for new rows.
    EXECUTE format('ALTER TABLE %I ADD COLUMN IF NOT EXISTS tenant_id uuid NOT NULL DEFAULT %L', t, '00000000-0000-0000-0000-000000000001');
    EXECUTE format('ALTER TABLE %I ALTER COLUMN tenant_id DROP DEFAULT', t);
    EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I (tenant_id)', left(t, 50) || '_tenant', t);
    link := NULL; parent := NULL;
    SELECT array_agg(column_name::text) INTO cols FROM information_schema.columns
     WHERE table_schema = current_schema() AND table_name = t AND udt_name = 'uuid';
    FOR i IN 1 .. array_length(links, 1) LOOP
      IF links[i][1] = ANY(cols) AND links[i][2] <> t THEN link := links[i][1]; parent := links[i][2]; EXIT; END IF;
    END LOOP;
    EXECUTE format('DROP TRIGGER IF EXISTS corei_tenant_fill ON %I', t);
    IF link IS NULL THEN
      EXECUTE format('CREATE TRIGGER corei_tenant_fill BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION corei_tenant_fill()', t);
    ELSE
      EXECUTE format('CREATE TRIGGER corei_tenant_fill BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION corei_tenant_fill(%L, %L)', t, link, parent);
    END IF;
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS corei_tenant ON %I', t);
    EXECUTE format('CREATE POLICY corei_tenant ON %I USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id))', t);
  END LOOP;
END $$;

-- The platform's environment switches (orders on/off per environment) are shared by every organisation.
ALTER TABLE cfg_execution_controls DISABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS corei_tenant ON cfg_execution_controls;
DROP TRIGGER IF EXISTS corei_tenant_fill ON cfg_execution_controls;

-- The platform access log is insert-only for everyone, the platform owner included.
CREATE OR REPLACE FUNCTION org_access_log_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'org_access_log is insert-only'; END $$;
DROP TRIGGER IF EXISTS org_access_log_immutable ON org_access_log;
CREATE TRIGGER org_access_log_immutable BEFORE UPDATE OR DELETE ON org_access_log FOR EACH ROW EXECUTE FUNCTION org_access_log_immutable();
