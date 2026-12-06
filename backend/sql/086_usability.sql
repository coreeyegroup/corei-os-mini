-- 1.22.0 (DEC-170): usability (UX-01, UX-05). How long a password confirmation lasts in Development mode (minutes;
-- 0 = no confirmation in Development). Production keeps reauth_minutes. Bridge nodes (UX-03): the replaced node is
-- named on the one that took over its machine.
INSERT INTO cfg_policies(key, value, updated_by) VALUES ('reauth_minutes_development', '60'::jsonb, 'system')
ON CONFLICT (key) DO NOTHING;
ALTER TABLE cfg_bridge_nodes ADD COLUMN IF NOT EXISTS replaced_by UUID REFERENCES cfg_bridge_nodes(id) ON DELETE SET NULL;
