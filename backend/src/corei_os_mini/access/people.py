"""People and organisations as the Access screens show them (1.35.0, DEC-184).

Why it exists: the redesigned Access area is task-first — one wizard creates an organisation with its owner, one page
shows a person (roles in words, accounts, limits, security, activity), one inbox holds everything waiting for a
decision. These functions assemble those views from the access model and carry the few new actions.
Purpose:
  create_organisation — organisation + owner login (temporary password, or a one-time invitation code) in one
    transaction; team size chooses the duty set and the grant approval rule; live trading off unless chosen.
  overview / org_detail — counts for the Team header and the developer's organisation page.
  person / set_limits / reset_password / end_sessions — the person page.
  person_may_place — what the person page restricts, checked when an order is placed (live accounts, markets).
  approvals — the one inbox (role grants, platform access requests, self-approvals to review).
  activity — access changes and platform entries in one organisation.
Must never: reset the sign-in of someone whose login belongs to another organisation or the platform; show a secret or
an invitation code twice; loosen a person's limit on a live account without the risk second-person rule (risk.save_limit
decides); let a person exceed the restrictions set here.
Dependencies: access.service, access.catalogue, config_store, operator_auth, trading.risk. Consumers: access_api,
trading.oms (person_may_place). Architectural position: access layer.
"""
from __future__ import annotations

import re
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import config_store as store
from . import catalogue as cat
from . import service as svc
from .context import HOME

TEAM_SIZES = {'1': ('SINGLE_OWNER', 'DIRECT'), '2-5': ('LEAN', 'DIRECT'), '6-50': ('FULL', 'SECOND_PERSON'), '50+': ('FULL', 'SECOND_PERSON')}
MARKETS = ('NSE', 'NSE_FO', 'NSE_CD', 'BSE', 'BSE_FO', 'MCX', 'FX', 'CRYPTO', 'OTHER')
MARKET_NAMES = {'NSE': 'India equities (NSE)', 'NSE_FO': 'India F&O (NSE)', 'NSE_CD': 'India currency (NSE)', 'BSE': 'India equities (BSE)',
                'BSE_FO': 'India F&O (BSE)', 'MCX': 'India commodities (MCX)', 'FX': 'Forex and CFDs', 'CRYPTO': 'Crypto',
                'OTHER': 'Other (US, EU and other exchanges)'}


def _code(name: str, kind: str) -> str:
    base = re.sub(r'[^A-Za-z0-9]+', '_', name).strip('_').upper()[:30] or 'ORG'
    return ('F-' if kind == 'FIRM' else 'P-') + base


# ---------- one-step organisation ----------

def create_organisation(actor: str, *, kind: str, name: str, code: str | None, jurisdiction: str, base_currency: str, team_size: str | None,
                        owner_username: str, owner_name: str, owner_email: str | None, password: str | None, invite: bool,
                        plan: str, live_trading: bool, family: bool, max_people: int | None) -> dict:
    from .. import operator_auth as oa
    if kind not in ('FIRM', 'INDIVIDUAL'):
        raise HTTPException(422, 'An organisation is a firm or an individual.')
    if not invite and not password:
        raise HTTPException(422, 'Give the owner a temporary password, or send an invitation instead.')
    duty, approval = TEAM_SIZES.get(team_size or '', ('INDIVIDUAL', 'DIRECT') if kind == 'INDIVIDUAL' else ('FULL', 'SECOND_PERSON'))
    if kind == 'INDIVIDUAL':
        duty, approval = 'INDIVIDUAL', 'DIRECT'
    username = owner_username.strip().lower()
    with store.transaction('write') as db:
        code = code or _code(name, kind)
        n, base = 1, code
        while db.execute('SELECT 1 FROM org_tenants WHERE code=%s', (code,)).fetchone():
            n += 1
            code = f'{base[:36]}-{n}'
        existing = svc._user(db, username)
        if existing and not invite:
            raise HTTPException(409, f'The login {username} is taken: choose another, or invite them.')
        owner_id = None
        if not invite:
            oa.password_rules(password, username)
            owner_id = uuid4()
            db.execute("""INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password, email)
                          VALUES (%s,%s,%s,%s,'{}',true,%s)""", (owner_id, username, owner_name or username, oa.hash_password(password), owner_email))
            store.audit(db, actor, 'CREATE', 'user', owner_id, None, {'username': username, 'display_name': owner_name}, 'organisation owner')
        t = svc.create_tenant(db, actor, code=code, name=name, kind=kind, jurisdiction=jurisdiction, base_currency=base_currency,
                              owner_user_id=owner_id, duty_set=duty)
        settings = {**(t.get('settings') or {}), 'duty_set': duty, 'grant_approval': approval, **({'family': True} if family else {})}
        features = {'trading.live': bool(live_trading)}
        limits = {'max_people': max_people} if max_people else {}
        db.execute('UPDATE org_tenants SET settings=%s, features=%s, plan=%s, limits=%s WHERE id=%s',
                   (Jsonb(settings), Jsonb(features), plan or 'STANDARD', Jsonb(limits), t['id']))
        if owner_id:
            db.execute('UPDATE cfg_users SET home_tenant_id=%s WHERE id=%s', (t['id'], owner_id))
    out = {'organisation': {'id': str(t['id']), 'code': code, 'name': name, 'kind': kind}, 'owner': username, 'invitation_code': None,
           'summary': f"{name} ({'firm' if kind == 'FIRM' else 'individual'}, {jurisdiction}, {base_currency}); owner {username}; "
                      f"live trading {'allowed' if live_trading else 'off'}."}
    if invite:
        inv = svc.create_invite(actor, t['id'], 'JOIN', 'OWNER', 14, f'owner of {name}')
        out['invitation_code'] = inv.get('code')
    return out


