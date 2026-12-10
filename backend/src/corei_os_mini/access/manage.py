"""People, logins, invitations, groups and organisations — the management actions the Access screens lacked (1.38.0, DEC-190).

Why it exists: the owner's gap list (118 items, 10 Dec 2026) found no edit or delete for a person, a login or an
organisation; no lock/unlock; no two-factor reset; no list of invitations; no transfer of ownership; no groups; no bulk
add; no organisation profile or close; no plan catalogue; and no platform actions on logins. Each of those is here, with
the same guard rails everywhere (one place, one rule — the older Setup › People screen now links here).
Purpose:
  people   edit_person, remove_person, lock_login, reset_two_factor, require_two_factor, make_owner
  invites  invite, list_invites, revoke_invite, resend_invite, invite_details (public: what an invitation is for)
  groups   list_groups, save_group, delete_group, set_group_members, grant_group_role
  bulk     import_people (CSV rows → invitations or logins with temporary passwords)
  me       my_profile, save_profile, my_sessions, end_my_session, my_history, shared_with_me, decline_shared
  org      save_profile_org, close_organisation, settings_history
  platform delete_organisation, platform_users, user_action, create_login
Must never: let anyone lock out their own organisation (no suspend, remove, lock or delete of yourself; never the last
owner); change a sign-in that belongs to another organisation unless the caller is the platform; show an invitation code
or temporary password more than once; physically delete audit or trading records (delete = the login or organisation is
hidden and can no longer sign in; its records stay for the retention the law asks for); e-mail anything but the person's
own invitation, reset link or alert.
Dependencies: access.service, access.people, access.security, config_store, operator_auth.
Consumers: access_manage_api. Architectural position: access layer.
"""
from __future__ import annotations

import csv
import io
import secrets
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import config_store as store
from . import catalogue as cat
from . import security
from . import service as svc
from .context import HOME


# ---------- shared guards ----------

def _member(db, tenant_id, membership_id) -> dict:
    m = db.execute("""SELECT m.*, u.username, u.display_name, u.email, u.phone, u.status AS user_status, u.home_tenant_id, u.platform_roles,
                             u.id AS uid, u.mfa_enabled_at
                        FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id WHERE m.id=%s AND m.tenant_id=%s FOR UPDATE OF m""",
                   (str(membership_id), str(tenant_id))).fetchone()
    if not m:
        raise HTTPException(404, 'This person is not in this organisation.')
    return dict(m)


def managed_here(m: dict, tenant_id) -> bool:
    return str(m.get('home_tenant_id') or HOME) == str(tenant_id) and not m.get('platform_roles')


def _sign_in_owner(m: dict, tenant_id, platform: bool) -> None:
    if platform or managed_here(m, tenant_id):
        return
    raise HTTPException(403, f"{m['username']}'s login belongs to "
                             f"{'the platform' if m.get('platform_roles') else 'another organisation'}: its sign-in is managed there "
                             '(or by the platform owner under Platform › Users).')


def _owners(db, tenant_id) -> int:
    return db.execute("""SELECT count(DISTINCT m.id) AS n FROM org_memberships m LEFT JOIN org_grants g ON g.membership_id=m.id
                          AND g.role_code='OWNER' AND g.status='ACTIVE'
                          WHERE m.tenant_id=%s AND m.status='ACTIVE' AND (m.kind='OWNER' OR g.id IS NOT NULL)""", (str(tenant_id),)).fetchone()['n']


def _is_owner(db, membership_id) -> bool:
    return bool(db.execute("""SELECT 1 FROM org_memberships m WHERE m.id=%s AND (m.kind='OWNER' OR EXISTS (SELECT 1 FROM org_grants g
                              WHERE g.membership_id=m.id AND g.role_code='OWNER' AND g.status='ACTIVE'))""", (str(membership_id),)).fetchone())


def guard_lockout(db, actor_uid, tenant_id, m: dict, what: str) -> None:
    """T4: nobody suspends, removes, locks or deletes themselves; the last owner is never taken away."""
    if actor_uid and str(m['uid']) == str(actor_uid):
        raise HTTPException(409, f'You cannot {what} yourself: another administrator does it (this keeps the organisation from being locked out).')
    if _is_owner(db, m['id']) and _owners(db, tenant_id) <= 1:
        raise HTTPException(409, f'{m["username"]} is the only owner: make someone else an owner first (person page › Make owner).')


# ---------- people ----------

def edit_person(actor: str, tenant_id, membership_id, *, display_name: str | None, email: str | None, phone: str | None, title: str | None,
                reason: str, platform: bool = False) -> dict:
    with store.transaction('update') as db:
        m = _member(db, tenant_id, membership_id)
        login_change = any(v is not None and v != (m.get(k) or '') for k, v in (('display_name', display_name), ('email', email), ('phone', phone)))
        if login_change:
            _sign_in_owner(m, tenant_id, platform)
            if email and db.execute('SELECT 1 FROM cfg_users WHERE lower(email)=lower(%s) AND id<>%s', (email, m['uid'])).fetchone():
                raise HTTPException(409, 'Another login already uses this e-mail address.')
            before = {'display_name': m['display_name'], 'email': m['email'], 'phone': m['phone']}
            after = {'display_name': display_name if display_name is not None else m['display_name'],
                     'email': (email or None) if email is not None else m['email'], 'phone': phone if phone is not None else m['phone']}
            db.execute('UPDATE cfg_users SET display_name=%s, email=%s, phone=%s, version=version+1, updated_at=now() WHERE id=%s',
                       (after['display_name'] or m['username'], after['email'], after['phone'] or '', m['uid']))
            store.audit(db, actor, 'EDIT_PERSON', 'user', m['uid'], before, after, reason)
        if title is not None and title != (m.get('title') or ''):
            db.execute('UPDATE org_memberships SET title=%s WHERE id=%s', (title, m['id']))
            store.audit(db, actor, 'EDIT_PERSON', 'membership', m['id'], {'title': m.get('title')}, {'title': title}, reason)
    return {'saved': True}


def remove_person(actor: str, actor_uid, tenant_id, membership_id, *, reason: str, delete_login: bool, platform: bool = False) -> dict:
    """Ends the membership and every role; with delete_login (and no other organisation), the login is deleted too:
    it can no longer sign in, its name and e-mail are cleared, its records and audit stay."""
    with store.transaction('update') as db:
        m = _member(db, tenant_id, membership_id)
        guard_lockout(db, actor_uid, tenant_id, m, 'remove')
        db.execute("UPDATE org_memberships SET status='ENDED', ended_at=now() WHERE id=%s", (m['id'],))
        db.execute("UPDATE org_grants SET status='ENDED', updated_at=now() WHERE membership_id=%s AND status IN ('PROPOSED','ACTIVE','SUSPENDED')", (m['id'],))
        db.execute('DELETE FROM org_group_members WHERE membership_id=%s', (m['id'],))
        db.execute('DELETE FROM cfg_sessions WHERE user_id=%s AND tenant_id=%s', (m['uid'], str(tenant_id)))
        store.audit(db, actor, 'ENDED', 'membership', m['id'], {'status': m['status']}, {'status': 'ENDED'}, reason)
        deleted = False
        if delete_login:
            _sign_in_owner(m, tenant_id, platform)
            others = db.execute("SELECT count(*) AS n FROM org_memberships WHERE user_id=%s AND status<>'ENDED' AND id<>%s",
                                (m['uid'], m['id'])).fetchone()['n']
            if others:
                raise HTTPException(409, f"{m['username']} is still in {others} other organisation(s): the login stays; only this membership ended.")
            _delete_login(db, actor, m['uid'], m['username'], reason)
            deleted = True
    return {'removed': True, 'login_deleted': deleted}


