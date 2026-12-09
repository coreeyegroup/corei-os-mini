-- 1.35.0 (DEC-184): what one person may trade inside one organisation, set on their person page.
-- restrictions = {"live_allowed": bool (absent = allowed), "markets": [...] (absent or empty = every market)}.
-- Order value and daily loss limits per person are risk limits at the USER scope (enforced by the risk check).
ALTER TABLE org_memberships ADD COLUMN IF NOT EXISTS restrictions jsonb NOT NULL DEFAULT '{}';
ALTER TABLE org_memberships ADD COLUMN IF NOT EXISTS title text NOT NULL DEFAULT '' CHECK (length(title) <= 80);
