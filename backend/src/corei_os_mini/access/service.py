"""Organisations, memberships, role grants, delegations, settings and platform access (1.33.0, DEC-182).

Why it exists: one installation serves the developer (platform), individuals and firms. A person acts through a
membership in an organisation and the role grants it holds; the developer login has every access and control, and each
use of it is recorded and shown to the organisation it touched.
Purpose: resolve (permissions and classic roles for a person in an organisation); organisations; members; roles; grants
with approval, separation of duties and end dates; access reviews; delegations (family, delegate trader, advisor);
organisation settings (self-approval, duty set, MFA, sessions, IP allow-list, jurisdiction, registration, transparency);
platform settings, jurisdictions, platform roles, the access log, consents, notices, invitations and sign-up;
self-approval records; the trading-account check for orders; the mirror of classic roles in the home organisation.
Must never: let anyone approve their own grant or a grant they proposed; grant a platform permission inside an
organisation; let an organisation loosen a platform ceiling; enter an organisation without a log row; hide or edit an
access-log row; let a delegate reach an account the owner did not name; create an organisation through sign-up when that
onboarding mode is off (for the person's jurisdiction).
Dependencies: config_store, operator_auth (passwords), access.catalogue, access.context.
Consumers: access_api, operator_auth (session), platform_mode (self-approval), trading.common (order accounts).
Architectural position: access layer, above every module.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import config_store as store
from . import catalogue as cat
from . import security as _security
from .context import HOME

ACTIVE_GRANT = "g.status='ACTIVE' AND g.starts_at <= now() AND (g.ends_at IS NULL OR g.ends_at > now())"


def _now():
    return datetime.now(timezone.utc)


# ---------- resolution ----------

def role_perms(db, tenant_id, code: str) -> frozenset[str]:
    if code in cat.TEMPLATES:   # 1.38.0: an organisation may adjust a built-in role (its own row with the same code)
        o = db.execute('SELECT permissions FROM org_roles WHERE code=%s AND tenant_id=%s', (code, str(tenant_id))).fetchone() if code != 'OWNER' else None
        return frozenset(p for p in o['permissions'] if p in cat.TENANT_PERMS) if o else frozenset(cat.TEMPLATES[code]['permissions'])
    r = db.execute('SELECT permissions FROM org_roles WHERE code=%s AND (tenant_id=%s OR tenant_id IS NULL) ORDER BY tenant_id NULLS LAST LIMIT 1',
                   (code, str(tenant_id))).fetchone()
    return frozenset(p for p in (r['permissions'] if r else []) if p in cat.TENANT_PERMS)


CLASSIC_CODES = frozenset(('ADMIN', 'TRADING_OPS', 'RISK_APPROVER', 'OBSERVER'))


def resolve(db, user: dict, tenant_id) -> dict:
    """What a person may do in one organisation: permissions, classic roles, grants, and whether they are a member
    or acting through a platform role."""
    tenant_id = str(tenant_id or HOME)
    t = db.execute('SELECT * FROM org_tenants WHERE id=%s', (tenant_id,)).fetchone()
    m = db.execute('SELECT * FROM org_memberships WHERE tenant_id=%s AND user_id=%s', (tenant_id, str(user['id']))).fetchone()
    grants = []
    if m and m['status'] == 'ACTIVE':
        grants = [dict(r) for r in db.execute(f'SELECT g.* FROM org_grants g WHERE g.membership_id=%s AND {ACTIVE_GRANT}', (m['id'],)).fetchall()]
    perms: set[str] = set()
    fine: set[str] = set()        # 1.34.0: permissions from duty roles (not the four classic roles): checked per endpoint
    classic_grants: set[str] = set()
    for g in grants:
        rp = role_perms(db, tenant_id, g['role_code'])
        perms |= rp
        if g['role_code'] in CLASSIC_CODES:
            classic_grants.add(g['role_code'])
        else:
            fine |= rp
    classic = set(user.get('roles') or []) if tenant_id == str(HOME) else set()
    for r in classic:
        perms |= cat.TEMPLATES.get(r, {}).get('permissions', frozenset())
    platform_roles = list(user.get('platform_roles') or [])
    via_platform = False
    for pr in platform_roles:
        inside = cat.PLATFORM_ROLES.get(pr, {}).get('inside')
        if inside:
            if not (m and m['status'] == 'ACTIVE'):
                via_platform = True
            perms |= cat.TEMPLATES[inside]['permissions']
            fine |= cat.TEMPLATES[inside]['permissions']
    active = t is None or t['status'] == 'ACTIVE'
    if not active and not platform_roles:
        read = {'org.view', 'account.view', 'portfolio.view', 'audit.view'}   # suspended: read only
        perms &= read
        fine &= read
    perms |= cat.platform_perms(platform_roles)
    legacy = cat.legacy_of(perms) | (classic if active else set())
    classic_all = classic | classic_grants
    classic_roles = classic_all if active or platform_roles else ({'OBSERVER'} if classic_all else set())
    return {'tenant': dict(t) if t else None, 'membership': dict(m) if m else None, 'grants': grants, 'permissions': frozenset(perms),
            'legacy': frozenset(legacy), 'platform_roles': platform_roles, 'via_platform': via_platform,
            'fine': frozenset(fine), 'classic_roles': frozenset(classic_roles),
            'member': bool(m and m['status'] == 'ACTIVE') or (tenant_id == str(HOME) and bool(classic))}


def scope_accounts(db, tenant_id, grants: list[dict], permission: str) -> set[str] | None:
    """Accounts a set of grants covers for a permission: None = every account in the organisation."""
    accounts: set[str] = set()
    hit = False
    for g in grants:
        if permission not in role_perms(db, tenant_id, g['role_code']):
            continue
        hit = True
        if g['scope_kind'] == 'TENANT':
            return None
        if g['scope_kind'] == 'ACCOUNT':
            accounts |= {str(x) for x in g['scope_ids']}
        else:
            rows = db.execute('SELECT account_id FROM cfg_account_group_members WHERE group_id = ANY(%s)', ([str(x) for x in g['scope_ids']],)).fetchall()
            accounts |= {str(r['account_id']) for r in rows}
    return accounts if hit else set()


def _user(db, username: str | None = None, user_id=None) -> dict | None:
    if username:
        r = db.execute('SELECT * FROM cfg_users WHERE username=%s', (username.lower(),)).fetchone()
    else:
        r = db.execute('SELECT * FROM cfg_users WHERE id=%s', (str(user_id),)).fetchone()
    return dict(r) if r else None


def can_trade_account(db, actor: str, account_id) -> bool | None:
    """Orders: None = not a person (system actor) or not governed by grants; True/False otherwise."""
    u = _user(db, actor)
    if not u:
        return None
    if 'PLATFORM_OWNER' in (u.get('platform_roles') or []) or 'PLATFORM_OPERATIONS' in (u.get('platform_roles') or []):
        return True
    acc = db.execute('SELECT tenant_id FROM cfg_accounts WHERE id=%s', (str(account_id),)).fetchone()
    tenant = str(acc['tenant_id']) if acc else str(HOME)
    if tenant == str(HOME) and u.get('roles'):
        return None   # the classic rule (trade_account_scope) decides, exactly as before
    r = resolve(db, u, tenant)
    cover = scope_accounts(db, tenant, r['grants'], 'trading.order.place')
    return cover is None or str(account_id) in cover


# ---------- organisations ----------

def _setting(db, key: str, default=None):
    r = db.execute('SELECT value FROM org_platform_settings WHERE key=%s', (key,)).fetchone()
    return r['value'] if r else default


def tenant_settings(t: dict) -> dict:
    s = dict(t.get('settings') or {})
    return {'self_approval': {'mode': 'SECOND_PERSON', 'cooling_off_minutes': 15} | (s.get('self_approval') or {}),
            'grant_approval': s.get('grant_approval', 'SECOND_PERSON'), 'duty_set': s.get('duty_set', 'FULL' if t['kind'] == 'FIRM' else 'INDIVIDUAL'),
            'mfa_required': s.get('mfa_required', t['kind'] == 'FIRM'), 'session_minutes': s.get('session_minutes', 720),
            'ip_allow': s.get('ip_allow', []), 'transparency': s.get('transparency'), 'review_days': s.get('review_days'),
            'family': bool(s.get('family')), 'review_campaign': s.get('review_campaign'),
            'orders_paused': {'DEMO': bool((s.get('orders_paused') or {}).get('DEMO')), 'LIVE': bool((s.get('orders_paused') or {}).get('LIVE'))},
            'advanced_screens': bool(s.get('advanced_screens', (t or {}).get('kind') == 'FIRM')),
            'oc_sources': [str(x) for x in (s.get('oc_sources') or [])],
            **{k: v for k, v in _security.policy(t).items() if k != 'ip_allow'}}


def create_tenant(db, actor: str, *, code: str, name: str, kind: str, jurisdiction: str = 'GLOBAL', base_currency: str = 'USD',
                  origin: str = 'PLATFORM', owner_user_id=None, duty_set: str | None = None, registration: dict | None = None) -> dict:
    if not db.execute('SELECT 1 FROM org_jurisdictions WHERE code=%s', (jurisdiction,)).fetchone():
        raise HTTPException(422, f'Unknown jurisdiction {jurisdiction}: add it under Platform › Jurisdictions.')
    tid = uuid4()
    settings = {'duty_set': duty_set or ('FULL' if kind == 'FIRM' else 'INDIVIDUAL')}
    row = db.execute("""INSERT INTO org_tenants(id, code, name, kind, jurisdiction, base_currency, origin, created_by, settings, registration)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                     (tid, code, name, kind, jurisdiction, base_currency, origin, actor, Jsonb(settings), Jsonb(registration or {}))).fetchone()
    store.audit(db, actor, 'CREATE', 'organisation', tid, None, store.clean(dict(row)), f'{kind.lower()} organisation')
    if kind == 'FIRM':   # starting separation-of-duty rules; the firm edits them
        for a, b, note in (('TRADER', 'RISK_MANAGER', 'trader and risk on the same scope'), ('FIRM_ADMIN', 'AUDITOR', 'admin audits own work')):
            db.execute('INSERT INTO org_sod_rules(id, tenant_id, role_a, role_b, mode, note, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s)',
                       (uuid4(), tid, a, b, 'WARN', note, actor))
    if owner_user_id:
        m = add_membership(db, actor, tid, owner_user_id, 'OWNER')
        db.execute("""INSERT INTO org_grants(id, tenant_id, membership_id, role_code, status, origin, proposed_by, approved_by, approved_at, reason)
                      VALUES (%s,%s,%s,'OWNER','ACTIVE',%s,%s,%s,now(),'organisation owner')""",
                   (uuid4(), tid, m['id'], 'SIGNUP' if origin == 'SIGNUP' else 'PLATFORM', actor, actor))
    return store.clean(dict(row))


