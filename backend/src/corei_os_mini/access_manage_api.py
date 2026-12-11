"""Access management API (1.38.0, DEC-190): the actions the owner's gap list found missing.

Why it exists: the Access screens could not edit or delete a person, a login or an organisation, lock a login, reset
two-factor, list or revoke invitations, group people, import a list, show a person their own devices and sign-in
history, close an organisation, or let the platform manage logins. This router carries those actions; access_api keeps
the original surface (both share its context, permission checks and platform gate).
Purpose: /api/access/me/* (profile, devices, history, shared with me); /people/* (edit, remove, lock, two-factor, owner,
import, find); /invites (list, revoke, resend) and /signup/invite (public); /groups; /organisation (profile, close,
history); /approvals/more, /approvals/approve-all, /password-requests; /reviews/page and /review-campaign; /delegations edit;
/platform/* (delete organisation, logins, invitations, people of any organisation, jurisdictions).
Must never: act without the permission the action needs; let a caller lock out themselves or the last owner; return a
password hash or a code after it was first shown; let a non-platform caller reach another organisation.
Dependencies: access_api (Ctx, ctx, _need, _platform), access.manage, access.people, access.service.
Consumers: the UI (Access view, sign-in). Architectural position: API layer.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import config_store as store
from .access import manage
from .access import people
from .access import service as svc
from .access_api import COOKIE, Ctx, _is_platform, _need, _platform, _token_hash, base_url, ctx
from .operator_auth import mutation_guard

router = APIRouter(prefix='/api/access', tags=['access'])
_j = store.clean


class Reason(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=3, max_length=500)


# ---------- my account ----------

class ProfileIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    display_name: str = Field(min_length=1, max_length=120)
    email: str | None = Field(None, max_length=200, pattern=r'^$|^[^@\s]+@[^@\s]+\.[^@\s]+$')
    phone: str = Field('', max_length=40)


@router.get('/me/profile')
def my_profile(response: Response, c: Ctx = Depends(ctx)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        return _j(manage.my_profile(db, c.user['id']))


@router.put('/me/profile')
def save_my_profile(payload: ProfileIn, c: Ctx = Depends(ctx)):
    return _j(manage.save_profile(c.actor, c.user['id'], payload.display_name, payload.email, payload.phone))


@router.get('/me/sessions')
def my_sessions(request: Request, response: Response, c: Ctx = Depends(ctx)):
    response.headers['Cache-Control'] = 'no-store'
    token = request.cookies.get(COOKIE, '')
    with store.transaction('read') as db:
        return {'items': _j_list(manage.my_sessions(db, c.user['id'], _token_hash(token) if token else None))}


def _j_list(rows):
    return [store.clean(r) for r in rows]


@router.delete('/me/sessions/{session_id}')
def end_my_session(session_id: str, c: Ctx = Depends(ctx)):
    return manage.end_my_session(c.actor, c.user['id'], session_id)


@router.get('/me/history')
def my_history(response: Response, c: Ctx = Depends(ctx)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        return {'items': manage.my_history(db, c.user['id'], c.actor)}


@router.get('/me/shared')
def shared_with_me(c: Ctx = Depends(ctx)):
    with store.transaction('read') as db:
        return {'items': manage.shared_with_me(db, c.user['id'])}


@router.post('/me/shared/{grant_id}/decline')
def decline_shared(grant_id: UUID, c: Ctx = Depends(ctx)):
    return _j(manage.decline_shared(c.actor, c.user['id'], grant_id))


# ---------- people ----------

class PersonIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    display_name: str | None = Field(None, max_length=120)
    email: str | None = Field(None, max_length=200, pattern=r'^$|^[^@\s]+@[^@\s]+\.[^@\s]+$')
    phone: str | None = Field(None, max_length=40)
    title: str | None = Field(None, max_length=80)
    reason: str = Field('edited on the person page', min_length=3, max_length=500)


def _platform_here(c: Ctx) -> bool:
    return _is_platform(c, 'platform.users.manage', 'platform.tenants.manage')


@router.put('/people/{membership_id}')
def edit_person(membership_id: UUID, payload: PersonIn, c: Ctx = Depends(_need('org.members.manage'))):
    manage.edit_person(c.actor, c.tenant_id, membership_id, display_name=payload.display_name, email=payload.email, phone=payload.phone,
                       title=payload.title, reason=payload.reason, platform=_platform_here(c))
    with store.transaction('read') as db:
        return _j(people.person(db, c.tenant_id, membership_id))


class RemoveIn(Reason):
    delete_login: bool = False


@router.post('/people/{membership_id}/remove')
def remove_person(membership_id: UUID, payload: RemoveIn, c: Ctx = Depends(_need('org.members.manage'))):
    return manage.remove_person(c.actor, c.user.get('id'), c.tenant_id, membership_id, reason=payload.reason, delete_login=payload.delete_login,
                                platform=_platform_here(c))


class LockIn(Reason):
    lock: bool


@router.post('/people/{membership_id}/lock')
def lock_person(membership_id: UUID, payload: LockIn, c: Ctx = Depends(_need('org.members.manage', 'security.users.lock'))):
    return manage.lock_login(c.actor, c.user.get('id'), c.tenant_id, membership_id, lock=payload.lock, reason=payload.reason, platform=_platform_here(c))


@router.post('/people/{membership_id}/reset-two-factor')
def reset_two_factor(membership_id: UUID, payload: Reason, c: Ctx = Depends(_need('org.members.manage', 'security.users.lock'))):
    return manage.reset_two_factor(c.actor, c.tenant_id, membership_id, reason=payload.reason, platform=_platform_here(c))


class OnIn(Reason):
    on: bool


@router.post('/people/{membership_id}/require-two-factor')
def require_two_factor(membership_id: UUID, payload: OnIn, c: Ctx = Depends(_need('org.members.manage', 'org.settings.edit'))):
    return manage.require_two_factor(c.actor, c.tenant_id, membership_id, on=payload.on, reason=payload.reason)


class OwnerIn(Reason):
    step_down: bool = False


@router.post('/people/{membership_id}/make-owner')
def make_owner(membership_id: UUID, payload: OwnerIn, c: Ctx = Depends(_need('org.admin', 'org.members.manage'))):
    with store.transaction('read') as db:
        mine = (c.r.get('membership') or {}).get('id')
        if not _platform_here(c) and not (mine and manage._is_owner(db, mine)):
            raise HTTPException(403, 'Only an owner makes someone else an owner.')
    return manage.make_owner(c.actor, c.user.get('id'), c.tenant_id, membership_id, step_down=payload.step_down, reason=payload.reason)


class ImportIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    csv: str = Field(min_length=3, max_length=200_000)
    mode: Literal['INVITE', 'PASSWORD'] = 'INVITE'
    days: int = Field(14, ge=1, le=90)


@router.post('/people/import', status_code=201)
def import_people(payload: ImportIn, request: Request, c: Ctx = Depends(_need('org.members.manage'))):
    return _j(manage.import_people(c.actor, c.tenant_id, payload.csv, payload.mode, payload.days, base_url(request)))


@router.get('/people-find')
def find_person(q: str, c: Ctx = Depends(_need('org.delegations.manage', 'org.members.manage'))):
    with store.transaction('read') as db:
        return {'items': manage.find_login(db, q)}


# ---------- invitations ----------

@router.get('/invites')
def list_invites(c: Ctx = Depends(_need('org.members.manage', 'org.delegations.manage'))):
    with store.transaction('read') as db:
        return {'items': manage.list_invites(db, c.tenant_id)}


@router.post('/invites/{invite_id}/revoke')
def revoke_invite(invite_id: UUID, payload: Reason, c: Ctx = Depends(_need('org.members.manage', 'org.delegations.manage'))):
    return manage.revoke_invite(c.actor, c.tenant_id, invite_id, payload.reason)


class ResendIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    days: int = Field(7, ge=1, le=90)


@router.post('/invites/{invite_id}/resend')
def resend_invite(invite_id: UUID, payload: ResendIn, request: Request, c: Ctx = Depends(_need('org.members.manage', 'org.delegations.manage'))):
    return _j(manage.resend_invite(c.actor, c.tenant_id, invite_id, payload.days, base_url(request)))


@router.get('/signup/invite')
def invite_details(code: str):
    """Public: what an invitation is for (organisation, role, inviter), so sign-up asks only what is still open."""
    if not 8 <= len(code) <= 64:
        raise HTTPException(404, 'This invitation is not valid.')
    return manage.invite_details(code)


@router.get('/signup/legal')
def legal_links():
    """Public: the platform's terms and privacy notice (Platform › Settings › Legal links)."""
    with store.transaction('read') as db:
        return svc._setting(db, 'legal_links', {}) or {}


