-- 1.43.0 (DEC-204): notifications to each person (their own Telegram and e-mail), codes for recovery and step-up, and the
-- platform's sign-in floor.
-- Why: alert channels belonged to the organisation only (a bot token and chat id typed by hand); nothing reached a person
-- about their own accounts, nothing was verified, and an organisation could switch two-factor off for everyone.
-- What:
--   ntf_providers          the platform's delivery providers (one COREI Telegram bot; the e-mail service), secrets encrypted
--   ntf_contacts           a person's verified Telegram chat or extra e-mail address
--   ntf_link_codes         one-time codes: Telegram connect links and e-mail verification (hashed)
--   ntf_prefs              a person's choices (categories × channels, accounts, quiet hours)
--   ntf_deliveries         one row per person × channel (IN_APP is the bell inbox), with retries and receipts
--   auth_codes             recovery and step-up codes sent by e-mail or Telegram (hashed, single use, short-lived)
--   auth_recovery_requests a lost-authenticator request, approved at once by an owner or the developer
--   policy auth_policy     the platform's floor: two-factor for everyone, developer logins always, grace days, codes
-- Must never: store a code or a token in readable form; let a person see another person's contacts or deliveries.

CREATE TABLE IF NOT EXISTS ntf_providers (
    kind TEXT PRIMARY KEY CHECK (kind IN ('TELEGRAM', 'EMAIL')),
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    settings JSONB NOT NULL DEFAULT '{}'::jsonb,
    secret BYTEA,
    updated_by TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ntf_contacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES cfg_users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('TELEGRAM', 'EMAIL')),
    address TEXT NOT NULL CHECK (length(address) BETWEEN 1 AND 320),
    label TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'DISCONNECTED')),
    verified_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, kind, address)
);
CREATE INDEX IF NOT EXISTS ntf_contacts_user ON ntf_contacts (user_id);

CREATE TABLE IF NOT EXISTS ntf_link_codes (
    code_hash TEXT PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES cfg_users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('TELEGRAM', 'EMAIL')),
    address TEXT,
    expires_at TIMESTAMPTZ NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ntf_prefs (
    user_id UUID PRIMARY KEY REFERENCES cfg_users(id) ON DELETE CASCADE,
    prefs JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ntf_deliveries (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES cfg_users(id) ON DELETE CASCADE,
    tenant_id UUID REFERENCES org_tenants(id),
    event TEXT NOT NULL,
    category TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'CRITICAL')),
    title TEXT NOT NULL CHECK (length(title) <= 200),
    body TEXT NOT NULL CHECK (length(body) <= 4000),
    refs JSONB,
    channel TEXT NOT NULL CHECK (channel IN ('IN_APP', 'TELEGRAM', 'EMAIL')),
    contact_id UUID REFERENCES ntf_contacts(id) ON DELETE SET NULL,
    address TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'SENT', 'FAILED', 'SUPPRESSED')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    not_before TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_at TIMESTAMPTZ,
    read_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ntf_deliveries_pending ON ntf_deliveries (status, id) WHERE status = 'PENDING';
CREATE INDEX IF NOT EXISTS ntf_deliveries_inbox ON ntf_deliveries (user_id, id DESC) WHERE channel = 'IN_APP';

CREATE TABLE IF NOT EXISTS auth_codes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES cfg_users(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK (purpose IN ('STEP_UP', 'RECOVERY')),
    channel TEXT NOT NULL CHECK (channel IN ('TELEGRAM', 'EMAIL')),
    code_hash TEXT NOT NULL,
    session_hash TEXT,
    expires_at TIMESTAMPTZ NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS auth_codes_user ON auth_codes (user_id, purpose, created_at DESC);

CREATE TABLE IF NOT EXISTS auth_recovery_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES cfg_users(id) ON DELETE CASCADE,
    tenant_id UUID REFERENCES org_tenants(id),
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED')),
    channels TEXT[] NOT NULL DEFAULT '{}',
    ip TEXT,
    decided_by TEXT,
    reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS auth_recovery_pending ON auth_recovery_requests (status, created_at DESC);

-- The platform's sign-in floor (owner's decision 16 Dec 2026): everyone uses the authenticator; developer logins always.
INSERT INTO cfg_policies(key, value) VALUES ('auth_policy',
  '{"mfa_floor": "ALL", "platform_always": true, "grace_days": 0, "stepup_channel_codes": true, "recovery_all_channels": true, "code_minutes": 5, "email_code_minutes": 10}'::jsonb)
ON CONFLICT (key) DO NOTHING;