# ---------- overviews ----------

def overview(db, tenant_id) -> dict:
    tid = str(tenant_id)
    m = db.execute("""SELECT count(*) FILTER (WHERE m.status='ACTIVE') AS active, count(*) FILTER (WHERE m.status='SUSPENDED') AS suspended,
                             count(*) FILTER (WHERE m.status='ACTIVE' AND u.mfa_enabled_at IS NULL) AS no_mfa, count(*) AS total,
                             max(u.last_login_at) AS last_sign_in
                        FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id WHERE m.tenant_id=%s AND m.status <> 'ENDED'""", (tid,)).fetchone()
    pending = db.execute("SELECT count(*) AS n FROM org_grants WHERE tenant_id=%s AND status='PROPOSED'", (tid,)).fetchone()['n']
    t = db.execute('SELECT * FROM org_tenants WHERE id=%s', (tid,)).fetchone()
    reviews = len(svc.reviews_due(db, tenant_id)) if t else 0
    acc = db.execute("""SELECT c.environment, count(*) AS n FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                         WHERE a.tenant_id=%s AND a.status <> 'ARCHIVED' GROUP BY 1""", (tid,)).fetchall()
    return {'people': m['total'], 'active': m['active'], 'suspended': m['suspended'], 'without_two_factor': m['no_mfa'],
            'pending_approvals': pending, 'reviews_due': reviews, 'last_sign_in': m['last_sign_in'],
            'accounts': {r['environment']: r['n'] for r in acc}}


def org_detail(db, tenant_id) -> dict:
    t = db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone()
    if not t:
        raise HTTPException(404, 'Organisation not found.')
    owners = [r['username'] for r in db.execute("""SELECT DISTINCT u.username FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id
                                                    JOIN cfg_users u ON u.id=m.user_id WHERE m.tenant_id=%s AND g.role_code='OWNER' AND g.status='ACTIVE'""",
                                                 (str(tenant_id),)).fetchall()]
    entries = [store.clean(dict(r)) for r in db.execute('SELECT * FROM org_access_log WHERE tenant_id=%s ORDER BY at DESC LIMIT 10',
                                                         (str(tenant_id),)).fetchall()]
    return {'organisation': store.clean(dict(t)), 'owners': owners, 'overview': overview(db, tenant_id), 'recent_entries': entries,
            'settings': svc.tenant_settings(dict(t))}


# ---------- the person page ----------

def _membership(db, tenant_id, membership_id) -> dict:
    m = db.execute("""SELECT m.*, u.username, u.display_name, u.email, u.status AS user_status, u.mfa_enabled_at, u.last_login_at,
                             u.home_tenant_id, u.platform_roles, u.must_change_password, u.id AS uid
                        FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id WHERE m.id=%s AND m.tenant_id=%s""",
                   (str(membership_id), str(tenant_id))).fetchone()
    if not m:
        raise HTTPException(404, 'This person is not in this organisation.')
    return dict(m)


def _limit_rows(db, user_id) -> dict:
    return {r['kind']: dict(r) for r in db.execute("""SELECT * FROM risk_limits WHERE scope='USER' AND target_id=%s
                                                      AND kind IN ('MAX_ORDER_NOTIONAL','MAX_DAILY_LOSS') AND expires_at IS NULL""",
                                                   (str(user_id),)).fetchall()}


def _plain(value) -> str:
    return format(Decimal(value).normalize(), 'f')


