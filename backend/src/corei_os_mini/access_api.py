"""Access API (1.33.0, DEC-182): organisations, members, roles, grants, delegations, settings, the developer (platform)
console and sign-up.

Why it exists: one HTTP surface for the access model, for every screen and for automation.
Purpose: /api/access/me, /switch, /decide, /catalogue; organisation administration (members, roles, grants, separation of
duties, reviews, delegations, settings, notices, consents, self-approval reviews, invitations); /platform/* for the
developer login (organisations, settings, jurisdictions, platform roles, users, access log, consent requests);
/signup (public, only when an onboarding mode allows it).
Must never: act without the permission the action needs in the current organisation; let a non-platform person read
another organisation; return a password hash, invitation code (after creation) or broker secret.
Dependencies: access.service, access.decide, access.catalogue, operator_auth. Consumers: the UI (Access view, switcher).
Architectural position: API layer.
"""
from __future__ import annotations

from decimal import Decimal

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import config_store as store
from .access import catalogue as cat
from .access import decide as dec
from .access import service as svc
from .access.context import HOME
from .operator_auth import COOKIE, Principal, _token_hash, current_user, mutation_guard  # noqa: F401 - re-exported to access_manage_api

router = APIRouter(prefix='/api/access', tags=['access'])


def _j(x):
    return store.clean(x)


class Ctx:
    def __init__(self, principal: Principal, user: dict, tenant_id: UUID, resolved: dict):
        self.p, self.user, self.tenant_id, self.r = principal, user, tenant_id, resolved

    @property
    def actor(self) -> str:
        return self.p.username

    def need(self, *perms: str) -> None:
        if not any(p in self.r['permissions'] for p in perms):
            raise HTTPException(403, f"This needs the permission {' or '.join(perms)} in this organisation.")


def ctx(user: Principal = Depends(current_user)) -> Ctx:
    tenant = getattr(user, 'tenant_id', None) or HOME
    with store.transaction('read') as db:
        row = db.execute('SELECT * FROM cfg_users WHERE username=%s', (user.username,)).fetchone()
        u = dict(row) if row else {'id': user.user_id, 'username': user.username, 'roles': sorted(user.roles), 'platform_roles': []}
        if not row:   # a principal supplied by tests or automation: its roles count in HOME
            u['roles'] = sorted(user.roles)
        r = svc.resolve(db, u, tenant)
    return Ctx(user, u, UUID(str(tenant)), r)


def _need(*perms: str):
    def dep(c: Ctx = Depends(ctx)) -> Ctx:
        c.need(*perms)
        return c
    return dep


def _is_platform(c: Ctx, *perms: str) -> bool:
    """A platform role holding one of the permissions, or — while Platform › Settings › home_admins_are_platform is on —
    an administrator of the home organisation (the original firm's administrators run the platform)."""
    have = cat.platform_perms(c.user.get('platform_roles'))
    home_admin = str(c.tenant_id) == str(HOME) and 'ADMIN' in (c.user.get('roles') or []) and _home_admins_platform()
    return home_admin or any(p in have for p in perms)


def _platform(*perms: str):
    def dep(c: Ctx = Depends(ctx)) -> Ctx:
        if not _is_platform(c, *perms):
            raise HTTPException(403, 'This is a platform (developer) action.')
        return c
    return dep


def _home_admins_platform() -> bool:
    with store.transaction('read') as db:
        return bool(svc._setting(db, 'home_admins_are_platform', True))


# ---------- me, switch, decide, catalogue ----------

