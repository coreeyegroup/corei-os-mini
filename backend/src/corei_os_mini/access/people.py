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
                        plan: str, live_trading: bool, family: bool, max_people: int | None, base_url: str = '') -> dict:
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
    if invite:   # 1.38.0 (L1, L9): a link as well as the code, e-mailed to the owner when e-mail is set up
        from . import manage
        inv = manage.invite(actor, t['id'], purpose='JOIN', role_code='OWNER', days=14, note=f'owner of {name}', email=owner_email,
                            name=owner_name or owner_username, scope={'login': owner_username.strip().lower()} if owner_username else None,
                            base_url=base_url)
        out |= {'invitation_code': inv.get('code'), 'invitation_link': inv.get('link'), 'emailed': inv.get('emailed'), 'email': owner_email}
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


PERSON_LIMITS = {'max_order_value': 'MAX_ORDER_NOTIONAL', 'max_daily_loss': 'MAX_DAILY_LOSS', 'max_order_qty': 'MAX_ORDER_QTY',
                 'max_position_qty': 'MAX_POSITION_QTY', 'max_trades_per_day': 'MAX_TRADES_PER_DAY', 'max_open_positions': 'MAX_OPEN_POSITIONS',
                 'max_gross_exposure': 'MAX_GROSS_EXPOSURE'}


def _limit_rows(db, user_id) -> dict:
    return {r['kind']: dict(r) for r in db.execute("""SELECT * FROM risk_limits WHERE scope='USER' AND target_id=%s
                                                      AND kind = ANY(%s) AND expires_at IS NULL""",
                                                   (str(user_id), list(PERSON_LIMITS.values()))).fetchall()}


def _plain(value) -> str:
    return format(Decimal(value).normalize(), 'f')