# ---------- groups ----------

class GroupIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=80)
    description: str = Field('', max_length=300)
    members: list[UUID] = Field(default_factory=list, max_length=1000)


@router.get('/groups')
def groups(c: Ctx = Depends(_need('org.view'))):
    with store.transaction('read') as db:
        return {'items': manage.list_groups(db, c.tenant_id)}


@router.post('/groups', status_code=201)
def new_group(payload: GroupIn, c: Ctx = Depends(_need('org.members.manage'))):
    return _j(manage.save_group(c.actor, c.tenant_id, None, payload.name, payload.description, payload.members))


@router.put('/groups/{group_id}')
def save_group(group_id: UUID, payload: GroupIn, c: Ctx = Depends(_need('org.members.manage'))):
    return _j(manage.save_group(c.actor, c.tenant_id, group_id, payload.name, payload.description, payload.members))


@router.delete('/groups/{group_id}', status_code=204)
def delete_group(group_id: UUID, c: Ctx = Depends(_need('org.members.manage'))):
    manage.delete_group(c.actor, c.tenant_id, group_id)
    return Response(status_code=204)


class GroupGrantIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    role_code: str
    scope_kind: Literal['TENANT', 'ACCOUNT', 'ACCOUNT_GROUP'] = 'TENANT'
    scope_ids: list[UUID] = Field(default_factory=list, max_length=200)
    ends_at: datetime | None = None
    reason: str = Field('', max_length=500)