@router.get('/me')
def me(response: Response, c: Ctx = Depends(ctx)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        orgs = [dict(r) for r in db.execute("""SELECT t.id, t.code, t.name, t.kind, t.status, m.kind AS membership FROM org_memberships m
                                               JOIN org_tenants t ON t.id=m.tenant_id WHERE m.user_id=%s AND m.status='ACTIVE' ORDER BY t.kind, t.name""",
                                            (str(c.user['id']),)).fetchall()]
        if c.user.get('roles') and not any(str(o['id']) == str(HOME) for o in orgs):
            h = db.execute('SELECT id, code, name, kind, status FROM org_tenants WHERE id=%s', (str(HOME),)).fetchone()
            orgs.insert(0, dict(h) | {'membership': 'MEMBER'})
        notices = db.execute('SELECT count(*) AS n FROM org_notices WHERE tenant_id=%s AND read_at IS NULL', (str(c.tenant_id),)).fetchone()['n'] \
            if 'org.notices.read' in c.r['permissions'] else 0
        # 1.35.1: the person's own sign-in facts for My account (never a secret: no hash, no key, no session token).
        u = db.execute("""SELECT display_name, email, mfa_enabled_at, last_login_at, must_change_password FROM cfg_users WHERE id=%s""",
                       (str(c.user['id']),)).fetchone()
        s = db.execute('SELECT count(*) AS n, max(last_seen_at) AS last FROM cfg_sessions WHERE user_id=%s AND expires_at > now()',
                       (str(c.user['id']),)).fetchone()
        account = {'display_name': u['display_name'], 'email': u['email'], 'two_factor': bool(u['mfa_enabled_at']),
                   'last_sign_in': u['last_login_at'], 'must_change_password': u['must_change_password'],
                   'sessions': {'active': s['n'], 'last_seen': s['last']}} if u else {}
        mem = db.execute("SELECT id FROM org_memberships WHERE user_id=%s AND tenant_id=%s AND status='ACTIVE'", (str(c.user['id']), str(c.tenant_id))).fetchone()
    t = c.r['tenant'] or {}
    return _j({'username': c.actor, 'tenant': {k: t.get(k) for k in ('id', 'code', 'name', 'kind', 'status', 'jurisdiction', 'base_currency')},
               'settings': svc.tenant_settings(t) if t else {}, 'organisations': orgs, 'platform_roles': c.r['platform_roles'],
               'via_platform': c.r['via_platform'], 'permissions': sorted(c.r['permissions']), 'classic_roles': sorted(c.r['legacy']),
               'duty_permissions': sorted(c.r.get('fine', ())), 'granted_classic_roles': sorted(c.r.get('classic_roles', ())),
               'grants': c.r['grants'], 'unread_notices': notices, 'account': account, 'membership_id': str(mem['id']) if mem else None,
               'platform': bool(c.r['platform_roles']) or (str(c.tenant_id) == str(HOME) and 'ADMIN' in (c.user.get('roles') or []))})


class MayIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    items: list[tuple[str, str]] = Field(max_length=200)


@router.post('/may')
def may(payload: MayIn, response: Response, user: Principal = Depends(current_user)):
    """1.48.0 (AC-03): which of these actions the server would accept from this person in this organisation: the
    endpoint's own permission check, asked in advance so buttons follow it. Read-only; nothing is changed."""
    response.headers['Cache-Control'] = 'no-store'
    from .access import routes as access_routes
    classic = user.roles if user.classic_roles is None else user.classic_roles
    return {'items': access_routes.may([(m, p) for m, p in payload.items], user.fine_permissions, frozenset(classic))}


class SwitchIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    tenant_id: UUID
    reason: str = Field('', max_length=500)
    emergency: bool = False


@router.post('/switch')
def switch(payload: SwitchIn, request: Request, c: Ctx = Depends(ctx)):
    return _j(svc.switch(c.user, payload.tenant_id, _token_hash(request.cookies.get(COOKIE, '')), payload.reason, payload.emergency))


@router.get('/decide')
def decide(permission: str, account_id: UUID | None = None, c: Ctx = Depends(ctx)):
    with store.transaction('read') as db:
        return dec.decide(db, c.user, c.tenant_id, permission, account_id)


@router.get('/endpoints')
def endpoints(c: Ctx = Depends(ctx)):
    """1.34.0 (DEC-183): the permission each endpoint needs, the classic roles that could always call it, and whether
    you may call it now — so an administrator sees exactly what a role grants."""
    from .access import routes as access_routes
    fine, classic = c.r.get('fine', frozenset()), c.r.get('classic_roles', frozenset())
    from .access import gate
    import re as _re
    plat = bool(c.r.get('platform_roles')) or str(c.tenant_id) == str(HOME)
    # 1.40.0: the platform gate counts too (it said "yes" to every action for a customer owner)
    walled = _re.compile(r'^/api/(infra|admin/db)(/|$)|^/api/access/platform/|^/api/admin/(users|user-account-options)')
    walled_writes = _re.compile(r'^/api/(md|bridge)/')
    rows = []
    for row in access_routes.routes_table():
        p = row['permission'] or ''
        mine = p == access_routes.AUTH or any(x in fine for x in p.split('|')) or bool(classic & set(row['classic']))
        if mine and not plat and (gate.platform_only(row['method'], row['path']) or walled.search(row['path'])
                                  or (row['method'] != 'GET' and walled_writes.search(row['path']))):
            mine = False
        rows.append(row | {'you': mine, 'platform_only': bool(gate.platform_only(row['method'], row['path']) or walled.search(row['path']))})
    return _j({'items': rows, 'count': len(rows), 'unmapped': sum(1 for r in rows if not r['permission'])})


@router.get('/catalogue')
def catalogue(_: Ctx = Depends(ctx)):
    with store.transaction('read') as db:
        return _j(cat.public() | {'jurisdictions': [dict(r) for r in db.execute('SELECT * FROM org_jurisdictions ORDER BY code').fetchall()],
                                  'duty_set_roles': svc._setting(db, 'duty_sets', {})})


# ---------- organisation administration ----------

@router.get('/members')
def members(c: Ctx = Depends(_need('org.view'))):
    with store.transaction('read') as db:
        return {'items': svc.list_members(db, c.tenant_id)}


class MemberIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(pattern=r'^[A-Za-z0-9._@-]{3,80}$')
    display_name: str | None = Field(None, max_length=120)
    password: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=200)
    role_code: str | None = None
    kind: Literal['OWNER', 'MEMBER'] = 'MEMBER'


