-- 1.38.0 (DEC-190): Access & Organisations completed — the owner's 118-item gap list.
-- Why: people, organisations and logins could not be edited or deleted; invitations could not be listed or revoked; no
-- sign-in history, device list, password policy, forgotten-password path, people groups or organisation profile.
-- What:
--   cfg_users      phone, password_changed_at, password_history (last hashes, for the reuse rule), deleted_at; status DELETED
--   cfg_sessions   ip and user agent of each sign-in (the device list on My account)
--   org_tenants    profile (legal name, address, contacts, time zone, language, logo), billing, deleted_at; status DELETED;
--   org_invites    e-mail, name, accounts and access for family links, revoked_at / revoked_by
--   org_password_resets  forgotten-password requests (token hash, expiry, used) and requests waiting for an administrator
--   org_groups, org_group_members  groups of people (desks, teams) to give roles to many people at once
-- Must never: drop or rewrite audit rows; delete a person's or an organisation's trading records (delete = hidden and signed
-- out; the records stay for the retention the law asks for); weaken row-level security.

ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS phone text NOT NULL DEFAULT '' CHECK (length(phone) <= 40);
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS password_changed_at timestamptz;
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS password_history text[] NOT NULL DEFAULT '{}';
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS deleted_at timestamptz;
DO $$ DECLARE c text; BEGIN
  SELECT conname INTO c FROM pg_constraint WHERE conrelid='cfg_users'::regclass AND contype='c' AND pg_get_constraintdef(oid) LIKE '%status%ACTIVE%DISABLED%';
  IF c IS NOT NULL THEN EXECUTE format('ALTER TABLE cfg_users DROP CONSTRAINT %I', c); END IF;
END $$;
ALTER TABLE cfg_users ADD CONSTRAINT cfg_users_status_check CHECK (status IN ('ACTIVE', 'DISABLED', 'DELETED'));

ALTER TABLE cfg_sessions ADD COLUMN IF NOT EXISTS ip text NOT NULL DEFAULT '';
ALTER TABLE cfg_sessions ADD COLUMN IF NOT EXISTS user_agent text NOT NULL DEFAULT '';

ALTER TABLE org_tenants ADD COLUMN IF NOT EXISTS profile jsonb NOT NULL DEFAULT '{}';
ALTER TABLE org_tenants ADD COLUMN IF NOT EXISTS billing jsonb NOT NULL DEFAULT '{}';
ALTER TABLE org_tenants ADD COLUMN IF NOT EXISTS deleted_at timestamptz;
DO $$ DECLARE c text; BEGIN
  FOR c IN SELECT conname FROM pg_constraint WHERE conrelid='org_tenants'::regclass AND contype='c'
             AND pg_get_constraintdef(oid) LIKE '%status%ARCHIVED%' LOOP
    EXECUTE format('ALTER TABLE org_tenants DROP CONSTRAINT %I', c);
  END LOOP;
END $$;
ALTER TABLE org_tenants ADD CONSTRAINT org_tenants_status_check CHECK (status IN ('ACTIVE', 'SUSPENDED', 'ARCHIVED', 'DELETED'));

ALTER TABLE org_invites ADD COLUMN IF NOT EXISTS email text;
ALTER TABLE org_invites ADD COLUMN IF NOT EXISTS invited_name text NOT NULL DEFAULT '';
ALTER TABLE org_invites ADD COLUMN IF NOT EXISTS scope jsonb NOT NULL DEFAULT '{}';
ALTER TABLE org_invites ADD COLUMN IF NOT EXISTS revoked_at timestamptz;
ALTER TABLE org_invites ADD COLUMN IF NOT EXISTS revoked_by text;
ALTER TABLE org_invites ADD COLUMN IF NOT EXISTS sent_at timestamptz;

CREATE TABLE IF NOT EXISTS org_password_resets (
    id           uuid PRIMARY KEY,
    user_id      uuid NOT NULL REFERENCES cfg_users(id),
    token_hash   bytea,                                -- NULL: no e-mail on file, an administrator resets it
    requested_ip text NOT NULL DEFAULT '',
    created_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    used_at      timestamptz,
    handled_by   text
);
CREATE INDEX IF NOT EXISTS org_password_resets_open ON org_password_resets (user_id) WHERE used_at IS NULL;