@router.post('/groups/{group_id}/grant')
def group_grant(group_id: UUID, payload: GroupGrantIn, c: Ctx = Depends(_need('org.members.manage', 'org.roles.grant'))):
    return _j(manage.grant_group_role(c.actor, c.tenant_id, group_id, payload.role_code, payload.scope_kind, payload.scope_ids, payload.ends_at,
                                      payload.reason))


# ---------- the organisation ----------

class OrgProfileIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str | None = Field(None, min_length=2, max_length=120)
    profile: dict = Field(default_factory=dict)
    base_currency: str | None = Field(None, pattern=r'^[A-Z]{3,5}$')
    registration: dict | None = None
    kind: Literal['FIRM', 'INDIVIDUAL', 'FAMILY'] | None = None
    reason: str = Field('organisation details', min_length=3, max_length=500)


@router.put('/organisation/profile')
def org_profile(payload: OrgProfileIn, c: Ctx = Depends(_need('org.settings.edit'))):
    return _j(manage.save_profile_org(c.actor, c.tenant_id, name=payload.name, profile=payload.profile, base_currency=payload.base_currency,
                                      registration=payload.registration, kind=payload.kind, reason=payload.reason))


class CloseIn(Reason):
    confirm: str = Field(min_length=1, max_length=120)


@router.post('/organisation/close')
def close_org(payload: CloseIn, c: Ctx = Depends(_need('org.settings.edit', 'org.admin'))):
    return manage.close_organisation(c.actor, c.tenant_id, (c.r.get('membership') or {}).get('id'), payload.confirm, payload.reason)


