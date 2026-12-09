-- 1.35.1 (DEC-185): the platform owner owns the home organisation.
-- Why: 1.33.0 moved the original users into the home organisation with the four classic roles only, so the home
-- organisation showed no owner and the developer's own page listed four "classic" roles instead of Owner.
-- What: every active home member who holds PLATFORM_OWNER and has no active Owner grant there gets one (approved by
-- the migration, audited) and becomes an OWNER member. The classic roles stay as they were.
-- Must never: remove or change an existing grant; give Owner to anyone without PLATFORM_OWNER; run twice (idempotent).

WITH owners AS (
    SELECT m.id AS membership_id, u.username
      FROM org_memberships m JOIN cfg_users u ON u.id = m.user_id
     WHERE m.tenant_id = '00000000-0000-0000-0000-000000000001' AND m.status = 'ACTIVE'
       AND 'PLATFORM_OWNER' = ANY(u.platform_roles)
       AND NOT EXISTS (SELECT 1 FROM org_grants g WHERE g.membership_id = m.id AND g.role_code = 'OWNER' AND g.status = 'ACTIVE')
), granted AS (
    INSERT INTO org_grants(id, tenant_id, membership_id, role_code, scope_kind, scope_ids, status, origin, proposed_by, approved_by, approved_at, reason)
    SELECT md5('home-owner-' || o.membership_id::text)::uuid, '00000000-0000-0000-0000-000000000001', o.membership_id, 'OWNER', 'TENANT', '{}',
           'ACTIVE', 'PLATFORM', 'migration', 'migration', now(), 'the platform owner owns the home organisation (1.35.1)'
      FROM owners o
    ON CONFLICT (id) DO NOTHING
    RETURNING id, membership_id
)
INSERT INTO cfg_audit_log(actor, action, entity, entity_id, after_state, reason, tenant_id)
SELECT 'migration', 'APPROVE', 'org_grant', g.id::text, jsonb_build_object('role_code', 'OWNER', 'membership_id', g.membership_id, 'scope', 'TENANT'),
       'the platform owner owns the home organisation (1.35.1)', '00000000-0000-0000-0000-000000000001'
  FROM granted g;

UPDATE org_memberships m SET kind = 'OWNER'
 WHERE m.tenant_id = '00000000-0000-0000-0000-000000000001' AND m.kind = 'MEMBER' AND m.status = 'ACTIVE'
   AND EXISTS (SELECT 1 FROM org_grants g WHERE g.membership_id = m.id AND g.role_code = 'OWNER' AND g.status = 'ACTIVE' AND g.origin = 'PLATFORM'
                AND g.reason = 'the platform owner owns the home organisation (1.35.1)');
