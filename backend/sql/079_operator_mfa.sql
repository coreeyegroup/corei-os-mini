-- 1.13.0 (DEC-158): operator two-factor sign-in (S-8.3) and the compromised-password check.
--
-- cfg_users.mfa_secret: the authenticator (TOTP) secret, AES-GCM encrypted with the credential key, bound to the user
--   id; mfa_pending: a secret being set up (not yet confirmed); mfa_enabled_at: when it was confirmed; mfa_last_step:
--   the last 30-second step accepted (a code works once); mfa_recovery: SHA-256 hashes of unused recovery codes.
-- Policies (both start OFF so deploying changes nothing): mfa_required_privileged — ADMIN, TRADING_OPS and
--   RISK_APPROVER must set up two-factor sign-in before anything else; password_breach_check — refuse new passwords
--   found in known breaches (k-anonymity range lookup: only 5 characters of the password's SHA-1 leave the server).
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS mfa_secret BYTEA;
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS mfa_pending BYTEA;
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS mfa_enabled_at TIMESTAMPTZ;
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS mfa_last_step BIGINT;
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS mfa_recovery TEXT[] NOT NULL DEFAULT '{}';

INSERT INTO cfg_policies (key, value, updated_by) VALUES
    ('mfa_required_privileged', 'false'::jsonb, 'system'),
    ('password_breach_check', 'false'::jsonb, 'system')
ON CONFLICT (key) DO NOTHING;