@router.get('/organisation/history')
def org_history(c: Ctx = Depends(_need('org.view'))):
    with store.transaction('read') as db:
        return {'items': manage.settings_history(db, c.tenant_id)}


@router.get('/whoami-address')
def my_address(request: Request, c: Ctx = Depends(ctx)):
    """S8: the address this request comes from, shown before allowed addresses are saved (no self lock-out)."""
    from .access import security
    ip, agent = security.client(request)
    return {'ip': ip, 'device': security.device_name(agent)}


# ---------- approvals, reviews, shared access ----------

@router.get('/approvals/more')
def approvals_more(c: Ctx = Depends(_need('org.view'))):
    with store.transaction('read') as db:
        return _j(manage.approvals_more(db, c.tenant_id))


class NoteIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    note: str = Field('', max_length=500)


@router.post('/approvals/approve-all')
def approve_all(payload: NoteIn, c: Ctx = Depends(_need('org.roles.approve', 'org.members.manage'))):
    return manage.approve_all(c.actor, c.tenant_id, payload.note)


@router.post('/password-requests/{request_id}/dismiss')
def dismiss_password_request(request_id: UUID, c: Ctx = Depends(_need('org.members.manage', 'security.users.lock'))):
    manage.dismiss_password_request(c.actor, c.tenant_id, request_id)
    return {'dismissed': True}


@router.get('/reviews/page')
def reviews_page(c: Ctx = Depends(_need('org.reviews.decide', 'org.members.manage'))):
    with store.transaction('read') as db:
        return _j(manage.reviews_page(db, c.tenant_id))


class CampaignIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    deadline: datetime
    note: str = Field('', max_length=500)


@router.post('/review-campaign')
def start_campaign(payload: CampaignIn, c: Ctx = Depends(_need('org.reviews.decide'))):
    return _j(manage.start_campaign(c.actor, c.tenant_id, payload.deadline, payload.note))


@router.delete('/review-campaign')
def end_campaign(c: Ctx = Depends(_need('org.reviews.decide'))):
    return manage.end_campaign(c.actor, c.tenant_id)


class DelegationEditIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    access: Literal['VIEW', 'TRADE']
    account_ids: list[UUID] = Field(min_length=1, max_length=100)
    ends_at: datetime | None = None
    reason: str = Field('changed', max_length=500)


@router.put('/delegations/{grant_id}')
def edit_delegation(grant_id: UUID, payload: DelegationEditIn, c: Ctx = Depends(_need('org.delegations.manage'))):
    return _j(manage.edit_delegation(c.actor, c.tenant_id, grant_id, access=payload.access, account_ids=payload.account_ids, ends_at=payload.ends_at,
                                     reason=payload.reason))


@router.get('/delegations')
def delegations(c: Ctx = Depends(_need('org.delegations.manage', 'org.view'))):
    with store.transaction('read') as db:
        rows = db.execute("""SELECT g.id, g.role_code, g.scope_ids, g.ends_at, g.created_at, g.status, u.username, u.display_name, m.id AS membership_id
                             FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN cfg_users u ON u.id=m.user_id
                             WHERE g.tenant_id=%s AND g.origin='DELEGATION' AND g.status IN ('ACTIVE','PROPOSED','SUSPENDED') ORDER BY u.username""",
                          (str(c.tenant_id),)).fetchall()
        return {'items': [_j(dict(r)) | {'access': 'TRADE' if r['role_code'] == 'DELEGATE_TRADER' else 'VIEW'} for r in rows]}


# ---------- platform ----------

class DeleteOrgIn(Reason):
    confirm: str = Field(min_length=1, max_length=60)


@router.post('/platform/tenants/{tenant_id}/delete')
def p_delete_org(tenant_id: UUID, payload: DeleteOrgIn, c: Ctx = Depends(_platform('platform.tenants.manage'))):
    return manage.delete_organisation(c.actor, tenant_id, payload.confirm, payload.reason)