def _delete_login(db, actor: str, uid, username: str, reason: str) -> None:
    db.execute("""UPDATE cfg_users SET status='DELETED', deleted_at=now(), email=NULL, phone='', display_name=%s, password_hash=%s,
                  mfa_secret=NULL, mfa_pending=NULL, mfa_enabled_at=NULL, mfa_recovery='{}', roles='{}', platform_roles='{}',
                  version=version+1, updated_at=now() WHERE id=%s""", (f'(deleted) {username}', secrets.token_hex(32), str(uid)))
    db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (str(uid),))
    db.execute("UPDATE org_memberships SET status='ENDED', ended_at=COALESCE(ended_at, now()) WHERE user_id=%s", (str(uid),))
    store.audit(db, actor, 'DELETE', 'user', uid, {'username': username}, {'status': 'DELETED'}, reason)


def lock_login(actor: str, actor_uid, tenant_id, membership_id, *, lock: bool, reason: str, platform: bool = False) -> dict:
    """T5: lock stops sign-in at once (sessions end); unlock also clears a lock-out after failed sign-ins."""
    with store.transaction('update') as db:
        m = _member(db, tenant_id, membership_id)
        _sign_in_owner(m, tenant_id, platform)
        if lock:
            guard_lockout(db, actor_uid, tenant_id, m, 'lock')
        _lock(db, actor, m['uid'], lock, reason)
    return {'locked': lock}


def _lock(db, actor: str, uid, lock: bool, reason: str) -> None:
    if lock:
        db.execute("UPDATE cfg_users SET status='DISABLED', version=version+1, updated_at=now() WHERE id=%s AND status<>'DELETED'", (str(uid),))
        db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (str(uid),))
    else:
        db.execute("UPDATE cfg_users SET status='ACTIVE', failed_attempts=0, locked_until=NULL, version=version+1, updated_at=now() "
                   "WHERE id=%s AND status<>'DELETED'", (str(uid),))
    store.audit(db, actor, 'LOCK' if lock else 'UNLOCK', 'user', uid, None, {'locked': lock}, reason)


def reset_two_factor(actor: str, tenant_id, membership_id, *, reason: str, platform: bool = False) -> dict:
    """T6: a lost phone — two-factor is cleared; the person sets it up again at the next sign-in when it is required."""
    with store.transaction('update') as db:
        m = _member(db, tenant_id, membership_id)
        _sign_in_owner(m, tenant_id, platform)
        _reset_mfa(db, actor, m['uid'], reason)
    return {'two_factor': False}


def _reset_mfa(db, actor: str, uid, reason: str) -> None:
    db.execute("UPDATE cfg_users SET mfa_secret=NULL, mfa_pending=NULL, mfa_enabled_at=NULL, mfa_last_step=NULL, mfa_recovery='{}', "
               'version=version+1, updated_at=now() WHERE id=%s', (str(uid),))
    db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (str(uid),))
    store.audit(db, actor, 'MFA_RESET', 'user', uid, None, None, reason)


def require_two_factor(actor: str, tenant_id, membership_id, *, on: bool, reason: str) -> dict:
    with store.transaction('update') as db:
        m = _member(db, tenant_id, membership_id)
        r = dict(m.get('restrictions') or {}) | {'require_mfa': bool(on)}
        db.execute('UPDATE org_memberships SET restrictions=%s WHERE id=%s', (Jsonb(r), m['id']))
        store.audit(db, actor, 'REQUIRE_MFA', 'membership', m['id'], {'require_mfa': (m.get('restrictions') or {}).get('require_mfa', False)},
                    {'require_mfa': bool(on)}, reason)
    return {'require_two_factor': bool(on)}


def make_owner(actor: str, actor_uid, tenant_id, membership_id, *, step_down: bool, reason: str) -> dict:
    """T17/O4: the person becomes an owner at once (an owner's own act); step_down ends the caller's ownership after."""
    with store.transaction('update') as db:
        m = _member(db, tenant_id, membership_id)
        if m['status'] != 'ACTIVE':
            raise HTTPException(409, 'Only an active person can become an owner.')
        if not _is_owner(db, m['id']):
            db.execute("UPDATE org_memberships SET kind='OWNER' WHERE id=%s", (m['id'],))
            g = svc._propose(db, actor, tenant_id, m['id'], 'OWNER', 'TENANT', [], None, reason or 'made owner')
            svc._activate(db, actor, g, direct=True)
        if step_down and actor_uid:
            mine = db.execute("SELECT id FROM org_memberships WHERE tenant_id=%s AND user_id=%s AND status='ACTIVE'", (str(tenant_id), str(actor_uid))).fetchone()
            if mine and str(mine['id']) != str(m['id']):
                db.execute("UPDATE org_memberships SET kind='MEMBER' WHERE id=%s", (mine['id'],))
                db.execute("UPDATE org_grants SET status='ENDED', updated_at=now() WHERE membership_id=%s AND role_code='OWNER' AND status='ACTIVE'", (mine['id'],))
        store.audit(db, actor, 'MAKE_OWNER', 'membership', m['id'], None, {'owner': m['username'], 'previous_steps_down': step_down}, reason)
        svc.notice(db, tenant_id, 'OWNER', f"{actor} made {m['username']} an owner" + (' and stepped down' if step_down else ''), {'membership_id': str(m['id'])})
    return {'owner': m['username'], 'stepped_down': step_down}


# ---------- invitations ----------