@router.post('/members', status_code=201)
def add_member(payload: MemberIn, c: Ctx = Depends(_need('org.members.manage'))):
    return _j(svc.add_member(c.actor, c.tenant_id, **payload.model_dump()))


class StatusIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: Literal['ACTIVE', 'SUSPENDED', 'ENDED']
    reason: str = Field(min_length=3, max_length=500)


@router.post('/members/{membership_id}/status')
def member_status(membership_id: UUID, payload: StatusIn, c: Ctx = Depends(_need('org.members.manage'))):
    return _j(svc.set_member_status(c.actor, c.tenant_id, membership_id, payload.status, payload.reason))


@router.get('/roles')
def roles(c: Ctx = Depends(_need('org.view'))):
    with store.transaction('read') as db:
        t = c.r['tenant'] or {}
        offered = (svc._setting(db, 'duty_sets', {}) or {}).get(svc.tenant_settings(t).get('duty_set') if t else 'FULL')
        return {'items': svc.list_roles(db, c.tenant_id), 'duty_set': svc.tenant_settings(t).get('duty_set') if t else None, 'offered': offered}


class RoleIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=2, max_length=80)
    description: str = Field('', max_length=500)
    permissions: list[str] = Field(default_factory=list, max_length=200)
    version: int | None = None


@router.put('/roles/{code}')
def save_role(code: str, payload: RoleIn, c: Ctx = Depends(_need('org.roles.manage'))):
    if not code.isupper() or not 2 <= len(code) <= 41:
        raise HTTPException(422, 'Role codes are upper case (letters, digits, _), 2–41 characters.')
    return _j(svc.save_role(c.actor, c.tenant_id, code, payload.name, payload.description, payload.permissions, payload.version))


@router.delete('/roles/{code}', status_code=204)
def delete_role(code: str, c: Ctx = Depends(_need('org.roles.manage'))):
    svc.delete_role(c.actor, c.tenant_id, code)
    return Response(status_code=204)


class GrantIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    membership_id: UUID
    role_code: str
    scope_kind: Literal['TENANT', 'GROUP', 'ACCOUNT'] = 'TENANT'
    scope_ids: list[UUID] = Field(default_factory=list, max_length=500)
    ends_at: datetime | None = None
    reason: str = Field('', max_length=500)


@router.post('/grants', status_code=201)
def propose_grant(payload: GrantIn, c: Ctx = Depends(_need('org.grants.propose', 'org.members.manage'))):
    return _j(svc.propose_grant(c.actor, c.tenant_id, **payload.model_dump()))


class DecideIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    approve: bool
    note: str = Field('', max_length=500)


@router.post('/grants/{grant_id}/decision')
def decide_grant(grant_id: UUID, payload: DecideIn, c: Ctx = Depends(_need('org.grants.approve'))):
    return _j(svc.decide_grant(c.actor, c.tenant_id, grant_id, payload.approve, payload.note))


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=3, max_length=500)


@router.post('/grants/{grant_id}/end')
def end_grant(grant_id: UUID, payload: ReasonIn, c: Ctx = Depends(_need('org.members.manage', 'org.reviews.decide'))):
    return _j(svc.end_grant(c.actor, c.tenant_id, grant_id, payload.reason))


@router.get('/sod')
def sod(c: Ctx = Depends(_need('org.view'))):
    with store.transaction('read') as db:
        return {'items': svc.list_sod(db, c.tenant_id)}


class SodIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    role_a: str
    role_b: str
    mode: Literal['BLOCK', 'WARN', 'COMPENSATE']
    note: str = Field('', max_length=300)
    platform: bool = False


@router.post('/sod', status_code=201)
def add_sod(payload: SodIn, c: Ctx = Depends(_need('org.sod.manage'))):
    if payload.platform and not _is_platform(c, 'platform.settings.edit'):
        raise HTTPException(403, 'Platform minimum rules are set by the platform.')
    return _j(svc.save_sod(c.actor, c.tenant_id, payload.role_a, payload.role_b, payload.mode, payload.note, payload.platform))


@router.delete('/sod/{rule_id}', status_code=204)
def del_sod(rule_id: UUID, c: Ctx = Depends(_need('org.sod.manage'))):
    svc.delete_sod(c.actor, c.tenant_id, rule_id, 'platform.settings.edit' in c.r['permissions'])
    return Response(status_code=204)