def person(db, tenant_id, membership_id) -> dict:
    m = _membership(db, tenant_id, membership_id)
    names = {r['code']: r['name'] for r in svc.list_roles(db, tenant_id)}
    accounts = {str(r['id']): r for r in db.execute("""SELECT a.id, a.code, a.name, c.environment FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                                                       WHERE a.tenant_id=%s ORDER BY a.code""", (str(tenant_id),)).fetchall()}
    groups = {str(r['id']): r['name'] for r in db.execute('SELECT id, name FROM cfg_account_groups WHERE tenant_id=%s', (str(tenant_id),)).fetchall()}
    grants = []
    for g in db.execute("""SELECT * FROM org_grants WHERE membership_id=%s AND status IN ('PROPOSED','ACTIVE','SUSPENDED') ORDER BY created_at""",
                        (str(m['id']),)).fetchall():
        g = dict(g)
        text = cat.ROLE_TEXT.get(g['role_code'], {})
        scope = 'All accounts' if g['scope_kind'] == 'TENANT' else ', '.join(
            (accounts[str(x)]['code'] if str(x) in accounts else groups.get(str(x), 'removed')) for x in g['scope_ids'] or [])
        grants.append(store.clean(g) | {'role_name': names.get(g['role_code'], g['role_code']), 'summary': text.get('summary', ''), 'scope_text': scope})
    lim = _limit_rows(db, m['uid'])
    sessions = db.execute('SELECT count(*) AS n, max(last_seen_at) AS last FROM cfg_sessions WHERE user_id=%s AND expires_at > now()',
                          (str(m['uid']),)).fetchone()
    activity = [store.clean(dict(r)) for r in db.execute("""SELECT occurred_at AS at, action, entity, reason FROM cfg_audit_log WHERE actor=%s
                                                            ORDER BY id DESC LIMIT 30""", (m['username'],)).fetchall()]
    managed_here = str(m['home_tenant_id'] or HOME) == str(tenant_id) and not m['platform_roles']
    return {'membership_id': str(m['id']), 'username': m['username'], 'display_name': m['display_name'], 'email': m['email'],
            'kind': m['kind'], 'status': m['status'], 'title': m.get('title', ''), 'two_factor': bool(m['mfa_enabled_at']),
            'last_sign_in': m['last_login_at'], 'must_change_password': m['must_change_password'],
            'sign_in_managed_here': managed_here, 'grants': grants,
            'limits': {'max_order_value': _plain(lim['MAX_ORDER_NOTIONAL']['value']) if 'MAX_ORDER_NOTIONAL' in lim else None,
                       'max_daily_loss': _plain(lim['MAX_DAILY_LOSS']['value']) if 'MAX_DAILY_LOSS' in lim else None,
                       'live_allowed': (m.get('restrictions') or {}).get('live_allowed', True),
                       'markets': (m.get('restrictions') or {}).get('markets') or []},
            'sessions': {'active': sessions['n'], 'last_seen': sessions['last']}, 'activity': activity,
            'accounts': [{'id': k, 'code': v['code'], 'name': v['name'], 'environment': v['environment']} for k, v in accounts.items()],
            'account_groups': [{'id': k, 'name': v} for k, v in groups.items()],
            'markets': [{'code': k, 'name': MARKET_NAMES[k]} for k in MARKETS]}


def set_limits(actor: str, tenant_id, membership_id, *, max_order_value: Decimal | None, max_daily_loss: Decimal | None,
               live_allowed: bool, markets: list[str], title: str | None, reason: str) -> dict:
    from ..trading import risk
    bad = [x for x in markets if x not in MARKETS]
    if bad:
        raise HTTPException(422, f"Unknown market(s): {', '.join(bad)}.")
    with store.transaction('write') as db:
        m = _membership(db, tenant_id, membership_id)
        before = dict(m.get('restrictions') or {})
        after = {'live_allowed': bool(live_allowed), 'markets': sorted(set(markets))}
        db.execute('UPDATE org_memberships SET restrictions=%s' + (', title=%s' if title is not None else '') + ' WHERE id=%s',
                   (Jsonb(after), *([title] if title is not None else []), str(m['id'])))
        store.audit(db, actor, 'SET_RESTRICTIONS', 'membership', m['id'], before, after, reason)
        existing = _limit_rows(db, m['uid'])
    pending = []
    for kind, value in (('MAX_ORDER_NOTIONAL', max_order_value), ('MAX_DAILY_LOSS', max_daily_loss)):
        row = existing.get(kind)
        if value is None:
            if row:
                req = risk.delete_limit(actor, row['id'], f'person page: {reason}')
                if req:
                    pending.append(kind)
            continue
        data = risk.LimitIn(scope='USER', target_id=m['uid'], kind=kind, value=value, reason=f'person page: {reason}', note=f"set for {m['username']}")
        out = risk.save_limit(actor, data, row['id'] if row else None, row['version'] if row else None)
        if isinstance(out, dict) and out.get('change_request'):
            pending.append(kind)
    with store.transaction('read') as db:
        return person(db, tenant_id, membership_id) | {'waiting_for_second_person': pending}