def invite(actor: str, tenant_id, *, purpose: str, role_code: str | None, days: int, note: str, email: str | None, name: str,
           scope: dict | None, base_url: str) -> dict:
    out = svc.create_invite(actor, tenant_id, purpose, role_code, days, note)
    with store.transaction('update') as db:
        db.execute('UPDATE org_invites SET email=%s, invited_name=%s, scope=%s WHERE id=%s', (email or None, name or '', Jsonb(scope or {}), out['id']))
        org = db.execute('SELECT name FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone() if tenant_id else None
    link = f"{base_url.rstrip('/')}/?invite={out['code']}"
    sent = _send_invite(email, name, (org or {}).get('name') or 'COREI', actor, link, out['code'], out['expires_at'])
    if sent:
        with store.transaction('update') as db:
            db.execute('UPDATE org_invites SET sent_at=now() WHERE id=%s', (out['id'],))
    return out | {'link': link, 'emailed': sent, 'email_configured': security.email_configured()}


def _send_invite(email, name, org_name, actor, link, code, expires) -> bool:
    return security.send_email(email, f'You are invited to {org_name} on COREI',
                               f"Hello{' ' + name if name else ''},\n\n{actor} invited you to {org_name}.\n"
                               f'Open this link to create your login: {link}\n(or enter the code {code} on the sign-in page › Create an account)\n'
                               f'The invitation works once, until {str(expires)[:16]} UTC.')


INVITE_COLS = """i.id, i.tenant_id, i.purpose, i.role_code, i.note, i.created_by, i.created_at, i.expires_at, i.used_by, i.used_at, i.email,
                 i.invited_name, i.scope, i.revoked_at, i.revoked_by, i.sent_at,
                 CASE WHEN i.revoked_at IS NOT NULL THEN 'REVOKED' WHEN i.used_at IS NOT NULL THEN 'USED' WHEN i.expires_at < now() THEN 'EXPIRED'
                      ELSE 'PENDING' END AS state"""


def list_invites(db, tenant_id=None) -> list[dict]:
    q = f'SELECT {INVITE_COLS}, t.code AS tenant_code, t.name AS tenant_name FROM org_invites i LEFT JOIN org_tenants t ON t.id=i.tenant_id'
    rows = db.execute(q + (' WHERE i.tenant_id=%s' if tenant_id else '') + ' ORDER BY i.created_at DESC LIMIT 500',
                      (str(tenant_id),) if tenant_id else ()).fetchall()
    return [store.clean(dict(r)) for r in rows]


def _invite_row(db, invite_id, tenant_id) -> dict:
    r = db.execute('SELECT * FROM org_invites WHERE id=%s' + (' AND tenant_id=%s' if tenant_id else '') + ' FOR UPDATE',
                   (str(invite_id), *([str(tenant_id)] if tenant_id else []))).fetchone()
    if not r:
        raise HTTPException(404, 'Invitation not found.')
    return dict(r)


def revoke_invite(actor: str, tenant_id, invite_id, reason: str) -> dict:
    with store.transaction('update') as db:
        r = _invite_row(db, invite_id, tenant_id)
        if r['used_at'] or r['revoked_at']:
            raise HTTPException(409, 'This invitation was already used or revoked.')
        db.execute('UPDATE org_invites SET revoked_at=now(), revoked_by=%s WHERE id=%s', (actor, r['id']))
        store.audit(db, actor, 'REVOKE', 'invite', r['id'], None, {'revoked': True}, reason)
    return {'revoked': True}


def resend_invite(actor: str, tenant_id, invite_id, days: int, base_url: str) -> dict:
    """A new code (the old one stops working) and a new expiry; e-mailed when there is an address and e-mail is set up."""
    code = secrets.token_urlsafe(18)
    with store.transaction('update') as db:
        r = _invite_row(db, invite_id, tenant_id)
        if r['used_at'] or r['revoked_at']:
            raise HTTPException(409, 'This invitation was already used or revoked: make a new one.')
        after = db.execute("UPDATE org_invites SET code_hash=%s, expires_at=now() + %s * interval '1 day' WHERE id=%s RETURNING expires_at",
                           (svc._hash(code), days, r['id'])).fetchone()
        org = db.execute('SELECT name FROM org_tenants WHERE id=%s', (r['tenant_id'],)).fetchone() if r['tenant_id'] else None
        store.audit(db, actor, 'RESEND', 'invite', r['id'], None, {'expires_at': after['expires_at']}, 'new code')
    link = f"{base_url.rstrip('/')}/?invite={code}"
    sent = _send_invite(r['email'], r['invited_name'], (org or {}).get('name') or 'COREI', actor, link, code, after['expires_at'])
    if sent:
        with store.transaction('update') as db:
            db.execute('UPDATE org_invites SET sent_at=now() WHERE id=%s', (r['id'],))
    return {'code': code, 'link': link, 'expires_at': after['expires_at'], 'emailed': sent}


def invite_details(code: str) -> dict:
    """L2 (public): what an invitation is for, so sign-up asks only what is still open. Says nothing for a bad code."""
    with store.transaction('read') as db:
        r = db.execute(f"""SELECT {INVITE_COLS}, t.name AS tenant_name, t.kind AS tenant_kind, t.base_currency, t.jurisdiction
                           FROM org_invites i LEFT JOIN org_tenants t ON t.id=i.tenant_id WHERE i.code_hash=%s""", (svc._hash(code),)).fetchone()
        if not r or r['state'] != 'PENDING':
            raise HTTPException(404, 'This invitation is not valid (used, revoked or expired). Ask for a new one.')
        role = None
        if r['role_code']:
            role = (cat.TEMPLATES.get(r['role_code']) or {}).get('name') or r['role_code']
        access = (r['scope'] or {}).get('access')
    return {'purpose': r['purpose'], 'organisation': r['tenant_name'], 'kind': r['tenant_kind'], 'role': role, 'invited_by': r['created_by'],
            'name': r['invited_name'], 'email': r['email'], 'expires_at': str(r['expires_at']), 'access': access,
            'asks_for_organisation': r['purpose'] != 'JOIN', 'login': (r['scope'] or {}).get('login')}


# ---------- groups (desks, teams) ----------

def list_groups(db, tenant_id) -> list[dict]:
    rows = db.execute("""SELECT g.*, COALESCE((SELECT json_agg(json_build_object('membership_id', gm.membership_id, 'username', u.username,
                                  'display_name', u.display_name) ORDER BY u.username) FROM org_group_members gm JOIN org_memberships m ON m.id=gm.membership_id
                                  JOIN cfg_users u ON u.id=m.user_id WHERE gm.group_id=g.id AND m.status<>'ENDED'), '[]') AS members
                           FROM org_groups g WHERE g.tenant_id=%s ORDER BY g.name""", (str(tenant_id),)).fetchall()
    return [store.clean(dict(r)) for r in rows]


def save_group(actor: str, tenant_id, group_id, name: str, description: str, members: list[UUID]) -> dict:
    with store.transaction('write') as db:
        if group_id:
            before = db.execute('SELECT * FROM org_groups WHERE id=%s AND tenant_id=%s FOR UPDATE', (str(group_id), str(tenant_id))).fetchone()
            if not before:
                raise HTTPException(404, 'Group not found.')
            db.execute('UPDATE org_groups SET name=%s, description=%s WHERE id=%s', (name, description, str(group_id)))
        else:
            group_id = uuid4()
            if db.execute('SELECT 1 FROM org_groups WHERE tenant_id=%s AND name=%s', (str(tenant_id), name)).fetchone():
                raise HTTPException(409, f'A group named {name} exists.')
            db.execute('INSERT INTO org_groups(id, tenant_id, name, description, created_by) VALUES (%s,%s,%s,%s,%s)',
                       (group_id, str(tenant_id), name, description, actor))
        db.execute('DELETE FROM org_group_members WHERE group_id=%s', (str(group_id),))
        for mid in members:
            if not db.execute('SELECT 1 FROM org_memberships WHERE id=%s AND tenant_id=%s', (str(mid), str(tenant_id))).fetchone():
                raise HTTPException(422, 'A chosen person is not in this organisation.')
            db.execute('INSERT INTO org_group_members(group_id, membership_id, tenant_id, added_by) VALUES (%s,%s,%s,%s)',
                       (str(group_id), str(mid), str(tenant_id), actor))
        store.audit(db, actor, 'SAVE', 'group', group_id, None, {'name': name, 'members': len(members)}, description)
        return [g for g in list_groups(db, tenant_id) if str(g['id']) == str(group_id)][0]


def delete_group(actor: str, tenant_id, group_id) -> None:
    with store.transaction('delete') as db:
        r = db.execute('DELETE FROM org_groups WHERE id=%s AND tenant_id=%s RETURNING *', (str(group_id), str(tenant_id))).fetchone()
        if not r:
            raise HTTPException(404, 'Group not found.')
        store.audit(db, actor, 'DELETE', 'group', group_id, store.clean(dict(r)), None, '')


def grant_group_role(actor: str, tenant_id, group_id, role_code: str, scope_kind: str, scope_ids: list, ends_at, reason: str) -> dict:
    """T18: the role is proposed for every person in the group (the organisation's approval rule applies to each)."""
    with store.transaction('read') as db:
        members = [r['membership_id'] for r in db.execute("""SELECT gm.membership_id FROM org_group_members gm JOIN org_memberships m ON m.id=gm.membership_id
                                                             WHERE gm.group_id=%s AND gm.tenant_id=%s AND m.status='ACTIVE'""",
                                                          (str(group_id), str(tenant_id))).fetchall()]
    if not members:
        raise HTTPException(409, 'The group has no active people.')
    out, skipped = [], []
    for mid in members:
        try:
            out.append(svc.propose_grant(actor, tenant_id, membership_id=mid, role_code=role_code, scope_kind=scope_kind, scope_ids=scope_ids,
                                         ends_at=ends_at, reason=reason or 'role for the group'))
        except HTTPException as e:
            skipped.append({'membership_id': str(mid), 'reason': str(e.detail)})
    return {'granted': len(out), 'active': sum(1 for g in out if g['status'] == 'ACTIVE'), 'skipped': skipped}


# ---------- bulk add (CSV) ----------

def import_people(actor: str, tenant_id, text: str, mode: str, days: int, base_url: str) -> dict:
    """T8: columns login,name,email,role (a header row is optional). INVITE makes an invitation per row (e-mailed when
    possible); PASSWORD makes the login with a temporary password the person changes at first sign-in. Every row is
    checked first; nothing is created when a row is wrong."""
    rows = [r for r in csv.reader(io.StringIO(text.strip())) if any(c.strip() for c in r)]
    if rows and rows[0] and rows[0][0].strip().lower() in ('login', 'username', 'user'):
        rows = rows[1:]
    if not rows:
        raise HTTPException(422, 'No rows: give one person per line as login,name,email,role.')
    if len(rows) > 500:
        raise HTTPException(422, 'At most 500 people per import.')
    import re
    parsed, errors = [], []
    with store.transaction('read') as db:
        for i, r in enumerate(rows, 1):
            login = (r[0] if r else '').strip().lower()
            name, email, role = [(r[k].strip() if len(r) > k else '') for k in (1, 2, 3)]
            if not re.fullmatch(r'[a-z0-9._@-]{3,80}', login):
                errors.append(f'line {i}: login "{login}" — 3 to 80 letters, digits, . _ @ -')
            if email and '@' not in email:
                errors.append(f'line {i}: e-mail "{email}" is not an address')
            if role and not svc._known_role(db, tenant_id, role.upper()):
                errors.append(f'line {i}: unknown role "{role}"')
            if mode == 'PASSWORD' and svc._user(db, login):
                errors.append(f'line {i}: login "{login}" exists (add the person by login instead)')
            parsed.append((login, name, email, role.upper() or None))
    if errors:
        raise HTTPException(422, {'message': f'{len(errors)} line(s) need fixing; nothing was created.', 'errors': errors[:50]})
    results = []
    for login, name, email, role in parsed:
        if mode == 'INVITE':
            r = invite(actor, tenant_id, purpose='JOIN', role_code=role, days=days, note=f'import: {login}', email=email, name=name or login,
                       scope=None, base_url=base_url)
            results.append({'login': login, 'invitation': r['code'], 'link': r['link'], 'emailed': r['emailed']})
        else:
            temp = secrets.token_urlsafe(9)
            svc.add_member(actor, tenant_id, username=login, display_name=name or login, password=temp, email=email or None, role_code=role)
            results.append({'login': login, 'temporary_password': temp})
    return {'created': len(results), 'mode': mode, 'people': results, 'note': 'Codes and passwords are shown once: copy or download them now.'}


# ---------- my account ----------

def my_profile(db, uid) -> dict:
    u = db.execute('SELECT username, display_name, email, phone, mfa_enabled_at, last_login_at, password_changed_at, created_at FROM cfg_users WHERE id=%s',
                   (str(uid),)).fetchone()
    return store.clean(dict(u))


def save_profile(actor: str, uid, display_name: str, email: str | None, phone: str) -> dict:
    with store.transaction('update') as db:
        if email and db.execute('SELECT 1 FROM cfg_users WHERE lower(email)=lower(%s) AND id<>%s', (email, str(uid))).fetchone():
            raise HTTPException(409, 'Another login already uses this e-mail address.')
        before = db.execute('SELECT display_name, email, phone FROM cfg_users WHERE id=%s FOR UPDATE', (str(uid),)).fetchone()
        db.execute('UPDATE cfg_users SET display_name=%s, email=%s, phone=%s, version=version+1, updated_at=now() WHERE id=%s',
                   (display_name or actor, email or None, phone or '', str(uid)))
        store.audit(db, actor, 'EDIT_PROFILE', 'user', uid, dict(before), {'display_name': display_name, 'email': email, 'phone': phone}, 'own profile')
        return my_profile(db, uid)


def _session_id(token_hash: bytes) -> str:
    return token_hash.hex()[:16]


def my_sessions(db, uid, current_hash: bytes | None) -> list[dict]:
    rows = db.execute('SELECT token_hash, created_at, last_seen_at, expires_at, ip, user_agent, tenant_id FROM cfg_sessions '
                      'WHERE user_id=%s AND expires_at > now() ORDER BY last_seen_at DESC NULLS LAST', (str(uid),)).fetchall()
    return [{'id': _session_id(bytes(r['token_hash'])), 'current': bool(current_hash) and bytes(r['token_hash']) == current_hash,
             'device': security.device_name(r['user_agent']), 'ip': r['ip'] or '', 'started': r['created_at'], 'last_seen': r['last_seen_at'],
             'expires': r['expires_at'], 'user_agent': r['user_agent']} for r in rows]


def end_my_session(actor: str, uid, session_id: str) -> dict:
    with store.transaction('delete') as db:
        for r in db.execute('SELECT token_hash FROM cfg_sessions WHERE user_id=%s', (str(uid),)).fetchall():
            if _session_id(bytes(r['token_hash'])) == session_id:
                db.execute('DELETE FROM cfg_sessions WHERE token_hash=%s', (r['token_hash'],))
                store.audit(db, actor, 'END_SESSION', 'user', uid, None, {'session': session_id}, 'signed out one device')
                return {'ended': 1}
    raise HTTPException(404, 'That session has already ended.')


SIGN_IN_ACTIONS = ('SIGN_IN', 'SIGN_IN_FAILED', 'SIGN_IN_BLOCKED', 'CHANGE_PASSWORD', 'RESET_PASSWORD', 'PASSWORD_FORGOTTEN', 'MFA_ENABLED',
                   'MFA_DISABLED', 'MFA_RESET', 'MFA_RECOVERY_CODES', 'LOCK', 'UNLOCK', 'END_SESSIONS', 'END_SESSION', 'REAUTH_FAILED')


def my_history(db, uid, username: str, limit: int = 100) -> list[dict]:
    rows = db.execute("""SELECT occurred_at AS at, actor, action, after_state, reason FROM cfg_audit_log WHERE entity='user' AND entity_id=%s
                         AND action = ANY(%s) ORDER BY id DESC LIMIT %s""", (str(uid), list(SIGN_IN_ACTIONS), limit)).fetchall()
    out = []
    for r in rows:
        a = r['after_state'] or {}
        if isinstance(a, str):
            import json
            a = json.loads(a)
        out.append({'at': r['at'], 'action': r['action'], 'by': r['actor'] if r['actor'] != username else 'you', 'ip': a.get('ip', ''),
                    'device': a.get('device', ''), 'note': r['reason'] or ''})
    return [store.clean(x) for x in out]


def shared_with_me(db, uid) -> list[dict]:
    rows = db.execute("""SELECT g.id, g.role_code, g.scope_ids, g.ends_at, g.created_at, g.proposed_by, t.name AS organisation, t.id AS tenant_id
                         FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN org_tenants t ON t.id=g.tenant_id
                         WHERE m.user_id=%s AND g.origin='DELEGATION' AND g.status='ACTIVE' ORDER BY g.created_at DESC""", (str(uid),)).fetchall()
    return [store.clean(dict(r)) | {'access': 'Trade' if r['role_code'] == 'DELEGATE_TRADER' else 'View', 'accounts': len(r['scope_ids'] or [])}
            for r in rows]


def decline_shared(actor: str, uid, grant_id) -> dict:
    """F3: the person given access may decline it (the owner is told)."""
    with store.transaction('read') as db:
        g = db.execute("""SELECT g.* FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id WHERE g.id=%s AND m.user_id=%s
                          AND g.origin='DELEGATION'""", (str(grant_id), str(uid))).fetchone()
    if not g:
        raise HTTPException(404, 'No such shared access.')
    r = svc.end_grant(actor, g['tenant_id'], grant_id, 'declined by the person it was shared with')
    with store.transaction('write') as db:
        svc.notice(db, g['tenant_id'], 'DELEGATION', f'{actor} declined the access shared with them', {'grant_id': str(grant_id)})
    return r


# ---------- the organisation ----------

PROFILE_KEYS = ('legal_name', 'address', 'contact_email', 'contact_phone', 'time_zone', 'language', 'logo_url', 'website', 'tax_id')


def save_profile_org(actor: str, tenant_id, *, name: str | None, profile: dict, base_currency: str | None, registration: dict | None,
                     kind: str | None, reason: str) -> dict:
    bad = [k for k in profile if k not in PROFILE_KEYS]
    if bad:
        raise HTTPException(422, 'Unknown detail: ' + ', '.join(bad))
    with store.transaction('update') as db:
        t = db.execute('SELECT * FROM org_tenants WHERE id=%s FOR UPDATE', (str(tenant_id),)).fetchone()
        settings = dict(t['settings'] or {})
        new_kind = t['kind']
        if kind:   # S6: FIRM, INDIVIDUAL or FAMILY (a family is an individual organisation shared with relatives)
            new_kind = 'INDIVIDUAL' if kind == 'FAMILY' else kind
            settings['family'] = kind == 'FAMILY'
            if new_kind != t['kind']:
                settings.setdefault('duty_set', 'FULL' if new_kind == 'FIRM' else 'INDIVIDUAL')
        after = db.execute("""UPDATE org_tenants SET name=%s, profile=%s, base_currency=%s, registration=%s, kind=%s, settings=%s, version=version+1,
                              updated_at=now() WHERE id=%s RETURNING *""",
                           (name or t['name'], Jsonb(dict(t['profile'] or {}) | profile), base_currency or t['base_currency'],
                            Jsonb(registration if registration is not None else (t['registration'] or {})), new_kind, Jsonb(settings), str(tenant_id))).fetchone()
        store.audit(db, actor, 'PROFILE', 'organisation', tenant_id, store.clean(dict(t)), store.clean(dict(after)), reason)
        return store.clean(dict(after))


def close_organisation(actor: str, tenant_id, membership_id, confirm: str, reason: str) -> dict:
    """S3: the owner closes the organisation: archived (read-only, nobody can trade in it), sessions in it end. The
    platform can reopen it, or delete it."""
    if str(tenant_id) == str(HOME):
        raise HTTPException(409, 'The home organisation (the platform itself) cannot be closed.')
    with store.transaction('update') as db:
        t = db.execute('SELECT * FROM org_tenants WHERE id=%s FOR UPDATE', (str(tenant_id),)).fetchone()
        if not membership_id or not _is_owner(db, membership_id):
            raise HTTPException(403, 'Only an owner closes the organisation.')
        if confirm.strip() != t['name']:
            raise HTTPException(422, f'Type the organisation name exactly ("{t["name"]}") to close it.')
        db.execute("UPDATE org_tenants SET status='ARCHIVED', version=version+1, updated_at=now() WHERE id=%s", (str(tenant_id),))
        db.execute('DELETE FROM cfg_sessions WHERE tenant_id=%s', (str(tenant_id),))
        store.audit(db, actor, 'CLOSE', 'organisation', tenant_id, {'status': t['status']}, {'status': 'ARCHIVED'}, reason)
    return {'closed': True}


def settings_history(db, tenant_id, limit: int = 100) -> list[dict]:
    rows = db.execute("""SELECT occurred_at AS at, actor, action, before_state, after_state, reason FROM cfg_audit_log
                         WHERE entity='organisation' AND entity_id=%s AND action IN ('SETTINGS','PROFILE','UPDATE','CLOSE','DELETE')
                         ORDER BY id DESC LIMIT %s""", (str(tenant_id), limit)).fetchall()
    out = []
    for r in rows:
        import json
        b, a = r['before_state'] or {}, r['after_state'] or {}
        b, a = (json.loads(b) if isinstance(b, str) else b), (json.loads(a) if isinstance(a, str) else a)
        bs, as_ = (b.get('settings') or {}), (a.get('settings') or {})
        changed = sorted({k for k in set(bs) | set(as_) if bs.get(k) != as_.get(k)} |
                         {k for k in ('name', 'status', 'plan', 'kind', 'base_currency', 'jurisdiction', 'profile', 'limits', 'billing', 'features')
                          if k in a and b.get(k) != a.get(k)})
        out.append({'at': r['at'], 'actor': r['actor'], 'action': r['action'], 'changed': changed, 'reason': r['reason'],
                    'before': {k: bs.get(k, b.get(k)) for k in changed}, 'after': {k: as_.get(k, a.get(k)) for k in changed}})
    return [store.clean(x) for x in out]


# ---------- platform ----------

def delete_organisation(actor: str, tenant_id, confirm: str, reason: str) -> dict:
    """O2: the organisation is deleted for its people: hidden, every membership ended, logins that belong only to it deleted,
    sessions ended. Its trading records and audit stay (retention); the platform sees it under "Deleted"."""
    if str(tenant_id) == str(HOME):
        raise HTTPException(409, 'The home organisation cannot be deleted.')
    with store.transaction('update') as db:
        t = db.execute('SELECT * FROM org_tenants WHERE id=%s FOR UPDATE', (str(tenant_id),)).fetchone()
        if not t:
            raise HTTPException(404, 'Organisation not found.')
        if confirm.strip() != t['code']:
            raise HTTPException(422, f'Type the organisation code exactly ("{t["code"]}") to delete it.')
        live = db.execute("""SELECT count(*) AS n FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                             WHERE a.tenant_id=%s AND c.environment='LIVE' AND a.status='ACTIVE'""", (str(tenant_id),)).fetchone()['n']
        if live:
            raise HTTPException(409, f'{live} live account(s) are still active in it: archive them first (Setup › Accounts).')
        users = [r for r in db.execute("""SELECT u.id, u.username FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id WHERE m.tenant_id=%s
                                          AND COALESCE(u.home_tenant_id, %s)=%s AND u.status<>'DELETED' AND cardinality(u.platform_roles)=0
                                          AND NOT EXISTS (SELECT 1 FROM org_memberships o WHERE o.user_id=u.id AND o.tenant_id<>%s AND o.status<>'ENDED')""",
                                       (str(tenant_id), str(HOME), str(tenant_id), str(tenant_id))).fetchall()]
        db.execute("UPDATE org_memberships SET status='ENDED', ended_at=COALESCE(ended_at, now()) WHERE tenant_id=%s", (str(tenant_id),))
        db.execute("UPDATE org_grants SET status='ENDED', updated_at=now() WHERE tenant_id=%s AND status IN ('PROPOSED','ACTIVE','SUSPENDED')", (str(tenant_id),))
        db.execute("UPDATE org_invites SET revoked_at=COALESCE(revoked_at, now()), revoked_by=COALESCE(revoked_by, %s) WHERE tenant_id=%s AND used_at IS NULL",
                   (actor, str(tenant_id)))
        db.execute('DELETE FROM cfg_sessions WHERE tenant_id=%s', (str(tenant_id),))
        for u in users:
            _delete_login(db, actor, u['id'], u['username'], f"organisation {t['code']} deleted")
        db.execute("UPDATE org_tenants SET status='DELETED', deleted_at=now(), version=version+1, updated_at=now() WHERE id=%s", (str(tenant_id),))
        store.audit(db, actor, 'DELETE', 'organisation', tenant_id, {'status': t['status']}, {'status': 'DELETED', 'logins_deleted': len(users)}, reason)
    return {'deleted': True, 'logins_deleted': [u['username'] for u in users]}


def platform_users(db) -> list[dict]:
    rows = db.execute("""SELECT u.id, u.username, u.display_name, u.email, u.phone, u.status, u.roles, u.platform_roles, u.home_tenant_id, u.last_login_at,
                                u.created_at, u.deleted_at, u.locked_until > now() AS locked_out, u.failed_attempts, u.mfa_enabled_at IS NOT NULL AS mfa,
                                h.code AS home_code, h.name AS home_name,
                                (SELECT count(*) FROM cfg_sessions s WHERE s.user_id=u.id AND s.expires_at > now()) AS sessions,
                                COALESCE((SELECT json_agg(json_build_object('tenant_id', t.id, 'tenant', t.code, 'name', t.name, 'kind', m.kind, 'status', m.status,
                                          'membership_id', m.id) ORDER BY t.code) FROM org_memberships m
                                          JOIN org_tenants t ON t.id=m.tenant_id WHERE m.user_id=u.id), '[]') AS memberships,
                                COALESCE((SELECT json_agg(json_build_object('old_name', x.old_name, 'renamed_by', x.renamed_by, 'renamed_at', x.renamed_at)
                                          ORDER BY x.renamed_at DESC) FROM cfg_user_renames x WHERE x.user_id=u.id), '[]') AS former_names
                           FROM cfg_users u LEFT JOIN org_tenants h ON h.id=COALESCE(u.home_tenant_id, %s) ORDER BY u.username""", (str(HOME),)).fetchall()
    out = []
    for r in rows:
        r = dict(r)
        active = [m for m in r['memberships'] if m['status'] == 'ACTIVE']
        r['flags'] = [f for f, on in (('no organisation', not active and not r['roles'] and not r['platform_roles'] and r['status'] != 'DELETED'),
                                      ('never signed in', not r['last_login_at'] and r['status'] != 'DELETED'),
                                      ('locked out', bool(r['locked_out'])), ('no two-factor', not r['mfa'] and r['status'] == 'ACTIVE'),
                                      ('owner without e-mail', not r['email'] and r['status'] == 'ACTIVE' and any(m['kind'] == 'OWNER' for m in active))) if on]
        out.append(store.clean(r))
    return out


def user_action(actor: str, actor_uid, user_id, action: str, reason: str, temporary_password: str | None = None) -> dict:
    """U1: lock, unlock, delete, reset password (temporary), reset two-factor, end sessions — for any login (platform)."""
    from .. import operator_auth as oa
    with store.transaction('update') as db:
        u = db.execute('SELECT * FROM cfg_users WHERE id=%s FOR UPDATE', (str(user_id),)).fetchone()
        if not u:
            raise HTTPException(404, 'Login not found.')
        if action in ('LOCK', 'DELETE') and str(u['id']) == str(actor_uid):
            raise HTTPException(409, f'You cannot {action.lower()} your own login.')
        if action in ('LOCK', 'DELETE') and 'PLATFORM_OWNER' in (u['platform_roles'] or []):
            n = db.execute("SELECT count(*) AS n FROM cfg_users WHERE 'PLATFORM_OWNER' = ANY(platform_roles) AND status='ACTIVE'").fetchone()['n']
            if n <= 1:
                raise HTTPException(409, 'This is the only platform owner: appoint another first.')
        if action == 'LOCK':
            _lock(db, actor, u['id'], True, reason)
        elif action == 'UNLOCK':
            _lock(db, actor, u['id'], False, reason)
        elif action == 'DELETE':
            _delete_login(db, actor, u['id'], u['username'], reason)
        elif action == 'RESET_MFA':
            _reset_mfa(db, actor, u['id'], reason)
        elif action == 'END_SESSIONS':
            n = db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (u['id'],)).rowcount
            store.audit(db, actor, 'END_SESSIONS', 'user', u['id'], None, {'ended': n}, reason)
        elif action == 'RESET_PASSWORD':
            if not temporary_password:
                raise HTTPException(422, 'Give a temporary password.')
            oa.password_rules(temporary_password, u['username'])
            db.execute('UPDATE cfg_users SET password_hash=%s, must_change_password=true, failed_attempts=0, locked_until=NULL WHERE id=%s',
                       (oa.hash_password(temporary_password), u['id']))
            db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (u['id'],))
            db.execute('UPDATE org_password_resets SET used_at=now(), handled_by=%s WHERE user_id=%s AND used_at IS NULL', (actor, u['id']))
            store.audit(db, actor, 'RESET_PASSWORD', 'user', u['id'], None, {'must_change_password': True}, reason)
        else:
            raise HTTPException(422, 'Unknown action.')
    return {'done': action, 'username': u['username']}