@router.get('/reviews')
def reviews(c: Ctx = Depends(_need('org.reviews.decide', 'org.members.manage'))):
    with store.transaction('read') as db:
        return {'items': svc.reviews_due(db, c.tenant_id)}


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    keep: bool
    note: str = Field('', max_length=500)


@router.post('/reviews/{grant_id}')
def review(grant_id: UUID, payload: ReviewIn, c: Ctx = Depends(_need('org.reviews.decide'))):
    return _j(svc.decide_review(c.actor, c.tenant_id, grant_id, payload.keep, payload.note))


class DelegationIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str
    account_ids: list[UUID] = Field(min_length=1, max_length=100)
    access: Literal['VIEW', 'TRADE']
    ends_at: datetime | None = None
    reason: str = Field('', max_length=500)


@router.post('/delegations', status_code=201)
def delegation(payload: DelegationIn, c: Ctx = Depends(_need('org.delegations.manage'))):
    return _j(svc.delegate(c.actor, c.tenant_id, **payload.model_dump()))


@router.get('/settings')
def settings(c: Ctx = Depends(_need('org.view'))):
    t = c.r['tenant'] or {}
    with store.transaction('read') as db:
        j = db.execute('SELECT * FROM org_jurisdictions WHERE code=%s', (t.get('jurisdiction'),)).fetchone()
        from .operator_auth import password_min
        return _j({'organisation': t, 'effective': svc.tenant_settings(t), 'jurisdiction': dict(j) if j else None,
                   'transparency': svc.transparency(db, t), 'ceilings': svc._setting(db, 'ceilings', {}), 'password_min': password_min()})


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    settings: dict = Field(default_factory=dict)
    name: str | None = Field(None, max_length=120)
    jurisdiction: str | None = None
    registration: dict | None = None
    base_currency: str | None = Field(None, pattern=r'^[A-Z]{3,5}$')
    reason: str = Field(min_length=3, max_length=500)


@router.put('/settings')
def put_settings(payload: SettingsIn, c: Ctx = Depends(_need('org.settings.edit'))):
    out = svc.put_tenant_settings(c.actor, c.tenant_id, payload.settings, payload.reason) if payload.settings else None
    changes = {k: v for k, v in (('name', payload.name), ('jurisdiction', payload.jurisdiction), ('registration', payload.registration),
                                 ('base_currency', payload.base_currency)) if v is not None}
    if changes:
        out = svc.update_tenant(c.actor, c.tenant_id, changes, payload.reason)
    return _j(out or {})


@router.get('/notices')
def notices(c: Ctx = Depends(_need('org.notices.read', 'org.view'))):
    with store.transaction('update') as db:
        rows = [dict(r) for r in db.execute('SELECT * FROM org_notices WHERE tenant_id=%s ORDER BY at DESC LIMIT 200', (str(c.tenant_id),)).fetchall()]
        if 'org.notices.read' in c.r['permissions']:
            db.execute('UPDATE org_notices SET read_by=%s, read_at=now() WHERE tenant_id=%s AND read_at IS NULL', (c.actor, str(c.tenant_id)))
        log = [dict(r) for r in db.execute('SELECT * FROM org_access_log WHERE tenant_id=%s ORDER BY at DESC LIMIT 200', (str(c.tenant_id),)).fetchall()]
        consents = [dict(r) for r in db.execute('SELECT * FROM org_consents WHERE tenant_id=%s ORDER BY created_at DESC LIMIT 50', (str(c.tenant_id),)).fetchall()]
        selfs = [dict(r) for r in db.execute('SELECT * FROM org_self_approvals WHERE tenant_id=%s ORDER BY at DESC LIMIT 100', (str(c.tenant_id),)).fetchall()]
    return _j({'items': rows, 'access_log': log, 'consents': consents, 'self_approvals': selfs})


@router.post('/consents/{consent_id}/decision')
def consent_decision(consent_id: UUID, payload: DecideIn, c: Ctx = Depends(_need('org.consents.decide'))):
    return _j(svc.decide_consent(c.actor, c.tenant_id, consent_id, payload.approve))


@router.post('/self-approvals/{item_id}/review')
def self_review(item_id: UUID, c: Ctx = Depends(_need('org.reviews.decide', 'risk.approve'))):
    return _j(svc.review_self_approval(c.actor, c.tenant_id, item_id))


class InviteIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    purpose: Literal['JOIN', 'NEW_FIRM', 'NEW_INDIVIDUAL'] = 'JOIN'
    role_code: str | None = None
    days: int = Field(7, ge=1, le=90)
    note: str = Field('', max_length=300)
    email: str | None = Field(None, max_length=200)          # 1.38.0: e-mailed with a link when e-mail is set up
    name: str = Field('', max_length=120)
    access: Literal['VIEW', 'TRADE'] | None = None          # 1.38.0: a family / delegate invitation shares these accounts
    account_ids: list[UUID] = Field(default_factory=list, max_length=100)
    ends_at: datetime | None = None
    login: str | None = Field(None, pattern=r'^[A-Za-z0-9._@-]{3,80}$')   # 1.40.0: the login the person must use (optional)


def base_url(request: Request) -> str:
    import os
    return os.getenv('COREI_PUBLIC_URL', '').rstrip('/') or str(request.base_url).rstrip('/')


@router.post('/invites', status_code=201)
def invite(payload: InviteIn, request: Request, c: Ctx = Depends(ctx)):
    from .access import manage
    scope = {'access': payload.access, 'accounts': [str(a) for a in payload.account_ids],
             'ends_at': payload.ends_at.isoformat() if payload.ends_at else None} if payload.access else {}
    if payload.login:
        scope['login'] = payload.login.lower()
    scope = scope or None
    if payload.purpose == 'JOIN':
        c.need('org.delegations.manage' if payload.access else 'org.members.manage')
        if payload.access and not payload.account_ids:
            raise HTTPException(422, 'Choose the accounts to share.')
        return _j(manage.invite(c.actor, c.tenant_id, purpose='JOIN', role_code=None if payload.access else payload.role_code, days=payload.days,
                                note=payload.note, email=payload.email, name=payload.name, scope=scope, base_url=base_url(request)))
    if not _is_platform(c, 'platform.tenants.manage'):
        raise HTTPException(403, 'Invitations to create an organisation come from the platform.')
    return _j(manage.invite(c.actor, None, purpose=payload.purpose, role_code=None, days=payload.days, note=payload.note, email=payload.email,
                            name=payload.name, scope=None, base_url=base_url(request)))


# ---------- 1.35.0 (DEC-184): task-first screens ----------

@router.get('/overview')
def org_overview(c: Ctx = Depends(_need('org.view'))):
    from .access import people
    with store.transaction('read') as db:
        return _j(people.overview(db, c.tenant_id) | {'organisation': {k: (c.r['tenant'] or {}).get(k) for k in ('id', 'name', 'kind', 'code')}})


@router.get('/people/{membership_id}')
def person_page(membership_id: UUID, c: Ctx = Depends(_need('org.view'))):
    from .access import people
    with store.transaction('read') as db:
        return _j(people.person(db, c.tenant_id, membership_id))


Amount = Field(None, gt=0, max_digits=24, decimal_places=4)


class HoursIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    start: str = Field(pattern=r'^\d\d:\d\d$')
    end: str = Field(pattern=r'^\d\d:\d\d$')
    tz: str = Field('UTC', max_length=60)
    days: list[int] = Field(default_factory=list, max_length=7)


class LimitsIn(BaseModel):
    """1.38.0 (T13/T14): every person limit; a field left out keeps its value, null removes it."""
    model_config = ConfigDict(extra='forbid')
    max_order_value: Decimal | None = Amount
    max_daily_loss: Decimal | None = Amount
    max_order_qty: Decimal | None = Amount
    max_position_qty: Decimal | None = Amount
    max_trades_per_day: Decimal | None = Amount
    max_open_positions: Decimal | None = Amount
    max_gross_exposure: Decimal | None = Amount
    live_allowed: bool = True
    markets: list[str] = Field(default_factory=list, max_length=20)
    instruments: list[str] = Field(default_factory=list, max_length=500)
    hours: HoursIn | None = None
    account_limits: dict[str, dict[str, Decimal | None]] = Field(default_factory=dict, max_length=200)
    limit_currency: str | None = Field(None, pattern=r'^[A-Z]{3,5}$')
    title: str | None = Field(None, max_length=80)
    reason: str = Field(min_length=3, max_length=500)


@router.put('/people/{membership_id}/limits')
def person_limits(membership_id: UUID, payload: LimitsIn, c: Ctx = Depends(_need('org.members.manage', 'risk.limit.edit'))):
    from .access import people
    data = payload.model_dump(exclude_unset=True)
    limits = {k: data[k] for k in people.PERSON_LIMITS if k in data}
    return _j(people.set_limits(c.actor, c.tenant_id, membership_id, limits=limits, live_allowed=payload.live_allowed, markets=payload.markets,
                                title=payload.title, reason=payload.reason, instruments=payload.instruments,
                                hours=payload.hours.model_dump() if payload.hours else None, account_limits=payload.account_limits,
                                limit_currency=payload.limit_currency))


class PasswordResetIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    temporary_password: str = Field(min_length=1, max_length=200)   # the one password rule decides (6)
    reason: str = Field(min_length=3, max_length=500)