class UserActionIn(Reason):
    action: Literal['LOCK', 'UNLOCK', 'DELETE', 'RESET_MFA', 'RESET_PASSWORD', 'END_SESSIONS']
    temporary_password: str | None = Field(None, max_length=200)


@router.post('/platform/users/{user_id}/action')
def p_user_action(user_id: UUID, payload: UserActionIn, c: Ctx = Depends(_platform('platform.users.manage'))):
    return manage.user_action(c.actor, c.user.get('id'), user_id, payload.action, payload.reason, payload.temporary_password)


class LoginIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(pattern=r'^[A-Za-z0-9._@-]{3,80}$')
    display_name: str = Field('', max_length=120)
    email: str | None = Field(None, max_length=200)
    temporary_password: str = Field(min_length=1, max_length=200)
    tenant_id: UUID | None = None
    role_code: str | None = None


@router.post('/platform/users', status_code=201)
def p_create_login(payload: LoginIn, c: Ctx = Depends(_platform('platform.users.manage'))):
    return _j(manage.create_login(c.actor, username=payload.username, display_name=payload.display_name, email=payload.email,
                                  temporary_password=payload.temporary_password, tenant_id=payload.tenant_id, role_code=payload.role_code))


class PUserEditIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    display_name: str = Field(min_length=1, max_length=120)
    email: str | None = Field(None, max_length=200)
    phone: str = Field('', max_length=40)


@router.put('/platform/users/{user_id}')
def p_edit_login(user_id: UUID, payload: PUserEditIn, c: Ctx = Depends(_platform('platform.users.manage'))):
    manage.save_profile(c.actor, user_id, payload.display_name, payload.email, payload.phone)
    return {'saved': True}


@router.get('/platform/invites')
def p_invites(c: Ctx = Depends(_platform('platform.tenants.manage'))):
    with store.transaction('read') as db:
        return {'items': manage.list_invites(db, None)}


@router.post('/platform/invites/{invite_id}/revoke')
def p_revoke_invite(invite_id: UUID, payload: Reason, c: Ctx = Depends(_platform('platform.tenants.manage'))):
    return manage.revoke_invite(c.actor, None, invite_id, payload.reason)


@router.post('/platform/invites/{invite_id}/resend')
def p_resend_invite(invite_id: UUID, payload: ResendIn, request: Request, c: Ctx = Depends(_platform('platform.tenants.manage'))):
    return _j(manage.resend_invite(c.actor, None, invite_id, payload.days, base_url(request)))


@router.post('/platform/tenants/{tenant_id}/owner-invite-email')
def p_owner_invite(tenant_id: UUID, payload: dict, request: Request, c: Ctx = Depends(_platform('platform.tenants.manage'))):
    """O6: an owner invitation with an optional e-mail; earlier ones are listed under the organisation's Invitations."""
    email = str(payload.get('email') or '')[:200] or None
    return _j(manage.invite(c.actor, tenant_id, purpose='JOIN', role_code='OWNER', days=14, note='owner invitation from the platform',
                            email=email, name=str(payload.get('name') or '')[:120], scope=None, base_url=base_url(request)))


@router.get('/platform/tenants/{tenant_id}/invites')
def p_tenant_invites(tenant_id: UUID, c: Ctx = Depends(_platform('platform.tenants.manage'))):
    with store.transaction('read') as db:
        return {'items': manage.list_invites(db, tenant_id)}


@router.get('/platform/tenants/{tenant_id}/people/{membership_id}')
def p_person(tenant_id: UUID, membership_id: UUID, c: Ctx = Depends(_platform('platform.tenants.manage', 'platform.users.manage'))):
    with store.transaction('read') as db:
        return _j(people.person(db, tenant_id, membership_id))


class PPersonActionIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['EDIT', 'REMOVE', 'SUSPEND', 'ACTIVATE', 'LOCK', 'UNLOCK', 'RESET_MFA', 'RESET_PASSWORD', 'MAKE_OWNER', 'END_SESSIONS']
    reason: str = Field(min_length=3, max_length=500)
    display_name: str | None = Field(None, max_length=120)
    email: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, max_length=40)
    title: str | None = Field(None, max_length=80)
    temporary_password: str | None = Field(None, max_length=200)
    delete_login: bool = False