def update_tenant(actor: str, tenant_id: UUID, changes: dict, reason: str) -> dict:
    allowed = {'name', 'status', 'plan', 'limits', 'features', 'isolation', 'jurisdiction', 'registration', 'base_currency', 'code', 'kind', 'billing',
               'profile'}
    with store.transaction('update') as db:
        before = db.execute('SELECT * FROM org_tenants WHERE id=%s FOR UPDATE', (str(tenant_id),)).fetchone()
        if not before:
            raise HTTPException(404, 'Organisation not found.')
        if str(tenant_id) == str(HOME) and changes.get('status') not in (None, 'ACTIVE'):
            raise HTTPException(409, 'The home organisation cannot be suspended or archived.')
        if changes.get('code') and changes['code'] != before['code'] and db.execute('SELECT 1 FROM org_tenants WHERE code=%s', (changes['code'],)).fetchone():
            raise HTTPException(409, f"The code {changes['code']} is taken.")
        if changes.get('kind') == 'FAMILY':   # a family is an individual organisation with the family flag
            changes = changes | {'kind': 'INDIVIDUAL'}
            db.execute("UPDATE org_tenants SET settings = settings || '{\"family\": true}' WHERE id=%s", (str(tenant_id),))
        elif changes.get('kind') in ('FIRM', 'INDIVIDUAL'):
            db.execute("UPDATE org_tenants SET settings = settings - 'family' WHERE id=%s", (str(tenant_id),))
        if changes.get('status') == 'DELETED':
            raise HTTPException(409, 'Delete an organisation with Delete (it ends memberships and logins), not by status.')
        if changes.get('isolation') not in (None, before['isolation']):   # 1.34.0: only the move procedure changes the tier
            raise HTTPException(409, 'Move the organisation with Platform › Organisations › Isolation tier (pause, copy, verify, switch); '
                                     'the tier is not edited directly.')
        sets, args = [], []
        for k, v in changes.items():
            if k in allowed and v is not None:
                sets.append(f'{k}=%s')
                args.append(Jsonb(v) if isinstance(v, (dict, list)) else v)
        if not sets:
            return store.clean(dict(before))
        after = db.execute(f"UPDATE org_tenants SET {', '.join(sets)}, version=version+1, updated_at=now() WHERE id=%s RETURNING *",
                           (*args, str(tenant_id))).fetchone()
        store.audit(db, actor, 'UPDATE', 'organisation', tenant_id, store.clean(dict(before)), store.clean(dict(after)), reason)
        return store.clean(dict(after))


def list_tenants(db) -> list[dict]:
    return [store.clean(dict(r)) for r in db.execute("""SELECT t.*, (SELECT count(*) FROM org_memberships m WHERE m.tenant_id=t.id AND m.status='ACTIVE') AS members,
                                                               (SELECT count(*) FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                                                                  WHERE a.tenant_id=t.id AND c.environment='LIVE' AND a.status='ACTIVE') AS live_accounts,
                                                               (SELECT count(*) FROM cfg_accounts a WHERE a.tenant_id=t.id AND a.status<>'ARCHIVED') AS accounts,
                                                               (SELECT max(u.last_login_at) FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id
                                                                  WHERE m.tenant_id=t.id) AS last_activity,
                                                               COALESCE((t.settings->>'family')::boolean, false) AS family,
                                                               (SELECT string_agg(DISTINCT u.username, ', ') FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id
                                                                  JOIN cfg_users u ON u.id=m.user_id WHERE m.tenant_id=t.id AND g.role_code='OWNER'
                                                                   AND g.status='ACTIVE') AS owners
                                                        FROM org_tenants t ORDER BY t.code""").fetchall()]