@router.post('/people/{membership_id}/reset-password')
def person_reset(membership_id: UUID, payload: PasswordResetIn, c: Ctx = Depends(_need('org.members.manage', 'security.users.lock'))):
    from .access import people
    return _j(people.reset_password(c.actor, c.tenant_id, membership_id, payload.temporary_password, payload.reason))


@router.post('/people/{membership_id}/end-sessions')
def person_end_sessions(membership_id: UUID, payload: ReasonIn, c: Ctx = Depends(ctx)):
    from .access import people
    with store.transaction('read') as db:   # 1.35.1: anyone may sign themselves out everywhere (My account)
        own = db.execute('SELECT 1 FROM org_memberships WHERE id=%s AND user_id=%s', (str(membership_id), str(c.user['id']))).fetchone()
    if not own:
        c.need('security.sessions.manage', 'org.members.manage')
    return _j(people.end_sessions(c.actor, c.tenant_id, membership_id, payload.reason))


@router.get('/approvals')
def approvals_inbox(c: Ctx = Depends(_need('org.view'))):
    from .access import people
    with store.transaction('read') as db:
        return _j(people.approvals(db, c.tenant_id, c.actor))


@router.get('/activity')
def org_activity(since: datetime | None = None, until: datetime | None = None, person: str | None = None,
                 kind: Literal['SIGN_IN', 'ROLES', 'PEOPLE', 'SETTINGS'] | None = None, offset: int = 0, limit: int = 200,
                 format: Literal['json', 'csv'] = 'json', c: Ctx = Depends(_need('audit.view', 'org.members.manage', 'org.admin'))):
    """1.38.0 (Y2-Y4): filters by date, person and kind; paging; CSV of the whole filtered range (up to 20 000 rows)."""
    from .access import people
    with store.transaction('read') as db:
        rows = people.activity(db, c.tenant_id, min(max(limit, 1), 20000 if format == 'csv' else 500), since=since, until=until, person=person,
                               kind=kind, offset=max(offset, 0))
    if format == 'csv':
        import csv
        import io
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(['when', 'who', 'action', 'about', 'kind', 'address', 'reason'])
        for r in rows:
            w.writerow([r['at'], r['actor'], r['action'], r.get('subject') or r['entity'], r['kind'], r.get('ip', ''), r.get('reason') or ''])
        return Response(buf.getvalue(), media_type='text/csv', headers={'Content-Disposition': 'attachment; filename="access-activity.csv"'})
    return _j({'items': rows, 'offset': offset, 'more': len(rows) == limit})


# ---------- platform (developer) console ----------

class OrganisationIn(BaseModel):
    """1.35.0: the New organisation wizard — the organisation and its owner's login in one step."""
    model_config = ConfigDict(extra='forbid')
    kind: Literal['FIRM', 'INDIVIDUAL', 'FAMILY']
    name: str = Field(min_length=2, max_length=120)
    code: str | None = Field(None, pattern=r'^[A-Za-z0-9_-]{2,40}$')
    jurisdiction: str = 'GLOBAL'
    base_currency: str = Field('USD', pattern=r'^[A-Z]{3,5}$')
    team_size: Literal['1', '2-5', '6-50', '50+'] | None = None
    owner_username: str = Field(pattern=r'^[A-Za-z0-9._@-]{3,80}$')
    owner_name: str = Field('', max_length=120)
    owner_email: str | None = Field(None, max_length=200)
    temporary_password: str | None = Field(None, max_length=200)
    invite: bool = False
    plan: str = Field('STANDARD', max_length=40)
    live_trading: bool = False
    max_people: int | None = Field(None, ge=1, le=100000)


@router.post('/platform/organisations', status_code=201)
def p_new_organisation(payload: OrganisationIn, request: Request, c: Ctx = Depends(_platform('platform.tenants.manage'))):
    from .access import people
    return _j(people.create_organisation(c.actor, kind='INDIVIDUAL' if payload.kind == 'FAMILY' else payload.kind, name=payload.name, code=payload.code,
                                         jurisdiction=payload.jurisdiction, base_currency=payload.base_currency, team_size=payload.team_size,
                                         owner_username=payload.owner_username, owner_name=payload.owner_name, owner_email=payload.owner_email,
                                         password=payload.temporary_password, invite=payload.invite, plan=payload.plan,
                                         live_trading=payload.live_trading, family=payload.kind == 'FAMILY', max_people=payload.max_people,
                                         base_url=base_url(request)))


@router.get('/platform/tenants/{tenant_id}')
def p_tenant(tenant_id: UUID, c: Ctx = Depends(_platform('platform.tenants.manage', 'platform.enter.any', 'platform.access.log'))):
    from .access import people
    with store.transaction('read') as db:
        return _j(people.org_detail(db, tenant_id))