def reset_password(actor: str, tenant_id, membership_id, temporary_password: str, reason: str) -> dict:
    from .. import operator_auth as oa
    with store.transaction('write') as db:
        m = _membership(db, tenant_id, membership_id)
        if str(m['home_tenant_id'] or HOME) != str(tenant_id) or m['platform_roles']:
            raise HTTPException(403, "This person's sign-in belongs to another organisation (or the platform): they reset it there.")
        oa.password_rules(temporary_password, m['username'])
        db.execute('UPDATE cfg_users SET password_hash=%s, must_change_password=true, failed_attempts=0, locked_until=NULL WHERE id=%s',
                   (oa.hash_password(temporary_password), str(m['uid'])))
        db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (str(m['uid']),))
        store.audit(db, actor, 'RESET_PASSWORD', 'user', m['uid'], None, {'username': m['username'], 'must_change_password': True}, reason)
    return {'username': m['username'], 'must_change_password': True}


def end_sessions(actor: str, tenant_id, membership_id, reason: str) -> dict:
    with store.transaction('write') as db:
        m = _membership(db, tenant_id, membership_id)
        n = db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (str(m['uid']),)).rowcount
        store.audit(db, actor, 'END_SESSIONS', 'user', m['uid'], None, {'ended': n}, reason)
    return {'ended': n}


def person_may_place(db, actor: str, account_id, instrument_id) -> None:
    """The person page's restrictions, at order placement: live accounts and markets. Raises 403 with the reason."""
    row = db.execute("""SELECT m.restrictions FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id JOIN cfg_accounts a ON a.tenant_id=m.tenant_id
                         WHERE u.username=%s AND a.id=%s AND m.status='ACTIVE'""", (actor, str(account_id))).fetchone()
    r = (row or {}).get('restrictions') or {}
    if not r:
        return
    if r.get('live_allowed') is False:
        env = db.execute('SELECT c.environment FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s',
                         (str(account_id),)).fetchone()
        if env and env['environment'] == 'LIVE':
            raise HTTPException(403, f'{actor} may not trade live accounts (Access › Team › {actor} › Trading limits).')
    if r.get('markets'):
        ins = db.execute('SELECT market, symbol FROM cfg_instruments WHERE id=%s', (str(instrument_id),)).fetchone()
        market = (ins or {}).get('market') or 'OTHER'
        if market not in r['markets']:
            raise HTTPException(403, f"{actor} may not trade {MARKET_NAMES.get(market, market)} ({ins['symbol'] if ins else ''}): "
                                     'allowed markets are set on their person page.')


# ---------- inbox and activity ----------

def approvals(db, tenant_id, actor: str) -> dict:
    tid = str(tenant_id)
    names = {r['code']: r['name'] for r in svc.list_roles(db, tenant_id)}
    grants = [store.clean(dict(r)) | {'role_name': names.get(r['role_code'], r['role_code'])} for r in db.execute(
        """SELECT g.*, u.username, u.display_name FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN cfg_users u ON u.id=m.user_id
           WHERE g.tenant_id=%s AND g.status='PROPOSED' ORDER BY g.created_at""", (tid,)).fetchall()]
    consents = [store.clean(dict(r)) for r in db.execute("SELECT * FROM org_consents WHERE tenant_id=%s AND status='REQUESTED' ORDER BY created_at",
                                                         (tid,)).fetchall()]
    selfs = [store.clean(dict(r)) for r in db.execute('SELECT * FROM org_self_approvals WHERE tenant_id=%s AND reviewed_at IS NULL ORDER BY at DESC LIMIT 100',
                                                      (tid,)).fetchall()]
    return {'grants': grants, 'consents': consents, 'self_approvals': selfs, 'count': len(grants) + len(consents) + len(selfs), 'you': actor}


ACCESS_ENTITIES = ('organisation', 'membership', 'grant', 'user', 'role', 'sod_rule', 'invite', 'delegation', 'consent', 'settings')


def activity(db, tenant_id, limit: int = 200) -> list[dict]:
    rows = db.execute("""SELECT occurred_at AS at, actor, action, entity, entity_id, reason FROM cfg_audit_log
                          WHERE tenant_id=%s AND entity = ANY(%s) ORDER BY id DESC LIMIT %s""", (str(tenant_id), list(ACCESS_ENTITIES), limit)).fetchall()
    entries = db.execute("""SELECT at, actor, 'PLATFORM_' || action AS action, 'organisation' AS entity, tenant_id::text AS entity_id, reason
                             FROM org_access_log WHERE tenant_id=%s ORDER BY at DESC LIMIT %s""", (str(tenant_id), limit)).fetchall()
    out = sorted([dict(r) for r in rows] + [dict(r) for r in entries], key=lambda r: r['at'], reverse=True)[:limit]
    return [store.clean(r) for r in out]