@router.post('/platform/tenants/{tenant_id}/people/{membership_id}')
def p_person_action(tenant_id: UUID, membership_id: UUID, payload: PPersonActionIn, c: Ctx = Depends(_platform('platform.tenants.manage', 'platform.users.manage'))):
    """O5: the platform manages a person in any organisation (with the same guard rails as the organisation itself)."""
    a, uid = payload.action, c.user.get('id')
    if a == 'EDIT':
        return manage.edit_person(c.actor, tenant_id, membership_id, display_name=payload.display_name, email=payload.email, phone=payload.phone,
                                  title=payload.title, reason=payload.reason, platform=True)
    if a == 'REMOVE':
        return manage.remove_person(c.actor, uid, tenant_id, membership_id, reason=payload.reason, delete_login=payload.delete_login, platform=True)
    if a in ('SUSPEND', 'ACTIVATE'):
        with store.transaction('update') as db:
            m = manage._member(db, tenant_id, membership_id)
            if a == 'SUSPEND':
                manage.guard_lockout(db, uid, tenant_id, m, 'suspend')
        return _j(svc.set_member_status(c.actor, tenant_id, membership_id, 'SUSPENDED' if a == 'SUSPEND' else 'ACTIVE', payload.reason))
    if a in ('LOCK', 'UNLOCK'):
        return manage.lock_login(c.actor, uid, tenant_id, membership_id, lock=a == 'LOCK', reason=payload.reason, platform=True)
    if a == 'RESET_MFA':
        return manage.reset_two_factor(c.actor, tenant_id, membership_id, reason=payload.reason, platform=True)
    if a == 'MAKE_OWNER':
        return manage.make_owner(c.actor, None, tenant_id, membership_id, step_down=False, reason=payload.reason)
    with store.transaction('read') as db:
        m = db.execute('SELECT user_id FROM org_memberships WHERE id=%s AND tenant_id=%s', (str(membership_id), str(tenant_id))).fetchone()
    if not m:
        raise HTTPException(404, 'This person is not in that organisation.')
    if a == 'END_SESSIONS':
        return manage.user_action(c.actor, uid, m['user_id'], 'END_SESSIONS', payload.reason)
    return manage.user_action(c.actor, uid, m['user_id'], 'RESET_PASSWORD', payload.reason, payload.temporary_password)


@router.delete('/platform/jurisdictions/{code}')
def p_delete_jurisdiction(code: str, payload: Reason, request: Request, c: Ctx = Depends(_platform('platform.jurisdictions.edit', 'platform.settings.edit'))):
    mutation_guard(request)
    with store.transaction('delete') as db:
        used = db.execute('SELECT count(*) AS n FROM org_tenants WHERE jurisdiction=%s', (code,)).fetchone()['n']
        if used or code == 'GLOBAL':
            raise HTTPException(409, 'GLOBAL is the default jurisdiction.' if code == 'GLOBAL' else f'{used} organisation(s) use {code}: move them first.')
        r = db.execute('DELETE FROM org_jurisdictions WHERE code=%s RETURNING *', (code,)).fetchone()
        if not r:
            raise HTTPException(404, 'Jurisdiction not found.')
        store.audit(db, c.actor, 'DELETE', 'jurisdiction', None, store.clean(dict(r)), None, payload.reason)
    return {'deleted': code}