def create_login(actor: str, *, username: str, display_name: str, email: str | None, temporary_password: str, tenant_id, role_code: str | None) -> dict:
    """U3: a login from Platform › Users, optionally placed in an organisation with a role."""
    from .. import operator_auth as oa
    username = username.strip().lower()
    oa.password_rules(temporary_password, username)
    if tenant_id:
        return svc.add_member(actor, tenant_id, username=username, display_name=display_name, password=temporary_password, email=email, role_code=role_code)
    with store.transaction('write') as db:
        if svc._user(db, username):
            raise HTTPException(409, 'This login is taken.')
        uid = uuid4()
        db.execute("""INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password, email, home_tenant_id)
                      VALUES (%s,%s,%s,%s,'{}',true,%s,%s)""", (uid, username, display_name or username, oa.hash_password(temporary_password), email, str(HOME)))
        store.audit(db, actor, 'CREATE', 'user', uid, None, {'username': username}, 'created from Platform › Users')
    return {'user': {'id': str(uid), 'username': username}}


def password_requests(db, tenant_id) -> list[dict]:
    """Forgotten-password requests waiting for an administrator (no e-mail on file, or e-mail not configured)."""
    rows = db.execute("""SELECT r.id, r.created_at, r.requested_ip, u.username, u.display_name, m.id AS membership_id FROM org_password_resets r
                         JOIN cfg_users u ON u.id=r.user_id JOIN org_memberships m ON m.user_id=u.id AND m.tenant_id=%s
                         WHERE r.token_hash IS NULL AND r.used_at IS NULL AND r.created_at > now() - interval '14 days'
                         AND COALESCE(u.home_tenant_id, %s)=%s ORDER BY r.created_at""", (str(tenant_id), str(HOME), str(tenant_id))).fetchall()
    return [store.clean(dict(r)) for r in rows]