# ---------- members ----------

def add_membership(db, actor: str, tenant_id, user_id, kind: str = 'MEMBER') -> dict:
    r = db.execute("""INSERT INTO org_memberships(id, tenant_id, user_id, kind, status, invited_by) VALUES (%s,%s,%s,%s,'ACTIVE',%s)
                      ON CONFLICT (tenant_id, user_id) DO UPDATE SET status='ACTIVE', ended_at=NULL RETURNING *""",
                   (uuid4(), str(tenant_id), str(user_id), kind, actor)).fetchone()
    store.audit(db, actor, 'ADD_MEMBER', 'membership', r['id'], None, store.clean(dict(r)), '')
    limit = (_setting(db, 'ceilings', {}) or {}).get('max_members', {})
    t = db.execute('SELECT kind FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone()
    n = db.execute("SELECT count(*) AS n FROM org_memberships WHERE tenant_id=%s AND status='ACTIVE'", (str(tenant_id),)).fetchone()['n']
    own = (db.execute('SELECT limits FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone() or {}).get('limits') or {}
    if own.get('max_people') and n > int(own['max_people']) and str(tenant_id) != str(HOME):   # 1.38.0: the organisation's own plan limit
        raise HTTPException(409, f"This organisation's plan allows {own['max_people']} people (Platform › Organisations › Plan & limits).")
    if t and limit.get(t['kind']) and n > int(limit[t['kind']]) and str(tenant_id) != str(HOME):
        raise HTTPException(409, f"This organisation already has the most members its kind allows ({limit[t['kind']]}; Platform › Settings › ceilings).")
    return dict(r)


def list_members(db, tenant_id) -> list[dict]:
    rows = db.execute("""SELECT m.*, u.username, u.display_name, u.email, u.status AS user_status, u.mfa_enabled_at IS NOT NULL AS mfa, u.last_login_at,
                                COALESCE((SELECT json_agg(json_build_object('id', g.id, 'role_code', g.role_code, 'status', g.status, 'scope_kind', g.scope_kind,
                                          'scope_ids', g.scope_ids, 'ends_at', g.ends_at, 'origin', g.origin, 'approved_by', g.approved_by, 'proposed_by', g.proposed_by)
                                          ORDER BY g.created_at) FROM org_grants g WHERE g.membership_id=m.id AND g.status IN ('PROPOSED','ACTIVE','SUSPENDED')), '[]') AS grants
                           FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id WHERE m.tenant_id=%s ORDER BY u.username""", (str(tenant_id),)).fetchall()
    return [store.clean(dict(r)) for r in rows]


def add_member(actor: str, tenant_id, *, username: str, display_name: str | None, password: str | None, email: str | None,
               role_code: str | None, kind: str = 'MEMBER') -> dict:
    from .. import operator_auth as oa
    with store.transaction('write') as db:
        u = _user(db, username)
        if not u:
            if not password:
                raise HTTPException(404, f'No user {username}: give a temporary password to create one.')
            oa.password_rules(password, username)
            row = db.execute("""INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password, email, home_tenant_id)
                                VALUES (%s,%s,%s,%s,'{}',true,%s,%s) RETURNING *""",
                             (uuid4(), username.lower(), display_name or username, oa.hash_password(password), email, str(tenant_id))).fetchone()
            u = dict(row)
            store.audit(db, actor, 'CREATE', 'user', u['id'], None, oa._public(u), 'added to an organisation')
        m = add_membership(db, actor, tenant_id, u['id'], kind)
        if role_code:
            g = _propose(db, actor, tenant_id, m['id'], role_code, 'TENANT', [], None, 'role on joining')
            t = db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone()
            if t and tenant_settings(dict(t))['grant_approval'] == 'DIRECT':   # 1.35.0: same rule as any other grant
                _activate(db, actor, g, direct=True)
        return {'membership': store.clean(m), 'user': {'id': str(u['id']), 'username': u['username']}}


def set_member_status(actor: str, tenant_id, membership_id: UUID, status: str, reason: str) -> dict:
    with store.transaction('update') as db:
        before = db.execute('SELECT * FROM org_memberships WHERE id=%s AND tenant_id=%s FOR UPDATE', (str(membership_id), str(tenant_id))).fetchone()
        if not before:
            raise HTTPException(404, 'Member not found.')
        if before['kind'] == 'OWNER' and status != 'ACTIVE':
            owners = db.execute("SELECT count(*) AS n FROM org_memberships WHERE tenant_id=%s AND kind='OWNER' AND status='ACTIVE'", (str(tenant_id),)).fetchone()['n']
            if owners <= 1:
                raise HTTPException(409, 'The last owner cannot be suspended or removed: add another owner first.')
        after = db.execute('UPDATE org_memberships SET status=%s, ended_at=CASE WHEN %s=\'ENDED\' THEN now() END WHERE id=%s RETURNING *',
                           (status, status, str(membership_id))).fetchone()
        if status == 'ENDED':
            db.execute("UPDATE org_grants SET status='ENDED', updated_at=now() WHERE membership_id=%s AND status IN ('PROPOSED','ACTIVE','SUSPENDED')", (str(membership_id),))
            db.execute('DELETE FROM cfg_sessions WHERE user_id=%s AND tenant_id=%s', (before['user_id'], str(tenant_id)))
        store.audit(db, actor, status, 'membership', membership_id, store.clean(dict(before)), store.clean(dict(after)), reason)
        return store.clean(dict(after))


# ---------- roles ----------

def list_roles(db, tenant_id) -> list[dict]:
    rows = [store.clean(dict(r)) for r in db.execute('SELECT * FROM org_roles WHERE tenant_id=%s OR tenant_id IS NULL ORDER BY code', (str(tenant_id),)).fetchall()]
    over = {r['code']: r for r in rows if r['code'] in cat.TEMPLATES and r.get('tenant_id')}
    custom = [r for r in rows if r['code'] not in cat.TEMPLATES]
    held, names = {}, {}
    for r in db.execute("""SELECT g.role_code, u.username, m.id AS membership_id FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id
                            JOIN cfg_users u ON u.id=m.user_id WHERE g.tenant_id=%s AND g.status='ACTIVE' ORDER BY u.username""", (str(tenant_id),)).fetchall():
        people = names.setdefault(r['role_code'], {})
        people[str(r['membership_id'])] = r['username']
    for code, people in names.items():
        held[code] = len(people)
    holders = {c: [{'membership_id': k, 'username': v} for k, v in p.items()] for c, p in names.items()}
    out = []
    for c, t in cat.TEMPLATES.items():
        o = over.get(c)
        out.append({'code': c, 'name': (o or {}).get('name') or t['name'], 'kind': t['kind'], 'description': (o or {}).get('description') or t['description'],
                    'permissions': sorted(o['permissions'] if o else t['permissions']), 'template': True, 'overridden': bool(o),
                    'version': (o or {}).get('version'), 'default_name': t['name'], 'default_permissions': sorted(t['permissions']),
                    'holders': held.get(c, 0), 'holder_names': holders.get(c, []), **cat.ROLE_TEXT.get(c, {}),
                    **({'summary': o['description']} if o and o.get('description') else {})})
    return out + [r | {'template': False, 'overridden': False, 'holders': held.get(r['code'], 0), 'holder_names': holders.get(r['code'], []),
                       'summary': r.get('description') or ''} for r in custom]


def save_role(actor: str, tenant_id, code: str, name: str, description: str, permissions: list[str], version: int | None) -> dict:
    if code == 'OWNER':
        raise HTTPException(409, 'The Owner role always holds every permission: it cannot be changed.')
    bad = [p for p in permissions if p not in cat.TENANT_PERMS]
    if bad:
        raise HTTPException(422, 'Not an organisation permission: ' + ', '.join(bad))
    with store.transaction('write') as db:
        before = db.execute('SELECT * FROM org_roles WHERE tenant_id=%s AND code=%s FOR UPDATE', (str(tenant_id), code)).fetchone()
        if before and version is not None and before['version'] != version:
            raise HTTPException(409, 'This role changed since you opened it: reload.')
        if before:
            after = db.execute('UPDATE org_roles SET name=%s, description=%s, permissions=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *',
                               (name, description, sorted(set(permissions)), before['id'])).fetchone()
        else:
            after = db.execute('INSERT INTO org_roles(id, tenant_id, code, name, description, permissions, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *',
                               (uuid4(), str(tenant_id), code, name, description, sorted(set(permissions)), actor)).fetchone()
        store.audit(db, actor, 'UPDATE' if before else 'CREATE', 'role', after['id'], store.clean(dict(before)) if before else None, store.clean(dict(after)), '')
        return store.clean(dict(after))


def delete_role(actor: str, tenant_id, code: str) -> None:
    with store.transaction('delete') as db:
        if code not in cat.TEMPLATES and db.execute("SELECT 1 FROM org_grants WHERE tenant_id=%s AND role_code=%s AND status IN ('PROPOSED','ACTIVE','SUSPENDED')",
                                                    (str(tenant_id), code)).fetchone():
            raise HTTPException(409, 'People hold this role: end their grants first.')
        r = db.execute('DELETE FROM org_roles WHERE tenant_id=%s AND code=%s RETURNING *', (str(tenant_id), code)).fetchone()   # built-in: back to default
        if not r:
            raise HTTPException(404, 'Custom role not found.')
        store.audit(db, actor, 'DELETE', 'role', r['id'], store.clean(dict(r)), None, '')


def _known_role(db, tenant_id, code: str) -> bool:
    return code in cat.TEMPLATES or bool(db.execute('SELECT 1 FROM org_roles WHERE code=%s AND (tenant_id=%s OR tenant_id IS NULL)', (code, str(tenant_id))).fetchone())


# ---------- grants and separation of duties ----------

def _sod(db, tenant_id, membership_id, role_code: str, exclude=None) -> tuple[str | None, str | None]:
    held = {r['role_code'] for r in db.execute("SELECT role_code FROM org_grants WHERE membership_id=%s AND status IN ('ACTIVE','PROPOSED') AND id <> %s",
                                               (str(membership_id), str(exclude or uuid4()))).fetchall()}
    worst, notes = None, []
    for rule in db.execute('SELECT * FROM org_sod_rules WHERE tenant_id=%s OR tenant_id IS NULL', (str(tenant_id),)).fetchall():
        pair = {rule['role_a'], rule['role_b']}
        if role_code in pair and (pair - {role_code}) & held:
            notes.append(f"{rule['role_a']} × {rule['role_b']} ({rule['mode'].lower()}){': ' + rule['note'] if rule['note'] else ''}")
            order = {'BLOCK': 3, 'COMPENSATE': 2, 'WARN': 1}
            if worst is None or order[rule['mode']] > order[worst]:
                worst = rule['mode']
    return worst, '; '.join(notes) or None


def _propose(db, actor, tenant_id, membership_id, role_code, scope_kind, scope_ids, ends_at, reason, origin='GRANT') -> dict:
    if not _known_role(db, tenant_id, role_code):
        raise HTTPException(422, f'Unknown role {role_code}.')
    m = db.execute('SELECT * FROM org_memberships WHERE id=%s AND tenant_id=%s', (str(membership_id), str(tenant_id))).fetchone()
    if not m:
        raise HTTPException(404, 'Member not found in this organisation.')
    if scope_kind == 'ACCOUNT' and scope_ids:
        n = db.execute('SELECT count(*) AS n FROM cfg_accounts WHERE id = ANY(%s) AND tenant_id=%s', ([str(x) for x in scope_ids], str(tenant_id))).fetchone()['n']
        if n != len(set(scope_ids)):
            raise HTTPException(422, 'Every account in the scope must belong to this organisation.')
    if scope_kind != 'TENANT' and not scope_ids:
        raise HTTPException(422, 'Name the accounts or account groups this grant covers.')
    mode, note = _sod(db, tenant_id, membership_id, role_code)
    if mode == 'BLOCK':
        raise HTTPException(409, f'Separation of duties blocks this grant: {note}.')
    r = db.execute("""INSERT INTO org_grants(id, tenant_id, membership_id, role_code, scope_kind, scope_ids, status, origin, ends_at, proposed_by, reason, sod_note)
                      VALUES (%s,%s,%s,%s,%s,%s,'PROPOSED',%s,%s,%s,%s,%s) RETURNING *""",
                   (uuid4(), str(tenant_id), str(membership_id), role_code, scope_kind, [str(x) for x in scope_ids], origin, ends_at, actor, reason, note)).fetchone()
    store.audit(db, actor, 'PROPOSE', 'grant', r['id'], None, store.clean(dict(r)), reason)
    return dict(r)


def propose_grant(actor: str, tenant_id, *, membership_id, role_code, scope_kind='TENANT', scope_ids=(), ends_at=None, reason='') -> dict:
    with store.transaction('write') as db:
        g = _propose(db, actor, tenant_id, membership_id, role_code, scope_kind, list(scope_ids), ends_at, reason)
        t = db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone()
        single = db.execute("SELECT count(*) AS n FROM org_memberships WHERE tenant_id=%s AND status='ACTIVE' AND kind <> 'DELEGATE'", (str(tenant_id),)).fetchone()['n'] <= 1
        if tenant_settings(dict(t))['grant_approval'] == 'DIRECT' or (single and t['kind'] == 'INDIVIDUAL'):
            g = _activate(db, actor, g, direct=True)
        return store.clean(g)


def _activate(db, actor, g, direct=False) -> dict:
    r = db.execute("UPDATE org_grants SET status='ACTIVE', approved_by=%s, approved_at=now(), updated_at=now() WHERE id=%s RETURNING *",
                   (actor, g['id'])).fetchone()
    store.audit(db, actor, 'APPROVE', 'grant', g['id'], store.clean(dict(g)), store.clean(dict(r)), 'direct (organisation policy)' if direct else '')
    return dict(r)


def decide_grant(actor: str, tenant_id, grant_id: UUID, approve: bool, note: str) -> dict:
    with store.transaction('update') as db:
        g = db.execute('SELECT g.*, u.username FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN cfg_users u ON u.id=m.user_id '
                       'WHERE g.id=%s AND g.tenant_id=%s FOR UPDATE OF g', (str(grant_id), str(tenant_id))).fetchone()
        if not g:
            raise HTTPException(404, 'Grant not found.')
        if g['status'] != 'PROPOSED':
            raise HTTPException(409, f"This grant is {g['status'].lower()}.")
        if approve and actor in (g['proposed_by'], g['username']):
            raise HTTPException(409, 'Nobody approves a grant they proposed or a grant to themselves: a second person approves.')
        if approve:
            mode, sod = _sod(db, tenant_id, g['membership_id'], g['role_code'], exclude=g['id'])
            if mode == 'BLOCK':
                raise HTTPException(409, f'Separation of duties blocks this grant: {sod}.')
            return store.clean(_activate(db, actor, dict(g)))
        r = db.execute("UPDATE org_grants SET status='REJECTED', approved_by=%s, approved_at=now(), updated_at=now(), reason=reason || %s WHERE id=%s RETURNING *",
                       (actor, f' · refused: {note}' if note else '', str(grant_id))).fetchone()
        store.audit(db, actor, 'REJECT', 'grant', grant_id, store.clean(dict(g)), store.clean(dict(r)), note)
        return store.clean(dict(r))


def end_grant(actor: str, tenant_id, grant_id: UUID, reason: str) -> dict:
    with store.transaction('update') as db:
        g = db.execute("SELECT * FROM org_grants WHERE id=%s AND tenant_id=%s FOR UPDATE", (str(grant_id), str(tenant_id))).fetchone()
        if not g:
            raise HTTPException(404, 'Grant not found.')
        r = db.execute("UPDATE org_grants SET status='ENDED', ends_at=LEAST(COALESCE(ends_at, now()), now()), updated_at=now() WHERE id=%s RETURNING *",
                       (str(grant_id),)).fetchone() if g['status'] != 'ENDED' else g
        store.audit(db, actor, 'END', 'grant', grant_id, store.clean(dict(g)), store.clean(dict(r)), reason)
        return store.clean(dict(r))


def list_sod(db, tenant_id) -> list[dict]:
    return [store.clean(dict(r)) | {'platform': r['tenant_id'] is None}
            for r in db.execute('SELECT * FROM org_sod_rules WHERE tenant_id=%s OR tenant_id IS NULL ORDER BY role_a, role_b', (str(tenant_id),)).fetchall()]


def save_sod(actor: str, tenant_id, role_a: str, role_b: str, mode: str, note: str, platform: bool = False) -> dict:
    with store.transaction('write') as db:
        for code in (role_a, role_b):
            if not _known_role(db, tenant_id, code):
                raise HTTPException(422, f'Unknown role {code}.')
        r = db.execute('INSERT INTO org_sod_rules(id, tenant_id, role_a, role_b, mode, note, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *',
                       (uuid4(), None if platform else str(tenant_id), role_a, role_b, mode, note, actor)).fetchone()
        store.audit(db, actor, 'CREATE', 'sod_rule', r['id'], None, store.clean(dict(r)), note)
        return store.clean(dict(r))


def delete_sod(actor: str, tenant_id, rule_id: UUID, platform_ok: bool) -> None:
    with store.transaction('delete') as db:
        r = db.execute('SELECT * FROM org_sod_rules WHERE id=%s', (str(rule_id),)).fetchone()
        if not r or (r['tenant_id'] is None and not platform_ok) or (r['tenant_id'] is not None and str(r['tenant_id']) != str(tenant_id)):
            raise HTTPException(404 if not r else 403, 'Rule not found.' if not r else 'A platform minimum rule is changed by the platform only.')
        db.execute('DELETE FROM org_sod_rules WHERE id=%s', (str(rule_id),))
        store.audit(db, actor, 'DELETE', 'sod_rule', rule_id, store.clean(dict(r)), None, '')


# ---------- access reviews ----------

def review_days(db, t: dict) -> int:
    return int(tenant_settings(t).get('review_days') or _setting(db, 'access_review_days', 90) or 90)


def reviews_due(db, tenant_id) -> list[dict]:
    t = dict(db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone())
    days = review_days(db, t)
    rows = db.execute(f"""SELECT g.*, u.username FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN cfg_users u ON u.id=m.user_id
                          WHERE g.tenant_id=%s AND {ACTIVE_GRANT} AND COALESCE(g.reviewed_at, g.approved_at, g.created_at) < now() - %s * interval '1 day'
                          ORDER BY u.username""", (str(tenant_id), days)).fetchall()
    return [store.clean(dict(r)) | {'review_days': days} for r in rows]


def decide_review(actor: str, tenant_id, grant_id: UUID, keep: bool, note: str) -> dict:
    if not keep:
        return end_grant(actor, tenant_id, grant_id, f'access review: {note}')
    with store.transaction('update') as db:
        r = db.execute('UPDATE org_grants SET reviewed_at=now(), updated_at=now() WHERE id=%s AND tenant_id=%s RETURNING *', (str(grant_id), str(tenant_id))).fetchone()
        if not r:
            raise HTTPException(404, 'Grant not found.')
        store.audit(db, actor, 'REVIEW_CONFIRM', 'grant', grant_id, None, store.clean(dict(r)), note)
        return store.clean(dict(r))


def suspend_overdue(holder: str = 'access-review') -> int:
    """Grants left unreviewed for twice the review period are suspended (never silently kept)."""
    n = 0
    with store.transaction('update') as db:
        for t in db.execute("SELECT * FROM org_tenants WHERE status='ACTIVE'").fetchall():
            days = review_days(db, dict(t)) * 2
            rows = db.execute(f"""UPDATE org_grants g SET status='SUSPENDED', updated_at=now() WHERE g.tenant_id=%s AND {ACTIVE_GRANT} AND g.origin <> 'LEGACY'
                                  AND COALESCE(g.reviewed_at, g.approved_at, g.created_at) < now() - %s * interval '1 day' RETURNING g.id""",
                              (t['id'], days)).fetchall()
            for r in rows:
                store.audit(db, holder, 'SUSPEND', 'grant', r['id'], None, None, f'not reviewed for {days} days')
            n += len(rows)
    return n


# ---------- delegations (family, delegate trader, advisor) ----------

def delegate(actor: str, tenant_id, *, username: str, account_ids: list[UUID], access: str, ends_at, reason: str) -> dict:
    with store.transaction('write') as db:
        u = _user(db, username)
        if not u:
            raise HTTPException(404, f'No user {username}: they sign up (or are invited) first.')
        t = dict(db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone())
        role = {'VIEW': 'FAMILY_VIEWER', 'TRADE': 'DELEGATE_TRADER'}[access]
        if access == 'TRADE' and t['kind'] == 'INDIVIDUAL':
            target_home = db.execute('SELECT kind, jurisdiction, registration FROM org_tenants WHERE id=%s', (str(u.get('home_tenant_id') or HOME),)).fetchone()
            rules = (db.execute('SELECT rules FROM org_jurisdictions WHERE code=%s', (t['jurisdiction'],)).fetchone() or {}).get('rules') or {}
            if target_home and target_home['kind'] == 'FIRM' and rules.get('registrations') and not (target_home['registration'] or {}).get('type'):
                raise HTTPException(409, f"Trading by a firm for an individual in {t['jurisdiction']} needs the firm's registration recorded "
                                         f"({', '.join(rules['registrations'])}).")
        m = db.execute('SELECT * FROM org_memberships WHERE tenant_id=%s AND user_id=%s', (str(tenant_id), str(u['id']))).fetchone()
        if not m:
            m = add_membership(db, actor, tenant_id, u['id'], 'DELEGATE')
        g = _propose(db, actor, tenant_id, m['id'], role, 'ACCOUNT', account_ids, ends_at, reason or f'{access.lower()} access granted by the owner', origin='DELEGATION')
        g = _activate(db, actor, g, direct=True)   # the owner's own act is the consent
        notice(db, tenant_id, 'DELEGATION', f"{actor} gave {u['username']} {access.lower()} access to {len(account_ids)} account(s)", {'grant_id': str(g['id'])})
        return store.clean(g)


# ---------- settings ----------

def put_tenant_settings(actor: str, tenant_id, patch: dict, reason: str) -> dict:
    with store.transaction('update') as db:
        t = db.execute('SELECT * FROM org_tenants WHERE id=%s FOR UPDATE', (str(tenant_id),)).fetchone()
        ceil = _setting(db, 'ceilings', {}) or {}
        cur = dict(t['settings'] or {})
        if 'self_approval' in patch:
            mode = patch['self_approval'].get('mode')
            if mode not in ceil.get('self_approval_modes', cat.SELF_APPROVAL_MODES):
                raise HTTPException(409, f'The platform does not allow self-approval mode {mode} (Platform › Settings › ceilings).')
            if mode != 'SECOND_PERSON' and t['kind'] == 'FIRM' and ceil.get('four_eyes_forced_for_firms'):
                raise HTTPException(409, 'The platform requires a second person in firms.')
        if 'transparency' in patch and patch['transparency'] not in (None, *cat.TRANSPARENCY):
            raise HTTPException(422, 'Transparency is OPEN, NOTIFY or CONSENT.')
        if 'duty_set' in patch and patch['duty_set'] not in cat.DUTY_SET_CHOICES:
            raise HTTPException(422, 'Duty set: ' + ', '.join(cat.DUTY_SET_CHOICES))
        _security.validate(patch)
        new = cur | {k: v for k, v in patch.items() if k in {'self_approval', 'grant_approval', 'duty_set', 'mfa_required', 'session_minutes', 'ip_allow',
                                                             'transparency', 'review_days', 'orders_paused', 'advanced_screens', 'oc_sources', *_security.DEFAULTS}}
        after = db.execute('UPDATE org_tenants SET settings=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *', (Jsonb(new), str(tenant_id))).fetchone()
        store.audit(db, actor, 'SETTINGS', 'organisation', tenant_id, {'settings': cur}, {'settings': new}, reason)
        return store.clean(dict(after)) | {'effective': tenant_settings(dict(after))}


def get_platform_settings(db) -> dict:
    return {r['key']: {'value': r['value'], 'version': r['version'], 'updated_by': r['updated_by'], 'updated_at': r['updated_at'].isoformat()}
            for r in db.execute('SELECT * FROM org_platform_settings ORDER BY key').fetchall()}


def put_platform_setting(actor: str, key: str, value, version: int, reason: str) -> dict:
    checks = {'onboarding': lambda v: isinstance(v, dict) and all(isinstance(v.get(k, False), bool) for k in cat.ONBOARDING_MODES),
              'access_transparency': lambda v: isinstance(v, dict) and all(x in cat.TRANSPARENCY for x in v.values()),
              'ceilings': lambda v: isinstance(v, dict), 'catalogue_writes': lambda v: isinstance(v, dict) and v.get('mode') in ('PLATFORM_ONLY', 'ORG_ADMINS'),
              'home_admins_are_platform': lambda v: isinstance(v, bool), 'duty_sets': lambda v: isinstance(v, dict),
              'access_review_days': lambda v: isinstance(v, int) and 7 <= v <= 730,
              # 1.38.0 (O8): the plan catalogue — [{code, name, price, currency, period, trial_days, limits{}, features{}}]
              'plans': lambda v: isinstance(v, list) and all(isinstance(p, dict) and isinstance(p.get('code'), str) and p['code'] for p in v),
              # 1.38.0 (L11): the platform's terms and privacy notice, linked from sign-in and sign-up
              'legal_links': lambda v: isinstance(v, dict) and all(isinstance(v.get(k, ''), str) for k in ('terms_url', 'privacy_url'))}
    if key not in checks or not checks[key](value):
        raise HTTPException(422, f'Not a valid value for platform setting {key}.')
    with store.transaction('update') as db:
        before = db.execute('SELECT * FROM org_platform_settings WHERE key=%s FOR UPDATE', (key,)).fetchone()
        if before and before['version'] != version:
            raise HTTPException(409, 'This setting changed since you opened it: reload.')
        after = db.execute("""INSERT INTO org_platform_settings(key, value, updated_by) VALUES (%s,%s,%s)
                              ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_by=EXCLUDED.updated_by, updated_at=now(),
                              version=org_platform_settings.version+1 RETURNING *""", (key, Jsonb(value), actor)).fetchone()
        store.audit(db, actor, 'UPDATE', 'platform_setting', None, store.clean(dict(before)) if before else None, store.clean(dict(after)), reason)
        return store.clean(dict(after))


def put_jurisdiction(actor: str, code: str, name: str, rules: dict, notes: str) -> dict:
    with store.transaction('write') as db:
        r = db.execute("""INSERT INTO org_jurisdictions(code, name, rules, notes, updated_by) VALUES (%s,%s,%s,%s,%s)
                          ON CONFLICT (code) DO UPDATE SET name=EXCLUDED.name, rules=EXCLUDED.rules, notes=EXCLUDED.notes, updated_by=EXCLUDED.updated_by,
                          updated_at=now() RETURNING *""", (code, name, Jsonb(rules), notes, actor)).fetchone()
        store.audit(db, actor, 'UPDATE', 'jurisdiction', None, None, store.clean(dict(r)), notes)
        return store.clean(dict(r))


def set_platform_roles(actor: str, user_id: UUID, roles: list[str], reason: str) -> dict:
    bad = [r for r in roles if r not in cat.PLATFORM_ROLES]
    if bad:
        raise HTTPException(422, 'Unknown platform role: ' + ', '.join(bad))
    with store.transaction('update') as db:
        before = db.execute('SELECT id, username, platform_roles FROM cfg_users WHERE id=%s FOR UPDATE', (str(user_id),)).fetchone()
        if not before:
            raise HTTPException(404, 'User not found.')
        if 'PLATFORM_OWNER' in before['platform_roles'] and 'PLATFORM_OWNER' not in roles:
            n = db.execute("SELECT count(*) AS n FROM cfg_users WHERE 'PLATFORM_OWNER' = ANY(platform_roles) AND status='ACTIVE'").fetchone()['n']
            if n <= 1:
                raise HTTPException(409, 'The last platform owner keeps the role: appoint another owner first.')
        after = db.execute('UPDATE cfg_users SET platform_roles=%s WHERE id=%s RETURNING id, username, platform_roles', (sorted(set(roles)), str(user_id))).fetchone()
        store.audit(db, actor, 'PLATFORM_ROLES', 'user', user_id, dict(before), dict(after), reason)
        return store.clean(dict(after))


# ---------- notices, consents, the access log, entering an organisation ----------

def notice(db, tenant_id, kind: str, text: str, data: dict | None = None) -> None:
    db.execute('INSERT INTO org_notices(id, tenant_id, kind, text, data) VALUES (%s,%s,%s,%s,%s)', (uuid4(), str(tenant_id), kind, text[:1000], Jsonb(data or {})))


def log_access(db, actor: str, tenant_id, action: str, mode: str | None = None, reason: str = '', emergency: bool = False, detail: dict | None = None) -> None:
    db.execute('INSERT INTO org_access_log(id, actor, tenant_id, action, mode, emergency, reason, detail) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
               (uuid4(), actor, str(tenant_id) if tenant_id else None, action, mode, emergency, reason[:1000], Jsonb(detail or {})))


def transparency(db, t: dict) -> str:
    s = _setting(db, 'access_transparency', {}) or {}
    own = tenant_settings(t).get('transparency')
    base = s.get('home') if str(t['id']) == str(HOME) else s.get(t['kind'].lower())
    return own or base or s.get('default') or 'OPEN'


def switch(user: dict, tenant_id: UUID, token_hash: bytes, reason: str, emergency: bool) -> dict:
    with store.transaction('update') as db:
        t = db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone()
        if not t:
            raise HTTPException(404, 'Organisation not found.')
        t = dict(t)
        m = db.execute("SELECT * FROM org_memberships WHERE tenant_id=%s AND user_id=%s AND status='ACTIVE'", (str(tenant_id), str(user['id']))).fetchone()
        home_member = str(tenant_id) == str(HOME) and bool(user.get('roles'))
        mode = None
        if not (m or home_member):
            if 'platform.enter.any' not in cat.platform_perms(user.get('platform_roles')):
                raise HTTPException(403, 'You are not a member of this organisation.')
            if t['status'] == 'ARCHIVED' and 'PLATFORM_OWNER' not in (user.get('platform_roles') or []):
                raise HTTPException(409, 'This organisation is archived.')
            mode = transparency(db, t)
            if len((reason or '').strip()) < 5:
                raise HTTPException(422, 'Say why you are entering this organisation (at least 5 characters): it is shown to the organisation.')
            if mode == 'CONSENT' and not emergency:
                ok = db.execute("SELECT 1 FROM org_consents WHERE tenant_id=%s AND requested_by=%s AND status='APPROVED' AND valid_until > now()",
                                (str(tenant_id), user['username'])).fetchone()
                if not ok:
                    raise HTTPException(409, 'This organisation requires its consent before platform access: request it (Platform › Access requests), '
                                             'or enter as an emergency, which notifies the organisation at once.')
            log_access(db, user['username'], tenant_id, 'ENTER', mode, reason, emergency, {'platform_roles': user.get('platform_roles')})
            if mode != 'OPEN' or emergency:
                notice(db, tenant_id, 'PLATFORM_ACCESS', f"{user['username']} (platform) entered{' as an emergency' if emergency else ''}: {reason}",
                       {'mode': mode, 'emergency': emergency})
        db.execute('UPDATE cfg_sessions SET tenant_id=%s WHERE token_hash=%s', (str(tenant_id), token_hash))
        return {'tenant': store.clean(t), 'via_platform': mode is not None, 'transparency': mode}


def request_consent(actor: str, tenant_id: UUID, reason: str, minutes: int) -> dict:
    with store.transaction('write') as db:
        r = db.execute('INSERT INTO org_consents(id, tenant_id, requested_by, reason, minutes) VALUES (%s,%s,%s,%s,%s) RETURNING *',
                       (uuid4(), str(tenant_id), actor, reason, minutes)).fetchone()
        notice(db, tenant_id, 'CONSENT_REQUEST', f'{actor} (platform) asks to enter for {minutes} minutes: {reason}', {'consent_id': str(r['id'])})
        log_access(db, actor, tenant_id, 'CONSENT_REQUEST', None, reason)
        return store.clean(dict(r))


def decide_consent(actor: str, tenant_id, consent_id: UUID, approve: bool) -> dict:
    with store.transaction('update') as db:
        c = db.execute("SELECT * FROM org_consents WHERE id=%s AND tenant_id=%s AND status='REQUESTED' FOR UPDATE", (str(consent_id), str(tenant_id))).fetchone()
        if not c:
            raise HTTPException(404, 'No open request.')
        r = db.execute("UPDATE org_consents SET status=%s, decided_by=%s, decided_at=now(), valid_until=CASE WHEN %s THEN now() + minutes * interval '1 minute' END "
                       "WHERE id=%s RETURNING *", ('APPROVED' if approve else 'REJECTED', actor, approve, str(consent_id))).fetchone()
        log_access(db, actor, tenant_id, 'CONSENT_' + ('APPROVED' if approve else 'REJECTED'), None, c['reason'], detail={'requested_by': c['requested_by']})
        return store.clean(dict(r))


# ---------- self-approval (used by the one four-eyes rule) ----------

def self_approval_ok(db, tenant_id, actor: str, *, since=None, subject: str = '', live: bool = True) -> bool:
    t = db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone()
    if not t:
        return False
    sa = tenant_settings(dict(t))['self_approval']
    mode = sa.get('mode', 'SECOND_PERSON')
    ok = (mode == 'DAILY_REVIEW' or (mode == 'PAPER_ONLY' and not live)
          or (mode == 'COOLING_OFF' and since is not None and _now() - since >= timedelta(minutes=int(sa.get('cooling_off_minutes') or 15))))
    if ok:
        db.execute('INSERT INTO org_self_approvals(id, tenant_id, actor, mode, subject) VALUES (%s,%s,%s,%s,%s)', (uuid4(), str(tenant_id), actor, mode, subject[:300]))
    return ok


def review_self_approval(actor: str, tenant_id, item_id: UUID) -> dict:
    with store.transaction('update') as db:
        r = db.execute('SELECT * FROM org_self_approvals WHERE id=%s AND tenant_id=%s FOR UPDATE', (str(item_id), str(tenant_id))).fetchone()
        if not r:
            raise HTTPException(404, 'Not found.')
        if r['actor'] == actor:
            raise HTTPException(409, 'A second person reviews a self-approval.')
        out = db.execute('UPDATE org_self_approvals SET reviewed_by=%s, reviewed_at=now() WHERE id=%s RETURNING *', (actor, str(item_id))).fetchone()
        store.audit(db, actor, 'REVIEW', 'self_approval', item_id, None, store.clean(dict(out)), '')
        return store.clean(dict(out))


# ---------- invitations and sign-up ----------

def _hash(code: str) -> bytes:
    return hashlib.sha256(code.encode()).digest()


def create_invite(actor: str, tenant_id, purpose: str, role_code: str | None, days: int, note: str) -> dict:
    code = secrets.token_urlsafe(18)
    with store.transaction('write') as db:
        if role_code and tenant_id and not _known_role(db, tenant_id, role_code):
            raise HTTPException(422, f'Unknown role {role_code}.')
        r = db.execute("""INSERT INTO org_invites(id, tenant_id, code_hash, purpose, role_code, note, created_by, expires_at)
                          VALUES (%s,%s,%s,%s,%s,%s,%s, now() + %s * interval '1 day') RETURNING id, tenant_id, purpose, role_code, note, expires_at""",
                       (uuid4(), str(tenant_id) if tenant_id else None, _hash(code), purpose, role_code, note, actor, days)).fetchone()
        store.audit(db, actor, 'INVITE', 'invite', r['id'], None, store.clean(dict(r)), note)
        return store.clean(dict(r)) | {'code': code, 'note_to_share': 'The code is shown once: send it to the person; it works until it expires.'}


def signup_options(db, jurisdiction: str = 'GLOBAL') -> dict:
    ob = dict(_setting(db, 'onboarding', {}) or {})
    over = (ob.get('by_jurisdiction') or {}).get(jurisdiction) or {}
    eff = {k: bool(over.get(k, ob.get(k, False))) for k in cat.ONBOARDING_MODES}
    juris = [dict(r) for r in db.execute('SELECT code, name FROM org_jurisdictions ORDER BY code').fetchall()]
    from .. import operator_auth as oa   # 1.38.0 (L6): the rules the sign-up form shows
    return {'modes': eff, 'jurisdictions': juris, 'public': eff['public_individuals'] or eff['public_firms'],
            'invite': eff['in_house'] or eff['invited_firms'] or eff['owner_family'], 'password_min': oa.password_min(),
            'login_rule': '3 to 80 characters: letters, digits and . _ @ -', 'legal': _setting(db, 'legal_links', {}) or {}}


def signup(*, kind: str, username: str, display_name: str, password: str, email: str | None, organisation: str | None, jurisdiction: str,
           base_currency: str, invite_code: str | None) -> dict:
    from .. import operator_auth as oa
    username = username.strip().lower()
    oa.password_rules(password, username)
    with store.transaction('write') as db:
        opts = signup_options(db, jurisdiction)
        invite = None
        if invite_code:
            invite = db.execute('SELECT * FROM org_invites WHERE code_hash=%s FOR UPDATE', (_hash(invite_code),)).fetchone()
            if not invite or invite['used_at'] or invite.get('revoked_at') or invite['expires_at'] < _now():
                raise HTTPException(403, 'This invitation code is not valid (used or expired).')
        mode = ('in_house' if invite and invite['purpose'] == 'JOIN' else 'invited_firms' if invite and invite['purpose'] == 'NEW_FIRM'
                else 'owner_family' if invite else 'public_firms' if kind == 'FIRM' else 'public_individuals')
        if invite and invite['purpose'] == 'JOIN':
            target = db.execute('SELECT kind FROM org_tenants WHERE id=%s', (invite['tenant_id'],)).fetchone()
            mode = 'owner_family' if target and target['kind'] == 'INDIVIDUAL' else 'in_house'
        owner_invite = bool(invite and invite['purpose'] == 'JOIN' and invite['role_code'] == 'OWNER')
        if owner_invite:   # 1.40.0: the platform made this organisation and invites its owner — not a public sign-up mode
            mode = 'owner_invitation'
        fixed = ((invite or {}).get('scope') or {}).get('login') if invite else None
        if fixed and username != str(fixed).lower():   # 1.40.0: the login the inviter chose (fixes a mistyped login)
            raise HTTPException(422, f'This invitation is for the login {fixed}: use it (you choose only your password).')
        if not owner_invite and not opts['modes'].get(mode):
            raise HTTPException(403, f"Sign-up for {mode.replace('_', ' ')} is switched off on this platform"
                                     f"{' for ' + jurisdiction if jurisdiction != 'GLOBAL' else ''}. Ask the platform owner for an invitation.")
        if db.execute('SELECT 1 FROM cfg_users WHERE username=%s', (username,)).fetchone():
            raise HTTPException(409, 'This username is taken.')
        uid = uuid4()
        db.execute("""INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password, email)
                      VALUES (%s,%s,%s,%s,'{}',false,%s)""", (uid, username, display_name or username, oa.hash_password(password), email))
        store.audit(db, username, 'SIGN_UP', 'user', uid, None, {'username': username, 'mode': mode}, '')
        if invite and invite['purpose'] == 'JOIN':
            m = add_membership(db, username, invite['tenant_id'], uid, 'OWNER' if owner_invite else 'MEMBER')
            share = invite.get('scope') or {}
            if share.get('access') in ('VIEW', 'TRADE') and share.get('accounts'):   # 1.38.0: a family / delegate invitation
                role = {'VIEW': 'FAMILY_VIEWER', 'TRADE': 'DELEGATE_TRADER'}[share['access']]
                db.execute("UPDATE org_memberships SET kind='DELEGATE' WHERE id=%s", (m['id'],))
                g = _propose(db, invite['created_by'], invite['tenant_id'], m['id'], role, 'ACCOUNT', share['accounts'], share.get('ends_at'),
                             'access shared by invitation', origin='DELEGATION')
                _activate(db, invite['created_by'], g, direct=True)
            elif invite['role_code']:
                g = _propose(db, invite['created_by'], invite['tenant_id'], m['id'], invite['role_code'], 'TENANT', [], None, 'role from invitation')
                _activate(db, invite['created_by'], g, direct=True)   # the inviter chose the role when inviting
            tenant_id = invite['tenant_id']
        else:
            code = ('P-' if kind == 'INDIVIDUAL' else 'F-') + username.upper().replace('.', '_')[:30]
            t = create_tenant(db, username, code=code, name=organisation or display_name or username, kind=kind, jurisdiction=jurisdiction,
                              base_currency=base_currency, origin='INVITE' if invite else 'SIGNUP', owner_user_id=uid)
            tenant_id = t['id']
        db.execute('UPDATE cfg_users SET home_tenant_id=%s WHERE id=%s', (str(tenant_id), uid))
        if invite:
            db.execute('UPDATE org_invites SET used_by=%s, used_at=now() WHERE id=%s', (username, invite['id']))
        return {'username': username, 'tenant_id': str(tenant_id), 'mode': mode}


# ---------- the classic user screen keeps HOME grants in step ----------

def sync_legacy(db, user_id) -> None:
    """HOME: classic roles (cfg_users.roles + trade_account_scope) mirrored as LEGACY grants."""
    u = db.execute('SELECT * FROM cfg_users WHERE id=%s', (str(user_id),)).fetchone()
    if not u:
        return
    m = db.execute('SELECT id FROM org_memberships WHERE tenant_id=%s AND user_id=%s', (str(HOME), str(user_id))).fetchone()
    if not m:
        m = add_membership(db, 'classic-users', HOME, user_id, 'MEMBER')
    db.execute("UPDATE org_grants SET status='ENDED', updated_at=now() WHERE membership_id=%s AND origin='LEGACY' AND status='ACTIVE'", (m['id'],))
    for r in u['roles'] or []:
        scoped = r in ('TRADING_OPS', 'RISK_APPROVER') and u['trade_account_scope'] is not None
        db.execute("""INSERT INTO org_grants(id, tenant_id, membership_id, role_code, scope_kind, scope_ids, status, origin, proposed_by, approved_by, approved_at, reason)
                      VALUES (%s,%s,%s,%s,%s,%s,'ACTIVE','LEGACY','classic-users','classic-users',now(),'classic user screen')""",
                   (uuid4(), str(HOME), m['id'], r, 'ACCOUNT' if scoped else 'TENANT', u['trade_account_scope'] if scoped else []))
