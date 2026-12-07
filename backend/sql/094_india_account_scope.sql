-- 1.26.0 (DEC-175, CR-23): whose accounts COREI may trade through an Indian (SEBI-regulated) broker.
-- A FAMILY relationship joins OWN, FIRM and CLIENT. The firm policy india_account_scope chooses the scope:
--   OWN_ONLY            only the user's own (and the firm's own) accounts trade;
--   OWN_AND_FAMILY      own, firm and family accounts (default: what a retail API user may operate);
--   CLIENTS_REGISTERED  clients too, only with the firm's registration recorded (type and number) and a mandate per account.
-- Checked when an account on an Indian provider is set to TRADING; READ_ONLY monitoring of any account is unaffected.
ALTER TABLE cfg_accounts DROP CONSTRAINT IF EXISTS cfg_accounts_relationship_check;
ALTER TABLE cfg_accounts ADD CONSTRAINT cfg_accounts_relationship_check CHECK (relationship IN ('OWN', 'FAMILY', 'FIRM', 'CLIENT'));
INSERT INTO cfg_policies(key, value, updated_by)
VALUES ('india_account_scope', '{"mode": "OWN_AND_FAMILY", "registration_type": "", "registration_number": ""}'::jsonb, 'system')
ON CONFLICT (key) DO NOTHING;