def dismiss_password_request(actor: str, tenant_id, request_id) -> None:
    with store.transaction('update') as db:
        r = db.execute("""UPDATE org_password_resets r SET used_at=now(), handled_by=%s FROM org_memberships m
                          WHERE r.id=%s AND m.user_id=r.user_id AND m.tenant_id=%s AND r.used_at IS NULL RETURNING r.user_id""",
                       (actor + ' (dismissed)', str(request_id), str(tenant_id))).fetchone()
        if not r:
            raise HTTPException(404, 'Request not found or already handled.')
        store.audit(db, actor, 'DISMISS', 'user', r['user_id'], None, None, 'forgotten-password request dismissed')


# ---------- approvals, reviews and shared access (A1-A2, V1-V2, F2) ----------

def approvals_more(db, tenant_id) -> dict:
    """What else waits for a decision in this organisation (change requests: limits, live trading, strategies, connections)
    and the decisions already taken, so the inbox is the one place to look."""
    changes = [store.clean(dict(r)) for r in db.execute("""SELECT id, entity, action, summary, requested_by, requested_at FROM cfg_change_requests
                                                           WHERE status='PENDING' AND (tenant_id=%s OR tenant_id IS NULL) ORDER BY requested_at""",
                                                        (str(tenant_id),)).fetchall()]
    history = [store.clean(dict(r)) for r in db.execute("""SELECT a.occurred_at AS at, a.actor, a.action, a.entity, a.reason,
                                                            (SELECT u.username FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN cfg_users u ON u.id=m.user_id
                                                               WHERE a.entity='grant' AND g.id::text=a.entity_id) AS subject,
                                                            (SELECT g.role_code FROM org_grants g WHERE a.entity='grant' AND g.id::text=a.entity_id) AS role_code
                                                            FROM cfg_audit_log a WHERE a.tenant_id=%s AND (a.entity='grant' AND a.action IN ('APPROVE','REJECT')
                                                              OR a.entity='consent' AND a.action IN ('APPROVE','REJECT','GRANT','DENY')
                                                              OR a.action IN ('REVIEW_CONFIRM','SELF_APPROVAL_REVIEWED'))
                                                            ORDER BY a.id DESC LIMIT 100""", (str(tenant_id),)).fetchall()]
    return {'changes': changes, 'history': history, 'password_requests': password_requests(db, tenant_id)}