@router.get('/platform/tenants/{tenant_id}/people')
def p_tenant_people(tenant_id: UUID, c: Ctx = Depends(_platform('platform.tenants.manage', 'platform.enter.any', 'platform.access.log'))):
    with store.transaction('read') as db:
        return {'items': svc.list_members(db, tenant_id)}


@router.post('/platform/tenants/{tenant_id}/owner-invite')
def p_owner_invite(tenant_id: UUID, c: Ctx = Depends(_platform('platform.tenants.manage'))):
    """A new one-time code that makes its user an owner of this organisation (lost owner sign-in, new owner)."""
    return _j(svc.create_invite(c.actor, tenant_id, 'JOIN', 'OWNER', 14, 'owner invitation from the platform'))


@router.get('/platform/tenants')
def p_tenants(c: Ctx = Depends(_platform('platform.tenants.manage', 'platform.enter.any', 'platform.access.log'))):
    with store.transaction('read') as db:
        return {'items': svc.list_tenants(db)}


class TenantIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(pattern=r'^[A-Za-z0-9_-]{2,40}$')
    name: str = Field(min_length=1, max_length=120)
    kind: Literal['INDIVIDUAL', 'FIRM']
    jurisdiction: str = 'GLOBAL'
    base_currency: str = Field('USD', pattern=r'^[A-Z]{3,5}$')
    owner_username: str | None = None
    duty_set: Literal['FULL', 'LEAN', 'SINGLE_OWNER', 'INDIVIDUAL', 'CUSTOM'] | None = None


@router.post('/platform/tenants', status_code=201)
def p_create(payload: TenantIn, c: Ctx = Depends(_platform('platform.tenants.manage'))):
    with store.transaction('write') as db:
        owner = svc._user(db, payload.owner_username) if payload.owner_username else None
        if payload.owner_username and not owner:
            raise HTTPException(404, f'No user {payload.owner_username}.')
        return _j(svc.create_tenant(db, c.actor, code=payload.code, name=payload.name, kind=payload.kind, jurisdiction=payload.jurisdiction,
                                    base_currency=payload.base_currency, owner_user_id=owner['id'] if owner else None, duty_set=payload.duty_set))


class TenantPatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str | None = None
    code: str | None = Field(None, pattern=r'^[A-Za-z0-9_-]{2,40}$')
    kind: Literal['FIRM', 'INDIVIDUAL', 'FAMILY'] | None = None
    billing: dict | None = None
    profile: dict | None = None
    status: Literal['ACTIVE', 'SUSPENDED', 'ARCHIVED'] | None = None
    plan: str | None = Field(None, max_length=40)
    limits: dict | None = None
    features: dict | None = None
    isolation: Literal['POOLED', 'SCHEMA', 'DATABASE'] | None = None
    jurisdiction: str | None = None
    registration: dict | None = None
    base_currency: str | None = Field(None, pattern=r'^[A-Z]{3,5}$')
    reason: str = Field(min_length=3, max_length=500)


@router.put('/platform/tenants/{tenant_id}')
def p_update(tenant_id: UUID, payload: TenantPatch, c: Ctx = Depends(_platform('platform.tenants.manage'))):
    data = payload.model_dump()
    reason = data.pop('reason')
    return _j(svc.update_tenant(c.actor, tenant_id, data, reason))


class TierIn(BaseModel):
    """1.34.0 (DEC-183): move an organisation to its own schema or dedicated database (pause, copy, verify, switch)."""
    model_config = ConfigDict(extra='forbid')
    to: Literal['SCHEMA', 'DATABASE']
    target: str | None = Field(None, max_length=60)        # schema name, or COREI_TIER_DB_… environment variable
    url: str | None = Field(None, max_length=300)          # the dedicated instance's web address (DATABASE)
    reason: str = Field(min_length=5, max_length=500)


class ReasonOnly(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


@router.post('/platform/tenants/{tenant_id}/tier')
def p_tier(tenant_id: UUID, payload: TierIn, c: Ctx = Depends(_platform('platform.tenants.manage', 'platform.database'))):
    from .access import tiers
    return _j(tiers.move(c.actor, tenant_id, payload.to, payload.reason, payload.target, payload.url))


@router.post('/platform/tenants/{tenant_id}/tier/rollback')
def p_tier_rollback(tenant_id: UUID, payload: ReasonOnly, c: Ctx = Depends(_platform('platform.tenants.manage', 'platform.database'))):
    from .access import tiers
    return _j(tiers.rollback(c.actor, tenant_id, payload.reason))


@router.get('/platform/tier-moves')
def p_tier_moves(tenant_id: UUID | None = None, c: Ctx = Depends(_platform('platform.tenants.manage', 'platform.database', 'platform.access.log'))):
    from .access import tiers
    return _j({'items': tiers.moves(tenant_id)})


@router.get('/platform/settings')
def p_settings(c: Ctx = Depends(_platform('platform.settings.edit', 'platform.tenants.manage'))):
    with store.transaction('read') as db:
        return _j({'settings': svc.get_platform_settings(db), 'jurisdictions': [dict(r) for r in db.execute('SELECT * FROM org_jurisdictions ORDER BY code').fetchall()]})


class PSettingIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    value: dict | list | bool | int | str
    version: int
    reason: str = Field(min_length=3, max_length=500)


@router.put('/platform/settings/{key}')
def p_put_setting(key: str, payload: PSettingIn, c: Ctx = Depends(_platform('platform.settings.edit'))):
    return _j(svc.put_platform_setting(c.actor, key, payload.value, payload.version, payload.reason))


class JurisdictionIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=2, max_length=80)
    rules: dict = Field(default_factory=dict)
    notes: str = Field('', max_length=2000)