CREATE TABLE IF NOT EXISTS org_groups (
    id          uuid PRIMARY KEY,
    tenant_id   uuid NOT NULL REFERENCES org_tenants(id),
    name        text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    description text NOT NULL DEFAULT '',
    created_by  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, name)
);
CREATE TABLE IF NOT EXISTS org_group_members (
    group_id      uuid NOT NULL REFERENCES org_groups(id) ON DELETE CASCADE,
    membership_id uuid NOT NULL REFERENCES org_memberships(id),
    tenant_id     uuid NOT NULL REFERENCES org_tenants(id),
    added_by      text NOT NULL,
    added_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (group_id, membership_id)
);
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['org_groups', 'org_group_members'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS corei_tenant ON %I', t);
    EXECUTE format('CREATE POLICY corei_tenant ON %I USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id))', t);
  END LOOP;
END $$;

-- Organisation limits from the plan (O9): accounts, live accounts, broker connections and strategies. Checked by the
-- database itself so no screen or API path can go past them; an empty limit means no limit. Named corei_zz_… so it fires
-- after corei_tenant_fill (PostgreSQL runs BEFORE triggers in name order) and sees the row's organisation.
CREATE OR REPLACE FUNCTION corei_org_limit_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE lim jsonb; n bigint; cap bigint; tid uuid := NEW.tenant_id;
BEGIN
  IF tid IS NULL THEN RETURN NEW; END IF;
  SELECT limits INTO lim FROM org_tenants WHERE id = tid;
  IF lim IS NULL OR lim = '{}'::jsonb THEN RETURN NEW; END IF;
  IF TG_TABLE_NAME = 'cfg_accounts' THEN
    cap := NULLIF(lim->>'max_accounts', '')::bigint;
    IF cap IS NOT NULL AND NEW.status <> 'ARCHIVED' THEN
      SELECT count(*) INTO n FROM cfg_accounts WHERE tenant_id = tid AND status <> 'ARCHIVED' AND id <> NEW.id;
      IF n >= cap THEN RAISE EXCEPTION 'ORG_LIMIT: this organisation''s plan allows % account(s)', cap USING ERRCODE = 'check_violation'; END IF;
    END IF;
    cap := NULLIF(lim->>'max_live_accounts', '')::bigint;
    IF cap IS NOT NULL AND NEW.status = 'ACTIVE' AND EXISTS (SELECT 1 FROM cfg_connections c WHERE c.id = NEW.connection_id AND c.environment = 'LIVE') THEN
      SELECT count(*) INTO n FROM cfg_accounts a JOIN cfg_connections c ON c.id = a.connection_id
        WHERE a.tenant_id = tid AND a.status = 'ACTIVE' AND c.environment = 'LIVE' AND a.id <> NEW.id;
      IF n >= cap THEN RAISE EXCEPTION 'ORG_LIMIT: this organisation''s plan allows % live account(s)', cap USING ERRCODE = 'check_violation'; END IF;
    END IF;
  ELSIF TG_TABLE_NAME = 'cfg_connections' THEN
    cap := NULLIF(lim->>'max_connections', '')::bigint;
    IF cap IS NOT NULL THEN
      SELECT count(*) INTO n FROM cfg_connections WHERE tenant_id = tid AND id <> NEW.id;
      IF n >= cap THEN RAISE EXCEPTION 'ORG_LIMIT: this organisation''s plan allows % broker connection(s)', cap USING ERRCODE = 'check_violation'; END IF;
    END IF;
  ELSIF TG_TABLE_NAME = 'cfg_strategies' THEN
    cap := NULLIF(lim->>'max_strategies', '')::bigint;
    IF cap IS NOT NULL THEN
      SELECT count(*) INTO n FROM cfg_strategies WHERE tenant_id = tid AND id <> NEW.id;
      IF n >= cap THEN RAISE EXCEPTION 'ORG_LIMIT: this organisation''s plan allows % strateg(ies)', cap USING ERRCODE = 'check_violation'; END IF;
    END IF;
  END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS corei_zz_org_limit ON cfg_accounts;
CREATE TRIGGER corei_zz_org_limit BEFORE INSERT OR UPDATE OF status, connection_id, tenant_id ON cfg_accounts FOR EACH ROW EXECUTE FUNCTION corei_org_limit_check();
DROP TRIGGER IF EXISTS corei_zz_org_limit ON cfg_connections;
CREATE TRIGGER corei_zz_org_limit BEFORE INSERT ON cfg_connections FOR EACH ROW EXECUTE FUNCTION corei_org_limit_check();
DROP TRIGGER IF EXISTS corei_zz_org_limit ON cfg_strategies;
CREATE TRIGGER corei_zz_org_limit BEFORE INSERT ON cfg_strategies FOR EACH ROW EXECUTE FUNCTION corei_org_limit_check();