def approve_all(actor: str, tenant_id, note: str) -> dict:
    """A2: every role request the caller may approve; the separation-of-duty and second-person rules still apply to each."""
    with store.transaction('read') as db:
        ids = [r['id'] for r in db.execute("SELECT id FROM org_grants WHERE tenant_id=%s AND status='PROPOSED' ORDER BY created_at", (str(tenant_id),)).fetchall()]
    done, skipped = 0, []
    for gid in ids:
        try:
            svc.decide_grant(actor, tenant_id, gid, True, note or 'approved with Approve all')
            done += 1
        except HTTPException as e:
            skipped.append({'grant_id': str(gid), 'reason': str(e.detail)})
    return {'approved': done, 'skipped': skipped}


def reviews_page(db, tenant_id) -> dict:
    t = dict(db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(tenant_id),)).fetchone())
    days = svc.review_days(db, t)
    campaign = (t.get('settings') or {}).get('review_campaign')
    rows = db.execute(f"""SELECT g.*, u.username, COALESCE(g.reviewed_at, g.approved_at, g.created_at) + %s * interval '1 day' AS due_at
                           FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN cfg_users u ON u.id=m.user_id
                           WHERE g.tenant_id=%s AND {svc.ACTIVE_GRANT} ORDER BY due_at""", (days, str(tenant_id))).fetchall()
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    due, upcoming = [], []
    for r in rows:
        r = store.clean(dict(r))
        in_campaign = bool(campaign) and (not r.get('reviewed_at') or _dt(r['reviewed_at']) < _dt(campaign['started_at']))
        r['in_campaign'] = in_campaign
        if in_campaign or _dt(r['due_at']) <= now:
            due.append(r)
        elif _dt(r['due_at']) <= now + timedelta(days=30):
            upcoming.append(r)
    history = [store.clean(dict(x)) for x in db.execute("""SELECT a.occurred_at AS at, a.actor, a.action, a.reason,
                                                          (SELECT u.username FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN cfg_users u ON u.id=m.user_id
                                                             WHERE g.id::text=a.entity_id) AS subject,
                                                          (SELECT g.role_code FROM org_grants g WHERE g.id::text=a.entity_id) AS role_code
                                                          FROM cfg_audit_log a WHERE a.tenant_id=%s AND a.entity='grant'
                                                          AND (a.action='REVIEW_CONFIRM' OR a.action='END' AND a.reason LIKE 'access review:%%')
                                                          ORDER BY a.id DESC LIMIT 100""", (str(tenant_id),)).fetchall()]
    return {'due': due, 'upcoming': upcoming, 'history': history, 'review_days': days, 'campaign': campaign}