@router.post('/me/drop-classic-roles')
def drop_classic_roles(payload: Reason, c: Ctx = Depends(ctx)):
    """M12: an owner who no longer needs the classic roles (from before organisations) drops them; the Owner role keeps
    every permission. Refused when it would remove the last way into the platform."""
    with store.transaction('update') as db:
        u = db.execute('SELECT * FROM cfg_users WHERE id=%s FOR UPDATE', (str(c.user['id']),)).fetchone()
        if not u['roles']:
            return {'dropped': []}
        owner = db.execute("""SELECT 1 FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id WHERE m.user_id=%s AND m.tenant_id=%s
                              AND g.role_code='OWNER' AND g.status='ACTIVE'""", (str(u['id']), str(c.tenant_id))).fetchone()
        if not owner:
            raise HTTPException(409, 'Only an owner drops the classic roles (the Owner role then covers everything).')
        from .access.context import HOME
        if str(c.tenant_id) == str(HOME) and not u['platform_roles']:
            raise HTTPException(409, 'You run the platform through the home organisation\'s classic Administrator role: give yourself the '
                                     'Platform owner role first (Platform › Logins), then drop the classic roles.')
        if 'ADMIN' in u['roles'] and db.execute("SELECT count(*) AS n FROM cfg_users WHERE 'ADMIN' = ANY(roles) AND status='ACTIVE' AND id<>%s",
                                                (str(u['id']),)).fetchone()['n'] == 0 and not u['platform_roles']:
            raise HTTPException(409, 'At least one administrator must remain.')
        db.execute("UPDATE cfg_users SET roles='{}', account_scope=NULL, trade_account_scope=NULL, version=version+1, updated_at=now() WHERE id=%s", (str(u['id']),))
        store.audit(db, c.actor, 'DROP_CLASSIC_ROLES', 'user', u['id'], {'roles': list(u['roles'])}, {'roles': []}, payload.reason)
        svc.sync_legacy(db, u['id'])
    return {'dropped': list(u['roles'])}


@router.get('/platform/settings/history')
def p_settings_history(c: Ctx = Depends(_platform('platform.settings.edit', 'platform.tenants.manage'))):
    """G2: every saved version of the platform settings (who, when, why, before and after)."""
    with store.transaction('read') as db:
        rows = db.execute("""SELECT occurred_at AS at, actor, before_state, after_state, reason FROM cfg_audit_log
                             WHERE entity='platform_setting' ORDER BY id DESC LIMIT 200""").fetchall()
    out = []
    for r in rows:
        import json
        a = r['after_state'] if isinstance(r['after_state'], dict) else json.loads(r['after_state'] or '{}')
        b = r['before_state'] if isinstance(r['before_state'], dict) else json.loads(r['before_state'] or 'null')
        out.append({'at': r['at'], 'actor': r['actor'], 'key': a.get('key'), 'version': a.get('version'), 'before': (b or {}).get('value'),
                    'after': a.get('value'), 'reason': r['reason']})
    return {'items': [_j(x) for x in out]}


@router.get('/platform/tenants-tiers')
def p_tiers_overview(c: Ctx = Depends(_platform('platform.tenants.manage', 'platform.database', 'platform.access.log'))):
    """I1: every organisation with its isolation tier, in one list."""
    with store.transaction('read') as db:
        rows = db.execute("""SELECT id, code, name, kind, status, isolation, isolation_target, isolation_url, isolation_since FROM org_tenants
                             WHERE status<>'DELETED' ORDER BY isolation DESC, code""").fetchall()
        return {'items': [_j(dict(r)) for r in rows]}


class RenameIn(Reason):
    new_login: str = Field(min_length=3, max_length=80)


@router.post('/people/{membership_id}/rename')
def rename_person(membership_id: UUID, payload: RenameIn, c: Ctx = Depends(_need('org.members.manage'))):
    """1.40.0: an owner (or member manager) renames a login that belongs to this organisation."""
    return manage.rename_member(c.actor, c.tenant_id, membership_id, payload.new_login, payload.reason, platform=_platform_here(c))


@router.post('/platform/users/{user_id}/rename')
def p_rename_login(user_id: UUID, payload: RenameIn, c: Ctx = Depends(_platform('platform.users.manage'))):
    """1.40.0: the platform renames any login (a typo at sign-up, a name change)."""
    return manage.rename_login(c.actor, user_id, payload.new_login, payload.reason)