@router.put('/platform/jurisdictions/{code}')
def p_jurisdiction(code: str, payload: JurisdictionIn, c: Ctx = Depends(_platform('platform.jurisdictions.edit', 'platform.settings.edit'))):
    if not code.isupper() or not 2 <= len(code) <= 8:
        raise HTTPException(422, 'Jurisdiction codes are 2–8 upper-case letters.')
    return _j(svc.put_jurisdiction(c.actor, code, payload.name, payload.rules, payload.notes))


@router.get('/platform/users')
def p_users(c: Ctx = Depends(_platform('platform.users.manage', 'platform.tenants.manage'))):
    from .access import manage
    with store.transaction('read') as db:
        return _j({'items': manage.platform_users(db)})


class PRolesIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    platform_roles: list[str] = Field(default_factory=list, max_length=10)
    reason: str = Field(min_length=3, max_length=500)


@router.put('/platform/users/{user_id}/platform-roles')
def p_roles(user_id: UUID, payload: PRolesIn, c: Ctx = Depends(_platform('platform.users.manage'))):
    if 'PLATFORM_OWNER' in payload.platform_roles and 'PLATFORM_OWNER' not in (c.user.get('platform_roles') or []) \
            and not ('ADMIN' in (c.user.get('roles') or []) and str(c.tenant_id) == str(HOME)):
        raise HTTPException(403, 'Only a platform owner appoints a platform owner.')
    return _j(svc.set_platform_roles(c.actor, user_id, payload.platform_roles, payload.reason))


@router.get('/platform/access-log')
def p_log(tenant_id: UUID | None = None, since: datetime | None = None, until: datetime | None = None,
          c: Ctx = Depends(_platform('platform.access.log', 'platform.tenants.manage'))):
    with store.transaction('read') as db:
        rows = db.execute("""SELECT l.*, t.code AS tenant_code FROM org_access_log l LEFT JOIN org_tenants t ON t.id=l.tenant_id
                              WHERE (%(t)s::uuid IS NULL OR l.tenant_id=%(t)s) AND (%(s)s::timestamptz IS NULL OR l.at >= %(s)s)
                                AND (%(u)s::timestamptz IS NULL OR l.at < %(u)s) ORDER BY l.at DESC LIMIT 2000""",
                          {'t': str(tenant_id) if tenant_id else None, 's': since, 'u': until}).fetchall()
        return _j({'items': [dict(r) for r in rows]})


class ConsentIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    tenant_id: UUID
    reason: str = Field(min_length=5, max_length=500)
    minutes: int = Field(120, ge=5, le=10080)


@router.post('/platform/consents', status_code=201)
def p_consent(payload: ConsentIn, c: Ctx = Depends(_platform('platform.enter.any'))):
    return _j(svc.request_consent(c.actor, payload.tenant_id, payload.reason, payload.minutes))


# ---------- sign-up (public) ----------

@router.get('/signup/options')
def signup_options(jurisdiction: str = 'GLOBAL'):
    with store.transaction('read') as db:
        return svc.signup_options(db, jurisdiction)


class SignupIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['INDIVIDUAL', 'FIRM'] = 'INDIVIDUAL'
    username: str = Field(pattern=r'^[A-Za-z0-9._@-]{3,80}$')
    display_name: str = Field('', max_length=120)
    password: str = Field(min_length=1, max_length=200)
    email: str | None = Field(None, max_length=200)
    organisation: str | None = Field(None, max_length=120)
    jurisdiction: str = 'GLOBAL'
    base_currency: str = Field('USD', pattern=r'^[A-Z]{3,5}$')
    invite_code: str | None = Field(None, max_length=64)


@router.post('/signup', status_code=201)
def signup(payload: SignupIn, request: Request):
    mutation_guard(request)
    from .operator_auth import _rate_limit
    _rate_limit()
    return svc.signup(**payload.model_dump())