def _dt(v):
    from datetime import datetime
    return v if not isinstance(v, str) else datetime.fromisoformat(v)


def start_campaign(actor: str, tenant_id, deadline, note: str) -> dict:
    """V2: every active role of the organisation is reviewed by the deadline; reviewers get a notice."""
    from datetime import datetime, timezone
    with store.transaction('update') as db:
        t = db.execute('SELECT settings FROM org_tenants WHERE id=%s FOR UPDATE', (str(tenant_id),)).fetchone()
        camp = {'started_at': datetime.now(timezone.utc).isoformat(), 'deadline': str(deadline), 'by': actor, 'note': note}
        db.execute('UPDATE org_tenants SET settings=%s, version=version+1 WHERE id=%s', (Jsonb(dict(t['settings'] or {}) | {'review_campaign': camp}), str(tenant_id)))
        n = db.execute(f"SELECT count(*) AS n FROM org_grants g WHERE g.tenant_id=%s AND {svc.ACTIVE_GRANT}", (str(tenant_id),)).fetchone()['n']
        svc.notice(db, tenant_id, 'REVIEW', f'{actor} started an access review of {n} role(s), due {str(deadline)[:10]}', {'deadline': str(deadline)})
        store.audit(db, actor, 'SETTINGS', 'organisation', tenant_id, None, {'settings': {'review_campaign': camp}}, note or 'access review campaign')
    return camp | {'roles': n}


