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
from .operator_auth import COOKIE, Principal, _token_hash, current_user, mutation_guard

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
    t = c.r['tenant'] or {}
    return _j({'username': c.actor, 'tenant': {k: t.get(k) for k in ('id', 'code', 'name', 'kind', 'status', 'jurisdiction', 'base_currency')},
               'settings': svc.tenant_settings(t) if t else {}, 'organisations': orgs, 'platform_roles': c.r['platform_roles'],
               'via_platform': c.r['via_platform'], 'permissions': sorted(c.r['permissions']), 'classic_roles': sorted(c.r['legacy']),
               'duty_permissions': sorted(c.r.get('fine', ())), 'granted_classic_roles': sorted(c.r.get('classic_roles', ())),
               'grants': c.r['grants'], 'unread_notices': notices,
               'platform': bool(c.r['platform_roles']) or (str(c.tenant_id) == str(HOME) and 'ADMIN' in (c.user.get('roles') or []))})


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
    rows = []
    for row in access_routes.routes_table():
        p = row['permission'] or ''
        mine = p == access_routes.AUTH or any(x in fine for x in p.split('|')) or bool(classic & set(row['classic']))
        rows.append(row | {'you': mine})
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
        return _j({'organisation': t, 'effective': svc.tenant_settings(t), 'jurisdiction': dict(j) if j else None,
                   'transparency': svc.transparency(db, t), 'ceilings': svc._setting(db, 'ceilings', {})})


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


@router.post('/invites', status_code=201)
def invite(payload: InviteIn, c: Ctx = Depends(ctx)):
    if payload.purpose == 'JOIN':
        c.need('org.members.manage')
        return _j(svc.create_invite(c.actor, c.tenant_id, 'JOIN', payload.role_code, payload.days, payload.note))
    if not _is_platform(c, 'platform.tenants.manage'):
        raise HTTPException(403, 'Invitations to create an organisation come from the platform.')
    return _j(svc.create_invite(c.actor, None, payload.purpose, None, payload.days, payload.note))


# ---------- platform (developer) console ----------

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
    with store.transaction('read') as db:
        rows = db.execute("""SELECT u.id, u.username, u.display_name, u.email, u.status, u.roles, u.platform_roles, u.home_tenant_id, u.last_login_at,
                                    u.mfa_enabled_at IS NOT NULL AS mfa,
                                    COALESCE((SELECT json_agg(json_build_object('tenant', t.code, 'kind', m.kind, 'status', m.status)) FROM org_memberships m
                                              JOIN org_tenants t ON t.id=m.tenant_id WHERE m.user_id=u.id), '[]') AS memberships
                               FROM cfg_users u ORDER BY u.username""").fetchall()
        return _j({'items': [dict(r) for r in rows]})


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
def p_log(tenant_id: UUID | None = None, c: Ctx = Depends(_platform('platform.access.log', 'platform.tenants.manage'))):
    with store.transaction('read') as db:
        q = 'SELECT l.*, t.code AS tenant_code FROM org_access_log l LEFT JOIN org_tenants t ON t.id=l.tenant_id'
        rows = db.execute(q + (' WHERE l.tenant_id=%s' if tenant_id else '') + ' ORDER BY l.at DESC LIMIT 500', (str(tenant_id),) if tenant_id else ()).fetchall()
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