def person(db, tenant_id, membership_id) -> dict:
    m = _membership(db, tenant_id, membership_id)
    base_currency = (db.execute('SELECT base_currency FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone() or {}).get('base_currency') or 'USD'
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
            'limits': {**{k: (_plain(lim[v]['value']) if v in lim else None) for k, v in PERSON_LIMITS.items()},
                       'live_allowed': (m.get('restrictions') or {}).get('live_allowed', True),
                       'markets': (m.get('restrictions') or {}).get('markets') or [],
                       'instruments': (m.get('restrictions') or {}).get('instruments') or [],
                       'hours': (m.get('restrictions') or {}).get('hours'),
                       'account_limits': (m.get('restrictions') or {}).get('account_limits') or {},
                       'limit_currency': (m.get('restrictions') or {}).get('limit_currency') or base_currency,
                       'require_two_factor': bool((m.get('restrictions') or {}).get('require_mfa'))},
            'sessions': {'active': sessions['n'], 'last_seen': sessions['last']}, 'activity': activity,
            'accounts': [{'id': k, 'code': v['code'], 'name': v['name'], 'environment': v['environment']} for k, v in accounts.items()],
            'account_groups': [{'id': k, 'name': v} for k, v in groups.items()],
            'markets': [{'code': k, 'name': MARKET_NAMES[k]} for k in MARKETS]}


def set_limits(actor: str, tenant_id, membership_id, *, limits: dict, live_allowed: bool, markets: list[str], title: str | None, reason: str,
               instruments: list[str] | None = None, hours: dict | None = None, account_limits: dict | None = None,
               limit_currency: str | None = None) -> dict:
    """1.38.0 (T13/T14): the person's own risk limits (USER scope — the risk engine enforces them on every order they
    place), plus restrictions checked at placement: live accounts, markets, instruments, trading hours and per-account
    (or live-only / paper-only) order caps in a chosen currency."""
    from ..trading import risk
    bad = [x for x in markets if x not in MARKETS]
    if bad:
        raise HTTPException(422, f"Unknown market(s): {', '.join(bad)}.")
    unknown = [k for k in limits if k not in PERSON_LIMITS]
    if unknown:
        raise HTTPException(422, f"Unknown limit(s): {', '.join(unknown)}.")
    if hours:
        for k in ('start', 'end'):
            if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', str(hours.get(k, ''))):
                raise HTTPException(422, 'Trading hours are HH:MM from and to (24-hour clock).')
        if any(d not in range(7) for d in hours.get('days') or []):
            raise HTTPException(422, 'Trading days are 0 (Monday) to 6 (Sunday).')
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(hours.get('tz') or 'UTC')
        except Exception:  # noqa: BLE001 - any bad zone name
            raise HTTPException(422, f"Unknown time zone {hours.get('tz')}.") from None
    clean_accounts = {}
    for key, caps in (account_limits or {}).items():
        caps = {k: str(Decimal(str(v))) for k, v in (caps or {}).items() if k in ('max_order_qty', 'max_order_value') and v not in (None, '')}
        if any(Decimal(v) <= 0 for v in caps.values()):
            raise HTTPException(422, 'Per-account caps must be above zero.')
        if caps:
            clean_accounts[str(key)] = caps
    with store.transaction('write') as db:
        m = _membership(db, tenant_id, membership_id)
        for key in clean_accounts:
            if key not in ('LIVE', 'PAPER') and not db.execute('SELECT 1 FROM cfg_accounts WHERE id::text=%s AND tenant_id=%s', (key, str(tenant_id))).fetchone():
                raise HTTPException(422, 'A per-account cap names an account outside this organisation.')
        before = dict(m.get('restrictions') or {})
        after = before | {'live_allowed': bool(live_allowed), 'markets': sorted(set(markets)),
                          'instruments': sorted({i.strip().upper() for i in instruments or [] if i.strip()}),
                          'hours': hours or None, 'account_limits': clean_accounts, 'limit_currency': (limit_currency or '').upper() or None}
        db.execute('UPDATE org_memberships SET restrictions=%s' + (', title=%s' if title is not None else '') + ' WHERE id=%s',
                   (Jsonb(after), *([title] if title is not None else []), str(m['id'])))
        store.audit(db, actor, 'SET_RESTRICTIONS', 'membership', m['id'], before, after, reason)
        existing = _limit_rows(db, m['uid'])
    pending = []
    for key, kind in PERSON_LIMITS.items():
        if key not in limits:
            continue
        value, row = limits[key], existing.get(kind)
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


def org_may_place(db, account_id) -> None:
    """1.40.0 (DEC-192): an organisation's own order switch (Access › Settings › Order sending). The platform's master switch
    still applies on top; this one lets a customer stop only their own orders, at once."""
    row = db.execute("""SELECT t.name, t.settings->'orders_paused' AS paused, c.environment FROM cfg_accounts a JOIN org_tenants t ON t.id=a.tenant_id
                         JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s""", (str(account_id),)).fetchone()
    if row and (row['paused'] or {}).get(row['environment']):
        raise HTTPException(403, f"{row['name']} has stopped its own {row['environment']} orders (Access › Settings › Order sending).")


def person_may_place(db, actor: str, account_id, instrument_id, *, quantity: Decimal | None = None, price: Decimal | None = None,
                     at=None) -> None:
    """The person page's restrictions, at order placement: live accounts, markets, instruments, trading hours (in the
    governed order time `at`) and per-account caps. Raises 403 with the reason; a cap that cannot be compared (no price,
    no exchange rate) blocks rather than passes."""
    row = db.execute("""SELECT m.restrictions FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id JOIN cfg_accounts a ON a.tenant_id=m.tenant_id
                         WHERE u.username=%s AND a.id=%s AND m.status='ACTIVE'""", (actor, str(account_id))).fetchone()
    r = (row or {}).get('restrictions') or {}
    if not r:
        return
    page = f'Access › Team › {actor} › Trading limits'
    acc = db.execute('SELECT c.environment, a.base_currency FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s',
                     (str(account_id),)).fetchone() or {}
    if r.get('live_allowed') is False and acc.get('environment') == 'LIVE':
        raise HTTPException(403, f'{actor} may not trade live accounts ({page}).')
    ins = db.execute('SELECT market, symbol, quote_currency, contract_size FROM cfg_instruments WHERE id=%s', (str(instrument_id),)).fetchone() or {}
    if r.get('markets'):
        market = ins.get('market') or 'OTHER'
        if market not in r['markets']:
            raise HTTPException(403, f"{actor} may not trade {MARKET_NAMES.get(market, market)} ({ins.get('symbol', '')}): "
                                     'allowed markets are set on their person page.')
    if r.get('instruments') and (ins.get('symbol') or '').upper() not in r['instruments']:
        raise HTTPException(403, f"{actor} may trade only {', '.join(r['instruments'][:8])}{'…' if len(r['instruments']) > 8 else ''} ({page}).")
    hours = r.get('hours')
    if hours and at is not None:
        from zoneinfo import ZoneInfo
        local = at.astimezone(ZoneInfo(hours.get('tz') or 'UTC'))
        hhmm = local.strftime('%H:%M')
        days = hours.get('days')
        inside = (hours['start'] <= hhmm < hours['end']) if hours['start'] <= hours['end'] else (hhmm >= hours['start'] or hhmm < hours['end'])
        if (days and local.weekday() not in days) or not inside:
            raise HTTPException(403, f"{actor} may trade only {hours['start']}–{hours['end']} {hours.get('tz') or 'UTC'}"
                                     f"{' on the chosen days' if days else ''} ({page}).")
    caps = r.get('account_limits') or {}
    for key in (str(account_id), acc.get('environment')):
        cap = caps.get(key or '')
        if not cap:
            continue
        where = 'this account' if key == str(account_id) else f"{(key or '').lower()} accounts"
        if cap.get('max_order_qty') and quantity is not None and Decimal(quantity) > Decimal(cap['max_order_qty']):
            raise HTTPException(403, f"{actor}'s order size on {where} is at most {cap['max_order_qty']} ({page}).")
        if cap.get('max_order_value') and quantity is not None:
            if price is None:
                raise HTTPException(403, f"{actor}'s orders on {where} are capped by value: give a limit price so the value is known ({page}).")
            value = Decimal(quantity) * Decimal(price) * Decimal(str(ins.get('contract_size') or 1))
            ccy, want = (ins.get('quote_currency') or acc.get('base_currency') or ''), (r.get('limit_currency') or ins.get('quote_currency') or '')
            if ccy and want and ccy != want:
                from ..trading.common import fx_rate
                rate = fx_rate(db, ccy, want)
                if rate is None:
                    raise HTTPException(403, f'No {ccy}→{want} rate to compare this order with {actor}\'s cap on {where} ({page}).')
                value = value * rate
            if value > Decimal(cap['max_order_value']):
                raise HTTPException(403, f"{actor}'s order value on {where} is at most {cap['max_order_value']} {want} "
                                         f"(this order ≈ {value.quantize(Decimal('1'))} {want}; {page}).")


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


ACCESS_ENTITIES = ('organisation', 'membership', 'grant', 'user', 'role', 'sod_rule', 'invite', 'delegation', 'consent', 'settings', 'group')
ACTIVITY_KINDS = {'SIGN_IN': "a.entity='user' AND a.action = ANY(%(signin)s)",
                  'ROLES': "a.entity IN ('grant','role','sod_rule','consent')",
                  'PEOPLE': "(a.entity IN ('membership','invite','group','delegation') OR (a.entity='user' AND NOT a.action = ANY(%(signin)s)))",
                  'SETTINGS': "a.entity IN ('organisation','settings')"}


def activity(db, tenant_id, limit: int = 200, *, since=None, until=None, person: str | None = None, kind: str | None = None,
             offset: int = 0) -> list[dict]:
    """1.38.0 (Y1-Y4): access changes in this organisation and the sign-ins (good and failed) of its people, with filters
    by date, person and kind, and paging. Platform entries are included in the full list."""
    from .manage import SIGN_IN_ACTIONS
    args = {'t': str(tenant_id), 'ents': list(ACCESS_ENTITIES), 'signin': list(SIGN_IN_ACTIONS), 'since': since, 'until': until,
            'person': (person or '').strip().lower() or None, 'limit': limit, 'offset': offset}
    where = ["""(a.tenant_id=%(t)s AND a.entity = ANY(%(ents)s) OR (a.entity='user' AND a.action = ANY(%(signin)s) AND a.entity_id IN
                 (SELECT u.id::text FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id WHERE m.tenant_id=%(t)s)))"""]
    if since:
        where.append('a.occurred_at >= %(since)s')
    if until:
        where.append('a.occurred_at < %(until)s')
    if args['person']:
        where.append("""(lower(a.actor)=%(person)s OR a.entity_id IN (SELECT u.id::text FROM cfg_users u WHERE u.username=%(person)s)
                        OR a.entity_id IN (SELECT m.id::text FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id WHERE u.username=%(person)s))""")
    if kind in ACTIVITY_KINDS:
        where.append(ACTIVITY_KINDS[kind])
    rows = db.execute(f"""SELECT a.occurred_at AS at, a.actor, a.action, a.entity, a.entity_id, a.reason, a.after_state,
                                 (SELECT u.username FROM cfg_users u WHERE a.entity='user' AND u.id::text=a.entity_id) AS subject_user,
                                 (SELECT u.username FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id WHERE a.entity='membership'
                                    AND m.id::text=a.entity_id) AS subject_member
                            FROM cfg_audit_log a WHERE {' AND '.join(where)} ORDER BY a.id DESC LIMIT %(limit)s OFFSET %(offset)s""", args).fetchall()
    out = []
    for r in rows:
        r = dict(r)
        a = r.pop('after_state') or {}
        if isinstance(a, str):
            import json
            a = json.loads(a)
        r['subject'] = r.pop('subject_user') or r.pop('subject_member', None) or ''
        r.pop('subject_member', None)
        r['ip'] = a.get('ip', '') if isinstance(a, dict) else ''
        r['kind'] = ('SIGN_IN' if r['entity'] == 'user' and r['action'] in SIGN_IN_ACTIONS else 'ROLES' if r['entity'] in ('grant', 'role', 'sod_rule', 'consent')
                     else 'SETTINGS' if r['entity'] in ('organisation', 'settings') else 'PEOPLE')
        out.append(r)
    if not kind and not person and not offset:
        entries = db.execute("""SELECT at, actor, 'PLATFORM_' || action AS action, 'organisation' AS entity, tenant_id::text AS entity_id, reason
                                 FROM org_access_log WHERE tenant_id=%s AND (%s::timestamptz IS NULL OR at >= %s) AND (%s::timestamptz IS NULL OR at < %s)
                                 ORDER BY at DESC LIMIT %s""", (str(tenant_id), since, since, until, until, limit)).fetchall()
        out = sorted(out + [dict(e) | {'subject': '', 'ip': '', 'kind': 'PLATFORM'} for e in entries], key=lambda r: r['at'], reverse=True)[:limit]
    return [store.clean(r) for r in out]