def end_campaign(actor: str, tenant_id) -> dict:
    with store.transaction('update') as db:
        t = db.execute('SELECT settings FROM org_tenants WHERE id=%s FOR UPDATE', (str(tenant_id),)).fetchone()
        s = dict(t['settings'] or {})
        camp = s.pop('review_campaign', None)
        db.execute('UPDATE org_tenants SET settings=%s, version=version+1 WHERE id=%s', (Jsonb(s), str(tenant_id)))
        store.audit(db, actor, 'SETTINGS', 'organisation', tenant_id, {'settings': {'review_campaign': camp}}, {'settings': {'review_campaign': None}}, 'review campaign closed')
    return {'ended': True}


def edit_delegation(actor: str, tenant_id, grant_id, *, access: str, account_ids: list, ends_at, reason: str) -> dict:
    """F2: change shared access (view ↔ trade, accounts, end date): the old grant ends and the new one starts at once."""
    with store.transaction('read') as db:
        g = db.execute("""SELECT g.*, u.username FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id JOIN cfg_users u ON u.id=m.user_id
                          WHERE g.id=%s AND g.tenant_id=%s AND g.origin='DELEGATION'""", (str(grant_id), str(tenant_id))).fetchone()
    if not g:
        raise HTTPException(404, 'Shared access not found.')
    svc.end_grant(actor, tenant_id, grant_id, f'changed: {reason}')
    return svc.delegate(actor, tenant_id, username=g['username'], account_ids=account_ids, access=access, ends_at=ends_at, reason=reason)


def find_login(db, q: str) -> list[dict]:
    """F1: find a person to share with by exact login or e-mail (never a list of everyone)."""
    q = (q or '').strip().lower()
    if len(q) < 3:
        return []
    rows = db.execute("""SELECT username, display_name FROM cfg_users WHERE status='ACTIVE' AND (username=%s OR lower(email)=%s) LIMIT 5""",
                      (q, q)).fetchall()
    return [dict(r) for r in rows]


# ---------- renaming a login (1.39.0, DEC-191) ----------

LOGIN_RULE = r'^[a-z0-9][a-z0-9._@-]{2,79}$'


def rename_login(actor: str, user_id, new_name: str, reason: str) -> dict:
    """The login (sign-in name) changes; the person, roles, accounts and history stay (they hang on the login's id).
    The old → new name is kept, sessions end (sign in with the new name), and a rename is refused while the old name is
    still the author of something waiting for a decision (a second person must never approve their own step under a new
    name)."""
    import re
    new_name = (new_name or '').strip().lower()
    if not re.fullmatch(LOGIN_RULE, new_name):
        raise HTTPException(422, 'A login is 3 to 80 characters: lower-case letters, digits and . _ @ - (starting with a letter or digit).')
    with store.transaction('update') as db:
        u = db.execute('SELECT * FROM cfg_users WHERE id=%s FOR UPDATE', (str(user_id),)).fetchone()
        if not u or u['status'] == 'DELETED':
            raise HTTPException(404, 'Login not found.')
        old = u['username']
        if new_name == old:
            raise HTTPException(422, 'That is already the login.')
        if db.execute('SELECT 1 FROM cfg_users WHERE username=%s', (new_name,)).fetchone():
            raise HTTPException(409, f'The login {new_name} is taken.')
        waiting = db.execute("""SELECT (SELECT count(*) FROM org_grants WHERE status='PROPOSED' AND proposed_by=%s)
                                     + (SELECT count(*) FROM cfg_change_requests WHERE status='PENDING' AND requested_by=%s) AS n""",
                             (old, old)).fetchone()['n']
        if waiting:
            raise HTTPException(409, f'{old} has {waiting} request(s) waiting for a decision: decide or withdraw them first, then rename.')
        db.execute('UPDATE cfg_users SET username=%s, version=version+1, updated_at=now() WHERE id=%s', (new_name, str(user_id)))
        db.execute('INSERT INTO cfg_user_renames(id, user_id, old_name, new_name, renamed_by, reason) VALUES (%s,%s,%s,%s,%s,%s)',
                   (uuid4(), str(user_id), old, new_name, actor, reason))
        db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (str(user_id),))
        store.audit(db, actor, 'RENAME_LOGIN', 'user', user_id, {'username': old}, {'username': new_name}, reason)
    return {'old': old, 'new': new_name, 'signed_out': True}


def rename_member(actor: str, tenant_id, membership_id, new_name: str, reason: str, platform: bool = False) -> dict:
    with store.transaction('read') as db:
        m = db.execute("""SELECT m.*, u.username, u.home_tenant_id, u.platform_roles, u.id AS uid FROM org_memberships m JOIN cfg_users u ON u.id=m.user_id
                          WHERE m.id=%s AND m.tenant_id=%s""", (str(membership_id), str(tenant_id))).fetchone()
    if not m:
        raise HTTPException(404, 'This person is not in this organisation.')
    _sign_in_owner(dict(m), tenant_id, platform)
    return rename_login(actor, m['uid'], new_name, reason)


def former_names(db, user_id) -> list[dict]:
    return [store.clean(dict(r)) for r in db.execute('SELECT old_name, new_name, renamed_by, reason, renamed_at FROM cfg_user_renames WHERE user_id=%s '
                                                     'ORDER BY renamed_at DESC', (str(user_id),)).fetchall()]
