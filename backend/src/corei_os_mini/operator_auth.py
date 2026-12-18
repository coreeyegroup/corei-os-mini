"""Operator authentication, sessions and role checks.

Owns: user sign-in, server-side sessions (revocable), password changes, account
lockout and the role dependencies used by every protected route. User management
routes for administrators live here too (/api/admin/users).

Roles (Process Flow v1.4 §7, Blueprint §15):
  ADMIN          manage users and roles; no trading configuration by itself
  TRADING_OPS    change configuration and credentials; may turn order sending OFF
  RISK_APPROVER  turn order sending ON (and OFF)
  OBSERVER       read only
Every signed-in user can read configuration and the audit log.

Bootstrap: while no user exists, the server login from COREI_OPERATOR_USER /
COREI_OPERATOR_PASSWORD_HASH may sign in once; it becomes the first ADMIN with all
roles. After that the database is the only authority.
Must never: store a password in plain text, log a session token, or grant a role without an administrator.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import hashlib
import hmac
import os
import secrets
import threading
import time
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from . import authcodes, config_store as store

router = APIRouter(prefix='/api/operator')
admin_router = APIRouter(prefix='/api/admin')
COOKIE = 'corei_os_mini_operator'
TTL = 8 * 60 * 60
ROUNDS = 600_000
MAX_FAILURES, LOCK_SECONDS = 5, 15 * 60
ROLES = ('ADMIN', 'TRADING_OPS', 'RISK_APPROVER', 'OBSERVER')
Role = Literal['ADMIN', 'TRADING_OPS', 'RISK_APPROVER', 'OBSERVER']
attempts: deque[float] = deque()
lock = threading.Lock()


@dataclass(frozen=True)
class Principal:
    username: str
    roles: frozenset[str]
    user_id: UUID | None = None
    display_name: str = ''
    must_change_password: bool = False
    account_scope: frozenset[UUID] | None = None
    mfa_enabled: bool = False
    mfa_setup_required: bool = False
    tenant_id: UUID | None = None                 # 1.33.0: the organisation this session acts for (None = home)
    platform_roles: frozenset[str] = frozenset()  # 1.33.0: developer / platform roles
    permissions: frozenset[str] = frozenset()     # 1.33.0: permissions in the current organisation
    fine_permissions: frozenset[str] = frozenset()  # 1.34.0: permissions from duty roles (checked per endpoint)
    classic_roles: frozenset[str] | None = None   # 1.34.0: the four classic roles actually granted (None: same as roles)
    via_permission: bool = False                  # 1.34.0: this request is allowed by the endpoint's fine permission

    def has(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))

    def may(self, permission: str, *roles: str) -> bool:
        """1.34.0: a duty-role permission, or one of the classic roles that could always do it."""
        classic = self.roles if self.classic_roles is None else self.classic_roles
        return permission in self.fine_permissions or bool(classic.intersection(roles))


# ---------- passwords ----------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f'pbkdf2_sha256${ROUNDS}${salt.hex()}${hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ROUNDS).hex()}'


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, rounds, salt, expected = encoded.split('$')
        if algorithm != 'pbkdf2_sha256' or rounds != str(ROUNDS):
            return False
        actual = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(rounds)).hex()
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


# Development keeps its configurable test minimum. Production applies its verifier policy when a password is set.
PASSWORD_MIN = max(1, int(os.environ.get('COREI_PASSWORD_MIN_LENGTH', '6') or 6))   # the Development minimum (owner's rule: 6)
Password = Annotated[str, StringConstraints(min_length=1, max_length=256)]


def password_min() -> int:
    from . import platform_mode
    try:
        return platform_mode.current()['password_min']
    except Exception:  # noqa: BLE001 - no database yet (first setup): the stricter Production rule applies
        return platform_mode.password_min_for('PRODUCTION')


def password_rules(password: str, username: str) -> None:  # noqa: ARG001 - username kept for the call sites
    minimum = password_min()
    if len(password) < minimum:
        raise HTTPException(422, f'Password must be at least {minimum} characters.')
    from . import mfa
    mfa.refuse_if_breached(password)


# ---------- request guards and sessions ----------

def mutation_guard(request: Request) -> None:
    if request.headers.get('x-corei-request') != 'workstation':
        raise HTTPException(403, 'Missing workstation request header')
    origin = request.headers.get('origin')
    if origin and origin != str(request.base_url).rstrip('/'):
        raise HTTPException(403, 'Cross-origin request rejected')


def _token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def _principal(row: dict, setup_required: bool = False, resolved: dict | None = None) -> Principal:
    scope = row.get('account_scope')
    roles = frozenset(resolved['legacy']) if resolved else frozenset(row['roles'])
    return Principal(row['username'], roles, row['id'], row['display_name'],
                     row['must_change_password'], None if scope is None else frozenset(scope),
                     bool(row.get('mfa_enabled_at')), setup_required and not row.get('mfa_enabled_at'),
                     row.get('tenant_id'), frozenset(row.get('platform_roles') or ()),
                     frozenset(resolved['permissions']) if resolved else frozenset(),
                     frozenset(resolved.get('fine', ())) if resolved else frozenset(),
                     frozenset(resolved['classic_roles']) if resolved and 'classic_roles' in resolved else None)


def _resolve(db, row: dict) -> dict:
    from .access import service as access
    return access.resolve(db, row, row.get('tenant_id'))


# Paths a user may still use before a password change or two-factor set-up.
_SETUP_PATHS = ('/api/operator/password', '/api/operator/logout', '/api/operator/session', '/api/operator/mfa/start', '/api/operator/mfa/confirm',
                '/api/operator/mfa/status')


LAST_SEEN_EVERY = 60   # seconds: how often a session's last_seen_at is refreshed (1.43.3)


def session_user(request: Request) -> Principal:
    """Any signed-in user. Users who must change their password can only do that."""
    token = request.cookies.get(COOKIE, '')
    if not token or len(token) > 128:
        raise HTTPException(401, 'Sign in to access operational records')
    with store.transaction('read') as db:
        # 1.43.3: read the session without locking it. Updating last_seen_at on every request made all of one person's
        # parallel requests queue on the same row (17 waiting on the live server, 18 Dec 2026); it is now refreshed at most
        # once a minute, as the last step below, and never waited for (SKIP LOCKED).
        row = db.execute(
            "SELECT u.id, u.username, u.display_name, u.roles, u.must_change_password, u.account_scope, u.mfa_enabled_at, "
            "u.platform_roles, u.created_at, COALESCE(s.tenant_id, u.home_tenant_id) AS tenant_id, s.last_seen_at AS prev "
            "FROM cfg_sessions s JOIN cfg_users u ON u.id=s.user_id "
            "WHERE s.token_hash=%s AND s.expires_at > now() AND u.status='ACTIVE'",
            (_token_hash(token),)).fetchone()
        from . import mfa
        from .access import security
        resolved = _resolve(db, dict(row)) if row else None
        idle = int(security.policy(resolved['tenant'])['idle_minutes'] or 0) if row else 0
        if row and idle and row['prev'] and row['prev'].timestamp() < time.time() - idle * 60 and not row['platform_roles']:
            db.execute('DELETE FROM cfg_sessions WHERE token_hash=%s', (_token_hash(token),))   # 1.38.0: idle time-out (S7)
            row = None
        from . import authcodes   # 1.43.0: the platform floor and "developer logins always" (DEC-204)
        setup = bool(row) and authcodes.must_set_up(db, dict(row), bool(
            mfa.required(db, sorted(resolved['legacy'])) or security.mfa_needed(resolved['tenant'], resolved['permissions'], resolved['legacy'],
                                                                                (resolved.get('membership') or {}).get('restrictions'))))
        if row and (row['prev'] is None or row['prev'].timestamp() < time.time() - LAST_SEEN_EVERY):
            db.execute('UPDATE cfg_sessions SET last_seen_at=now() WHERE token_hash IN (SELECT token_hash FROM cfg_sessions '
                       "WHERE token_hash=%s AND (last_seen_at IS NULL OR last_seen_at < now() - make_interval(secs => %s)) "
                       'FOR UPDATE SKIP LOCKED)', (_token_hash(token), LAST_SEEN_EVERY))
    if not row:
        raise HTTPException(401, 'Sign in to access operational records')
    if request.method not in ('GET', 'HEAD'):
        mutation_guard(request)
    principal = _principal(dict(row), setup, resolved)
    if resolved['tenant'] and resolved['tenant']['status'] == 'SUSPENDED' and not principal.platform_roles and request.method not in ('GET', 'HEAD') \
            and not request.url.path.startswith(('/api/operator/', '/api/access/')):
        raise HTTPException(423, 'This organisation is suspended: it is read-only until the platform reactivates it.')
    t = resolved['tenant'] or {}
    if t.get('isolation') == 'DATABASE' and not request.url.path.startswith(('/api/operator/', '/api/access/')):
        raise HTTPException(409, f"This organisation runs on its dedicated instance{': ' + t['isolation_url'] if t.get('isolation_url') else ''}. "
                                 'Sign in there, or switch organisation (account menu).')
    if not resolved['member'] and not resolved['via_platform'] and not request.url.path.startswith(('/api/operator/', '/api/access/')):
        raise HTTPException(403, 'You are no longer a member of this organisation: switch organisation (account menu).')
    if principal.must_change_password and request.url.path not in _SETUP_PATHS[:3]:
        raise HTTPException(403, 'Change your password before continuing.')
    if principal.mfa_setup_required and request.url.path not in _SETUP_PATHS:
        raise HTTPException(403, 'Set up two-factor sign-in (an authenticator app) before continuing: your account menu › Two-factor sign-in.')
    request.state.corei_platform = None   # set below; read by error handlers that word their message for the audience
    route = request.scope.get('route')
    from .access import gate   # 1.40.0 (DEC-192): installation-wide actions are the platform's, whatever the organisation role
    request.state.corei_platform = gate.is_platform(principal)
    if route is not None and gate.platform_only(request.method, getattr(route, 'path', '')) and not request.state.corei_platform:
        raise HTTPException(403, 'This is an installation-wide setting: it belongs to the platform team. Your organisation\'s own '
                                 'settings are under Access › Settings.')
    return _endpoint_permission(request, principal)


def _endpoint_permission(request: Request, principal: Principal) -> Principal:
    """1.34.0 (DEC-183): every endpoint answers to one fine permission. Duty roles are checked against it; the four
    classic roles keep exactly the endpoints their route guards allowed before."""
    route = request.scope.get('route')
    if route is None or not hasattr(route, 'dependant'):
        return principal
    from dataclasses import replace

    from .access import routes as access_routes
    verdict, permission = access_routes.check(route, request.method, principal.fine_permissions,
                                              principal.roles if principal.classic_roles is None else principal.classic_roles)
    if verdict == 'DENY':
        from .access import catalogue
        raise HTTPException(403, f'This action needs the permission "{catalogue.PERMISSIONS.get(permission, permission)}" ({permission}) '
                                 'in this organisation. An administrator can grant it (Access › Members).')
    return replace(principal, via_permission=verdict == 'PERMISSION')


def current_user(user: Principal = Depends(session_user)) -> Principal:
    """Default gate for the platform workbench.

    Account-scoped users use only handlers that explicitly enforce their account grants.
    """
    if user.account_scope is not None:
        raise HTTPException(403, 'Open Assigned accounts to view the accounts an administrator assigned to you.')
    return user


def scoped_accounts(user: Principal, account_id: UUID | None = None) -> list[UUID] | None:
    """None denotes platform-wide permission. An empty list denotes no permitted accounts."""
    if user.account_scope is None:
        return None if account_id is None else [account_id]
    if account_id is not None:
        if account_id not in user.account_scope:
            raise HTTPException(404, 'Account not found.')
        return [account_id]
    return sorted(user.account_scope)


def require_role(*roles: str):
    def dependency(user: Principal = Depends(current_user)) -> Principal:
        if not (user.via_permission or user.has(*roles)):
            names = ' or '.join(r.replace('_', ' ').title() for r in roles)
            raise HTTPException(403, f'This action needs the {names} role.')
        return user
    dependency.classic_roles = frozenset(roles)   # 1.34.0: read by access.routes to keep classic roles' reach exact
    return dependency


def require_reauth(request: Request, user: Principal = Depends(current_user)) -> Principal:
    """Sensitive actions need the password re-entered within the last few minutes
    (policy reauth_minutes). Answers 428 so the screen can ask and retry."""
    token = request.cookies.get(COOKIE, '')
    from . import platform_mode
    with store.transaction('read') as db:
        if platform_mode.reauth_minutes(db) == 0:   # UX-05: Development with confirmations switched off
            return user
        row = db.execute('SELECT 1 FROM cfg_sessions WHERE token_hash=%s AND reauth_until > now()', (_token_hash(token),)).fetchone()
    if not row:
        raise HTTPException(428, 'Re-enter your password to confirm this action.')
    return user


def optional_reauth(request: Request, user: Principal = Depends(current_user)) -> bool:
    """True when the password was re-entered recently; for actions that need it only sometimes."""
    try:
        require_reauth(request, user)
        return True
    except HTTPException:
        return False


def require_operator(user: Principal = Depends(current_user)) -> str:
    """Compatibility dependency: any signed-in user, returning the username."""
    return user.username


# ---------- sign-in ----------

class Login(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    code: str | None = Field(default=None, max_length=32, description='Authenticator or recovery code, when two-factor sign-in is on')


def _rate_limit() -> None:
    now = time.monotonic()
    with lock:
        while attempts and attempts[0] < now - 60:
            attempts.popleft()
        if len(attempts) >= 10:
            raise HTTPException(429, 'Too many sign-in attempts. Wait one minute.', headers={'Retry-After': '60'})
        attempts.append(now)


def _bootstrap(db, username: str, password: str) -> dict | None:
    """First sign-in on a fresh install: the server login becomes the first ADMIN."""
    if db.execute('SELECT 1 FROM cfg_users LIMIT 1').fetchone():
        return None
    env_user, env_hash = os.getenv('COREI_OPERATOR_USER', ''), os.getenv('COREI_OPERATOR_PASSWORD_HASH', '')
    if not env_user or not env_hash:
        raise HTTPException(503, 'No users exist and the server login is not configured. Run the server setup command.')
    if not (hmac.compare_digest(username.encode(), env_user.encode()) and verify_password(password, env_hash)):
        return None
    from . import platform_mode
    if len(password) < platform_mode.password_min_for('PRODUCTION'):
        raise HTTPException(503, 'The bootstrap password needs the Production minimum. Update it using the server setup command.')
    name = env_user.lower()
    row = db.execute("INSERT INTO cfg_users(id, username, display_name, password_hash, roles, must_change_password) "
                     "VALUES (%s,%s,%s,%s,%s,false) RETURNING *",
                     (uuid4(), name, env_user, env_hash, list(ROLES))).fetchone()
    store.audit(db, name, 'BOOTSTRAP_ADMIN', 'user', row['id'], None, _public(row),
                'First sign-in: server login became the first administrator')
    return row


@router.post('/login')
def login(payload: Login, request: Request, response: Response):
    """1.38.0 (DEC-190): the home organisation's sign-in policy decides lock-out, allowed addresses, password expiry, the
    session cap and the new-sign-in alert; each session records the address and browser (My account › Devices)."""
    mutation_guard(request)
    _rate_limit()
    username = payload.username.strip().lower()
    failure = None
    from .access import security
    from .access.context import HOME
    ip, agent = security.client(request)
    with store.transaction('update') as db:
        row = _bootstrap(db, payload.username.strip(), payload.password)
        home = None
        if row is None:
            row = db.execute('SELECT * FROM cfg_users WHERE username=%s FOR UPDATE', (username,)).fetchone()
            home = db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(row['home_tenant_id'] or HOME),)).fetchone() if row else None
            pol = security.policy(dict(home) if home else None)
            max_failures, lock_seconds = int(pol['lockout_attempts']), int(pol['lockout_minutes']) * 60
            locked = bool(row and row['locked_until'] and row['locked_until'].timestamp() > time.time())
            password_ok = bool(row) and row['status'] == 'ACTIVE' and not locked and verify_password(payload.password, row['password_hash'])
            code_ok = True
            if password_ok and row['mfa_enabled_at']:
                from . import mfa
                code_ok = bool(payload.code) and mfa.verify(db, row, payload.code, username) is not None
            if password_ok and code_ok and not row['platform_roles'] and not security.ip_allowed(ip, pol['ip_allow']):
                store.audit(db, username, 'SIGN_IN_BLOCKED', 'user', row['id'], None, {'ip': ip}, 'address not in the allowed list')
                failure = f"Sign-in from this address ({ip or 'unknown'}) is not allowed by your organisation. Ask an administrator."
            elif not password_ok or not code_ok:
                failure = ('Account is locked after repeated failures. Try again later or ask an administrator.'
                           if locked else {'code': 'MFA_REQUIRED', 'message': 'Enter the 6-digit code from your authenticator app (or a recovery code).'}
                           if password_ok and not payload.code else
                           'The authenticator code is not correct or was already used.' if password_ok else 'Invalid username or password')
                if row and not locked and not (password_ok and not payload.code):   # asking for the code is not a failure
                    failures = row['failed_attempts'] + 1
                    db.execute("UPDATE cfg_users SET failed_attempts=%s, locked_until=CASE WHEN %s >= %s "
                               "THEN now() + %s * interval '1 second' END WHERE id=%s",
                               (0 if failures >= max_failures else failures, failures, max_failures, lock_seconds, row['id']))
                    store.audit(db, username, 'SIGN_IN_FAILED', 'user', row['id'], None, {'ip': ip, 'device': security.device_name(agent)},
                                f'Account locked for {lock_seconds // 60} minutes' if failures >= max_failures else '')
        if failure is None:
            must_change = bool(row['must_change_password']) or security.expired(dict(row), dict(home) if home else None)
            db.execute('UPDATE cfg_users SET failed_attempts=0, locked_until=NULL, last_login_at=now(), must_change_password=%s WHERE id=%s',
                       (must_change, row['id']))
            db.execute('DELETE FROM cfg_sessions WHERE expires_at <= now()')
            security.alert_new_sign_in(db, dict(row), ip, agent, dict(home) if home else None)
            cap = int(security.policy(dict(home) if home else None)['max_sessions'] or 0)
            if cap:   # the oldest sessions end so this one is within the cap
                db.execute('DELETE FROM cfg_sessions WHERE token_hash IN (SELECT token_hash FROM cfg_sessions WHERE user_id=%s '
                           'ORDER BY last_seen_at DESC NULLS LAST, created_at DESC OFFSET %s)', (row['id'], cap - 1))
            token = secrets.token_urlsafe(32)
            ttl = int(((home or {}).get('settings') or {}).get('session_minutes') or TTL // 60) * 60   # 1.38.0: the organisation's session length
            db.execute("INSERT INTO cfg_sessions(token_hash, user_id, expires_at, tenant_id, ip, user_agent) "
                       "VALUES (%s,%s, now() + %s * interval '1 second', %s, %s, %s)",
                       (_token_hash(token), row['id'], ttl, row.get('home_tenant_id'), ip, agent))
            store.audit(db, row['username'], 'SIGN_IN', 'user', row['id'], None, {'ip': ip, 'device': security.device_name(agent)})
            from . import mfa
            row = dict(row) | {'tenant_id': row.get('home_tenant_id'), 'must_change_password': must_change}
            resolved = _resolve(db, row)
            from . import authcodes
            setup = authcodes.must_set_up(db, row, bool(mfa.required(db, sorted(resolved['legacy'])) or security.mfa_needed(
                resolved['tenant'], resolved['permissions'], resolved['legacy'], (resolved.get('membership') or {}).get('restrictions'))))
    # Raised after commit so the failure count and its audit record are kept.
    if failure:
        raise HTTPException(401, failure)
    response.set_cookie(COOKIE, token, max_age=ttl, httponly=True, secure=True, samesite='strict', path='/api')
    response.headers['Cache-Control'] = 'no-store'
    return _session_body(_principal(row, setup, resolved))


def _session_body(user: Principal) -> dict:
    from . import platform_mode
    try:
        mode = platform_mode.current()
    except Exception:  # noqa: BLE001 - mode unreadable: report the stricter defaults
        mode = {'mode': 'PRODUCTION', 'password_min': platform_mode.password_min_for('PRODUCTION')}
    return {'username': user.username, 'display_name': user.display_name, 'roles': sorted(user.roles),
            'must_change_password': user.must_change_password, 'platform_mode': mode['mode'], 'password_min': mode['password_min'],
            'account_scoped': user.account_scope is not None, 'mfa_enabled': user.mfa_enabled, 'mfa_setup_required': user.mfa_setup_required,
            'tenant_id': str(user.tenant_id) if user.tenant_id else None, 'platform_roles': sorted(user.platform_roles)}


@router.get('/session')
def session(response: Response, user: Principal = Depends(session_user)):
    response.headers['Cache-Control'] = 'no-store'
    return _session_body(user) | _welcome(user)


def _welcome(user: Principal) -> dict:
    """1.38.0 (L4, L7): for the first-sign-in flow — which organisation, who set the temporary password and why, and the
    roles given — so the welcome screen can say so. Nothing secret."""
    if not (user.must_change_password or user.mfa_setup_required):
        return {}
    with store.transaction('read') as db:
        t = db.execute('SELECT name, kind FROM org_tenants WHERE id=%s', (str(user.tenant_id),)).fetchone() if user.tenant_id else None
        a = db.execute("""SELECT actor, reason, action FROM cfg_audit_log WHERE entity='user' AND entity_id=%s AND action IN ('CREATE','RESET_PASSWORD')
                         ORDER BY id DESC LIMIT 1""", (str(user.user_id),)).fetchone()
        roles = [r['role_code'] for r in db.execute("""SELECT DISTINCT g.role_code FROM org_grants g JOIN org_memberships m ON m.id=g.membership_id
                                                       WHERE m.user_id=%s AND m.tenant_id=%s AND g.status='ACTIVE'""",
                                                    (str(user.user_id), str(user.tenant_id))).fetchall()] if user.tenant_id else []
    from .access import catalogue as cat
    return {'welcome': {'organisation': t['name'] if t else None, 'kind': t['kind'] if t else None,
                        'password_set_by': a['actor'] if a and a['actor'] != user.username else None,
                        'password_reason': (a['reason'] if a else '') or '', 'reset': bool(a and a['action'] == 'RESET_PASSWORD'),
                        'roles': [(cat.TEMPLATES.get(r) or {}).get('name') or r for r in roles]}}


@router.post('/logout')
def logout(request: Request, response: Response):
    mutation_guard(request)
    token = request.cookies.get(COOKIE, '')
    if token and len(token) <= 128:
        with store.transaction('delete') as db:
            db.execute('DELETE FROM cfg_sessions WHERE token_hash=%s', (_token_hash(token),))
    response.delete_cookie(COOKIE, path='/api', secure=True, httponly=True, samesite='strict')
    return {'signed_out': True}


class Reauth(BaseModel):
    model_config = ConfigDict(extra='forbid')
    password: str = Field(min_length=1, max_length=256)
    code: str | None = Field(default=None, max_length=32)


def _session_ref(token: str) -> str:
    """A step-up code is tied to the session that asked for it (hex of the session token's hash)."""
    h = _token_hash(token)
    return h.hex() if isinstance(h, (bytes, bytearray, memoryview)) else str(h)


def _stepup_by_channel(db, row) -> bool:
    """1.43.0: a step-up code by Telegram or e-mail is asked when the person has no authenticator, the platform allows these
    codes, and the person has a contact to send it to."""
    from . import notify
    return bool(authcodes.policy(db)['stepup_channel_codes']) and any(c['status'] == 'ACTIVE' for c in notify.contacts(db, row['id']))


@router.post('/reauth/code')
def reauth_send_code(request: Request, response: Response, user: Principal = Depends(current_user)):
    """1.43.0: send a step-up code (single use, tied to this session) to the person's Telegram, else e-mail."""
    response.headers['Cache-Control'] = 'no-store'
    _rate_limit()
    token = request.cookies.get(COOKIE, '')
    with store.transaction('update') as db:
        row = db.execute('SELECT * FROM cfg_users WHERE id=%s', (user.user_id,)).fetchone()
        if row['mfa_enabled_at']:
            raise HTTPException(409, 'Use the code from your authenticator app.')
        if not authcodes.policy(db)['stepup_channel_codes']:
            raise HTTPException(409, 'The platform does not allow step-up codes by Telegram or e-mail; set up the authenticator (My account › Security).')
        sent = authcodes.send_codes(db, row['id'], 'STEP_UP', session_hash=_session_ref(token))
        store.audit(db, user.username, 'STEP_UP_CODE_SENT', 'user', user.user_id, None, {'to': sent})
    if not sent:
        raise HTTPException(409, 'No Telegram or e-mail could receive a code. Connect one in My account › Notifications.')
    return {'sent': sent}


class RecoveryStart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class RecoverySubmit(RecoveryStart):
    codes: dict[Literal['TELEGRAM', 'EMAIL'], str] = Field(default_factory=dict)


@router.post('/recovery/start')
def recovery_start(payload: RecoveryStart, request: Request, response: Response):
    """1.43.0: lost authenticator — password first, then a separate code to each connected Telegram and e-mail."""
    mutation_guard(request)
    _rate_limit()
    response.headers['Cache-Control'] = 'no-store'
    from .access import security
    return authcodes.recovery_start(payload.username, payload.password, security.client(request)[0])


@router.post('/recovery/submit')
def recovery_submit(payload: RecoverySubmit, request: Request, response: Response):
    """1.43.0: the codes are right → a request that the organisation's owner or the developer approves (then two-factor is reset)."""
    mutation_guard(request)
    _rate_limit()
    response.headers['Cache-Control'] = 'no-store'
    from .access import security
    return authcodes.recovery_submit(payload.username, payload.password, dict(payload.codes), security.client(request)[0])


@router.post('/reauth')
def reauthenticate(payload: Reauth, request: Request, response: Response, user: Principal = Depends(current_user)):
    response.headers['Cache-Control'] = 'no-store'
    _rate_limit()
    token = request.cookies.get(COOKIE, '')
    from . import platform_mode
    with store.transaction('update') as db:
        row = db.execute('SELECT * FROM cfg_users WHERE id=%s FOR UPDATE', (user.user_id,)).fetchone()
        from . import mfa
        if not row or not verify_password(payload.password, row['password_hash']):
            store.audit(db, user.username, 'REAUTH_FAILED', 'user', user.user_id, None, None)
            failure = (401, 'Password is not correct.')
        elif row['mfa_enabled_at'] and mfa.verify(db, row, payload.code, user.username) is None:
            store.audit(db, user.username, 'REAUTH_FAILED', 'user', user.user_id, None, None, 'two-factor code missing or not correct')
            failure = (401, {'code': 'MFA_REQUIRED', 'message': 'Enter your password and the 6-digit code from your authenticator app.'})
        elif not row['mfa_enabled_at'] and _stepup_by_channel(db, row) and not authcodes.check_code(db, row['id'], 'STEP_UP', payload.code,
                                                                                                    session_hash=_session_ref(token)):
            # 1.43.0 (DEC-204): no authenticator yet — a code sent to the person's Telegram or e-mail confirms the action
            store.audit(db, user.username, 'REAUTH_FAILED', 'user', user.user_id, None, None, 'step-up code missing or not correct')
            failure = (401, {'code': 'STEP_UP_CODE_REQUIRED', 'message': 'Enter your password and the code sent to your Telegram or e-mail '
                                                                         '(press "Send code").'})
        elif len(payload.password) < platform_mode.get(db)['password_min']:
            store.audit(db, user.username, 'REAUTH_POLICY_BLOCKED', 'user', user.user_id, None, None,
                        'The existing password is shorter than the current environment minimum.')
            mode = platform_mode.get(db)
            failure = (409, {'code': 'PASSWORD_BELOW_MINIMUM', 'mode': mode['mode'], 'password_min': mode['password_min'], 'message': (
                f"This installation runs in {mode['mode'].title()} mode, where passwords need at least {mode['password_min']} characters, "
                'and yours is shorter. Change password (top right, your name › Change password), or — while building and testing — '
                'an administrator can switch Settings › Platform mode to Development.')})
        else:
            minutes = max(1, platform_mode.reauth_minutes(db))
            db.execute("UPDATE cfg_sessions SET reauth_until = now() + make_interval(mins => %s) WHERE token_hash=%s",
                       (minutes, _token_hash(token)))
            failure = None
    if failure:
        raise HTTPException(*failure)
    return {'reauthenticated': True, 'minutes': minutes}


class Pref(BaseModel):
    model_config = ConfigDict(extra='forbid')
    value: dict | list | str | int | float | bool | None


@router.get('/prefs')
def get_prefs(response: Response, user: Principal = Depends(current_user)):
    from .controls import get_prefs as load
    response.headers['Cache-Control'] = 'no-store'
    return load(user.username)


@router.put('/prefs/{key}')
def put_pref(key: Annotated[str, StringConstraints(pattern=r'^[A-Za-z0-9._-]{1,120}$')], payload: Pref,
             user: Principal = Depends(current_user)):
    from .controls import set_pref
    chart = key.startswith('corei-os-mini.desk-chart.')
    if len(str(payload.value)) > (200_000 if chart else 20_000):
        raise HTTPException(422, 'Preference is too large.')
    if chart:   # a desk chart (0.70.0) has the same strict schema as a saved workspace's chart
        from pydantic import ValidationError
        from .trading.workspaces import ChartSettings
        try:
            payload.value = ChartSettings.model_validate(payload.value).model_dump(mode='json')
        except ValidationError as e:
            raise HTTPException(422, f'Invalid chart settings: {e.errors()[0]["msg"]}') from None
    set_pref(user.username, key, payload.value)
    return {'saved': key}


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    current_password: str = Field(min_length=1, max_length=256)
    new_password: Password


@router.post('/password')
def change_password(payload: PasswordChange, request: Request, response: Response, user: Principal = Depends(session_user)):
    response.headers['Cache-Control'] = 'no-store'
    password_rules(payload.new_password, user.username)
    if payload.new_password == payload.current_password:
        raise HTTPException(422, 'Choose a password different from the current one.')
    token = request.cookies.get(COOKIE, '')
    with store.transaction('update') as db:
        row = db.execute('SELECT * FROM cfg_users WHERE id=%s FOR UPDATE', (user.user_id,)).fetchone()
        if not row or not verify_password(payload.current_password, row['password_hash']):
            raise HTTPException(422, 'Current password is not correct.')
        from .access import security   # 1.38.0: the organisation's reuse rule
        from .access.context import HOME
        home = db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(row['home_tenant_id'] or HOME),)).fetchone()
        security.check_reuse(dict(row), payload.new_password, int(security.policy(dict(home) if home else None)['password_reuse']))
        security.remember(db, user.user_id, row['password_hash'])
        db.execute('UPDATE cfg_users SET password_hash=%s, must_change_password=false, updated_at=now(), version=version+1 WHERE id=%s',
                   (hash_password(payload.new_password), user.user_id))
        # Other sessions of this user end; this one continues.
        db.execute('DELETE FROM cfg_sessions WHERE user_id=%s AND token_hash<>%s', (user.user_id, _token_hash(token)))
        store.audit(db, user.username, 'CHANGE_PASSWORD', 'user', user.user_id, None, None)
    return {'changed': True}


# ---------- two-factor sign-in (S-8.3, 1.13.0) ----------

class MfaCode(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(min_length=6, max_length=32)


class MfaDisable(BaseModel):
    model_config = ConfigDict(extra='forbid')
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=32)


class MfaReset(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


@router.post('/mfa/start')
def mfa_start(response: Response, user: Principal = Depends(session_user)):
    """A new secret to add to an authenticator app (shown once, as text and as an otpauth:// link for a QR code)."""
    from . import credentials, mfa
    response.headers['Cache-Control'] = 'no-store'
    if user.mfa_enabled:
        raise HTTPException(409, 'Two-factor sign-in is already on. Turn it off first to move it to another phone.')
    secret = mfa.new_secret()
    try:
        sealed = mfa.seal(user.user_id, secret)
    except credentials.CredentialStorageUnavailable as exc:
        raise HTTPException(503, f'Two-factor secrets are stored with the credential key, which is not available: {exc}') from None
    with store.transaction('update') as db:
        db.execute('UPDATE cfg_users SET mfa_pending=%s WHERE id=%s', (sealed, user.user_id))
    return {'secret': secret, 'uri': mfa.uri(user.username, secret)}


@router.post('/mfa/confirm')
def mfa_confirm(payload: MfaCode, response: Response, user: Principal = Depends(session_user)):
    """Turns two-factor sign-in on once a code from the app matches; returns 10 recovery codes, shown only now."""
    from . import mfa
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('update') as db:
        row = db.execute('SELECT * FROM cfg_users WHERE id=%s FOR UPDATE', (user.user_id,)).fetchone()
        if not row['mfa_pending']:
            raise HTTPException(409, 'Start the set-up first.')
        secret = mfa._open(user.user_id, row['mfa_pending'])
        step = mfa.matching_step(secret, payload.code, None)
        if step is None:
            raise HTTPException(422, 'The code does not match. Check the phone\'s time is automatic, then enter the current code.')
        codes, hashes = mfa.recovery_codes()
        db.execute('UPDATE cfg_users SET mfa_secret=mfa_pending, mfa_pending=NULL, mfa_enabled_at=now(), mfa_last_step=%s, mfa_recovery=%s, '
                   'version=version+1, updated_at=now() WHERE id=%s', (step, hashes, user.user_id))
        store.audit(db, user.username, 'MFA_ENABLED', 'user', user.user_id, None, None, '10 recovery codes issued')
    return {'enabled': True, 'recovery_codes': codes}


@router.post('/mfa/disable')
def mfa_disable(payload: MfaDisable, response: Response, user: Principal = Depends(current_user)):
    from . import mfa
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('update') as db:
        row = db.execute('SELECT * FROM cfg_users WHERE id=%s FOR UPDATE', (user.user_id,)).fetchone()
        if not verify_password(payload.password, row['password_hash']) or mfa.verify(db, row, payload.code, user.username) is None:
            failure = 'Password or code is not correct.'
        else:
            failure = None
            db.execute("UPDATE cfg_users SET mfa_secret=NULL, mfa_pending=NULL, mfa_enabled_at=NULL, mfa_last_step=NULL, mfa_recovery='{}', "
                       'version=version+1, updated_at=now() WHERE id=%s', (user.user_id,))
            store.audit(db, user.username, 'MFA_DISABLED', 'user', user.user_id, None, None)
    if failure:
        raise HTTPException(401, failure)
    return {'enabled': False}


class MfaProof(BaseModel):
    model_config = ConfigDict(extra='forbid')
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=32)


@router.post('/mfa/recovery-codes')
def mfa_new_recovery_codes(payload: MfaProof, response: Response, user: Principal = Depends(current_user)):
    """1.38.0 (M3): 10 new recovery codes; the old ones stop working. Needs the password and a current code."""
    from . import mfa
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('update') as db:
        row = db.execute('SELECT * FROM cfg_users WHERE id=%s FOR UPDATE', (user.user_id,)).fetchone()
        if not row['mfa_enabled_at']:
            raise HTTPException(409, 'Two-factor sign-in is off: turn it on first.')
        if not verify_password(payload.password, row['password_hash']) or mfa.verify(db, row, payload.code, user.username) is None:
            failure = 'Password or code is not correct.'
        else:
            failure = None
            codes, hashes = mfa.recovery_codes()
            db.execute('UPDATE cfg_users SET mfa_recovery=%s, version=version+1, updated_at=now() WHERE id=%s', (hashes, user.user_id))
            store.audit(db, user.username, 'MFA_RECOVERY_CODES', 'user', user.user_id, None, None, '10 new recovery codes; the old ones no longer work')
    if failure:
        raise HTTPException(401, failure)
    return {'recovery_codes': codes}


@router.get('/mfa/status')
def mfa_status(response: Response, user: Principal = Depends(session_user)):
    with store.transaction('read') as db:
        row = db.execute('SELECT mfa_enabled_at, cardinality(mfa_recovery) AS left FROM cfg_users WHERE id=%s', (user.user_id,)).fetchone()
    response.headers['Cache-Control'] = 'no-store'
    return {'enabled': bool(row['mfa_enabled_at']), 'since': row['mfa_enabled_at'], 'recovery_codes_left': row['left'] or 0}


# ---------- forgotten password (1.38.0, L3) ----------

class Forgot(BaseModel):
    model_config = ConfigDict(extra='forbid')
    login: str = Field(min_length=2, max_length=200, description='Login name or e-mail address')


@router.post('/password/forgot')
def password_forgot(payload: Forgot, request: Request):
    """Always the same answer (it never says whether the login exists). With an e-mail address on file and e-mail
    configured, a one-hour link is sent; otherwise the request waits in the organisation's Approvals for an administrator."""
    mutation_guard(request)
    _rate_limit()
    from .access import security
    ip, _ = security.client(request)
    key = payload.login.strip().lower()
    token = None
    with store.transaction('write') as db:
        row = db.execute("SELECT * FROM cfg_users WHERE (username=%s OR lower(email)=%s) AND status='ACTIVE' ORDER BY username=%s DESC LIMIT 1",
                         (key, key, key)).fetchone()
        if row and not db.execute("SELECT 1 FROM org_password_resets WHERE user_id=%s AND used_at IS NULL AND created_at > now() - interval '2 minutes'",
                                  (row['id'],)).fetchone():
            if row['email'] and security.email_configured():
                token = secrets.token_urlsafe(32)
            db.execute("INSERT INTO org_password_resets(id, user_id, token_hash, requested_ip, expires_at) VALUES (%s,%s,%s,%s, now() + interval '1 hour')",
                       (uuid4(), row['id'], _token_hash(token) if token else None, ip))
            store.audit(db, row['username'], 'PASSWORD_FORGOTTEN', 'user', row['id'], None, {'ip': ip, 'by': 'e-mail link' if token else 'administrator'})
    if token:
        base = os.getenv('COREI_PUBLIC_URL', '').rstrip('/') or str(request.base_url).rstrip('/')
        security.send_email(row['email'], 'Reset your COREI password',
                            f"A password reset was asked for the login {row['username']}.\nOpen this link within one hour to choose a new password:\n"
                            f"{base}/?reset={token}\nIf you did not ask for it, ignore this e-mail; your password stays the same.")
    return {'message': 'If the login exists, a reset link was sent to its e-mail address; '
                       'otherwise your administrator was asked to reset it (Access › Approvals).'}


class ResetWithToken(BaseModel):
    model_config = ConfigDict(extra='forbid')
    token: str = Field(min_length=20, max_length=128)
    new_password: Password


@router.post('/password/reset')
def password_reset_with_token(payload: ResetWithToken, request: Request):
    mutation_guard(request)
    _rate_limit()
    from .access import security
    from .access.context import HOME
    with store.transaction('update') as db:
        r = db.execute('SELECT * FROM org_password_resets WHERE token_hash=%s AND used_at IS NULL AND expires_at > now() FOR UPDATE',
                       (_token_hash(payload.token),)).fetchone()
        if not r:
            raise HTTPException(403, 'This reset link is not valid (used or expired). Ask for a new one.')
        row = db.execute('SELECT * FROM cfg_users WHERE id=%s FOR UPDATE', (r['user_id'],)).fetchone()
        password_rules(payload.new_password, row['username'])
        home = db.execute('SELECT * FROM org_tenants WHERE id=%s', (str(row['home_tenant_id'] or HOME),)).fetchone()
        security.check_reuse(dict(row), payload.new_password, int(security.policy(dict(home) if home else None)['password_reuse']))
        security.remember(db, row['id'], row['password_hash'])
        db.execute('UPDATE cfg_users SET password_hash=%s, must_change_password=false, failed_attempts=0, locked_until=NULL, '
                   'version=version+1, updated_at=now() WHERE id=%s', (hash_password(payload.new_password), row['id']))
        db.execute('UPDATE org_password_resets SET used_at=now(), handled_by=%s WHERE id=%s', ('e-mail link', r['id']))
        db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (row['id'],))
        store.audit(db, row['username'], 'RESET_PASSWORD', 'user', row['id'], None, None, 'reset with the e-mailed link')
    return {'reset': True, 'username': row['username']}


# ---------- user administration (ADMIN) ----------

UserName = Annotated[str, BeforeValidator(lambda v: v.strip().lower() if isinstance(v, str) else v),
                     StringConstraints(pattern=r'^[a-z][a-z0-9._-]{2,63}$')]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class UserCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: UserName
    display_name: DisplayName
    roles: Annotated[list[Role], Field(min_length=1, max_length=4)]
    temporary_password: Password
    account_scope: list[UUID] | None = Field(default=None, max_length=200)
    trade_account_scope: list[UUID] | None = Field(default=None, max_length=200)   # None: every account (C-24)


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    display_name: DisplayName
    roles: Annotated[list[Role], Field(min_length=1, max_length=4)]
    status: Literal['ACTIVE', 'DISABLED']
    version: int = Field(ge=1)
    account_scope: list[UUID] | None = Field(default=None, max_length=200)
    trade_account_scope: list[UUID] | None = Field(default=None, max_length=200)


class PasswordReset(BaseModel):
    model_config = ConfigDict(extra='forbid')
    temporary_password: Password


def _public(row: dict) -> dict:
    hidden = ('password_hash', 'mfa_secret', 'mfa_pending', 'mfa_recovery', 'mfa_last_step', 'password_history')   # never leave the server
    public = {k: (str(v) if isinstance(v, UUID) else v) for k, v in row.items() if k not in hidden}
    for key in ('account_scope', 'trade_account_scope'):
        if public.get(key) is not None:
            public[key] = [str(account) for account in public[key]]
    return public


def _validated_scope(db, roles: list[str], accounts: list[UUID] | None) -> list[UUID] | None:
    if accounts is None:
        return None
    if roles != ['OBSERVER']:
        raise HTTPException(422, 'Assigned accounts require the Observer role only.')
    accounts = sorted(set(accounts))
    found = db.execute('SELECT count(*) AS n FROM cfg_accounts WHERE id = ANY(%s)', (accounts,)).fetchone()['n']
    if found != len(accounts):
        raise HTTPException(422, 'One or more selected accounts no longer exist.')
    return accounts


def _validated_trade_scope(db, roles: list[str], accounts: list[UUID] | None) -> list[UUID] | None:
    """C-24: which accounts a trading user may place, amend and cancel orders on (None: every account)."""
    if accounts is None:
        return None
    if not {'TRADING_OPS', 'RISK_APPROVER', 'ADMIN'} & set(roles):
        raise HTTPException(422, 'Trading accounts apply to users with a trading role (Trading operations, Risk approver or Administrator).')
    accounts = sorted(set(accounts))
    found = db.execute('SELECT count(*) AS n FROM cfg_accounts WHERE id = ANY(%s)', (accounts,)).fetchone()['n']
    if found != len(accounts):
        raise HTTPException(422, 'One or more selected trading accounts no longer exist.')
    return accounts


def _admins_remaining(db, excluding: UUID) -> int:
    return db.execute("SELECT count(*) AS n FROM cfg_users WHERE id<>%s AND status='ACTIVE' AND 'ADMIN' = ANY(roles)",
                      (excluding,)).fetchone()['n']


def home_or_platform(user: Principal = Depends(current_user)) -> Principal:
    """1.33.0: platform-wide screens (classic user admin, infrastructure, database, feeds, catalogue, firm policies) belong
    to the home organisation's administrators and to platform roles; members of other organisations use their own
    organisation's screens (Access)."""
    from .access.context import HOME
    if user.platform_roles or user.tenant_id is None or str(user.tenant_id) == str(HOME):
        return user
    raise HTTPException(403, 'This is a platform-wide screen: your organisation is administered under Access › Members and settings.')


@admin_router.get('/users')
def list_users(response: Response, _: Principal = Depends(require_role('ADMIN')), __: Principal = Depends(home_or_platform)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        rows = db.execute('SELECT u.*, (SELECT count(*) FROM cfg_sessions s WHERE s.user_id=u.id AND s.expires_at>now()) AS active_sessions '
                          'FROM cfg_users u ORDER BY username').fetchall()
    return {'items': [_public(r) for r in rows]}


@admin_router.get('/user-account-options')
def user_account_options(response: Response, _: Principal = Depends(require_role('ADMIN')), __home: Principal = Depends(home_or_platform)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        rows = db.execute('SELECT id, code FROM cfg_accounts ORDER BY code').fetchall()
    return {'items': [store.clean(row) for row in rows]}


@admin_router.post('/users', status_code=201)
def create_user(payload: UserCreate, response: Response, admin: Principal = Depends(require_role('ADMIN')), __home: Principal = Depends(home_or_platform), _: Principal = Depends(require_reauth)):
    response.headers['Cache-Control'] = 'no-store'
    password_rules(payload.temporary_password, payload.username)
    with store.transaction('create') as db:
        if db.execute('SELECT 1 FROM cfg_users WHERE username=%s', (payload.username,)).fetchone():
            raise HTTPException(409, 'A user with this username already exists.')
        roles = sorted(set(payload.roles))
        scope = _validated_scope(db, roles, payload.account_scope)
        trade = _validated_trade_scope(db, roles, payload.trade_account_scope)
        row = db.execute('INSERT INTO cfg_users(id, username, display_name, password_hash, roles, account_scope, trade_account_scope) '
                         'VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *',
                         (uuid4(), payload.username, payload.display_name, hash_password(payload.temporary_password),
                          roles, scope, trade)).fetchone()
        store.audit(db, admin.username, 'CREATE', 'user', row['id'], None, _public(row))
        from .access import service as access
        from .access.context import HOME
        db.execute('UPDATE cfg_users SET home_tenant_id=%s WHERE id=%s', (str(HOME), row['id']))
        access.sync_legacy(db, row['id'])   # 1.33.0: a member of the home organisation with matching grants
    return _public(row)


@admin_router.put('/users/{user_id}')
def update_user(user_id: UUID, payload: UserUpdate, response: Response, admin: Principal = Depends(require_role('ADMIN')), __home: Principal = Depends(home_or_platform), _: Principal = Depends(require_reauth)):
    response.headers['Cache-Control'] = 'no-store'
    roles = sorted(set(payload.roles))
    with store.transaction('update') as db:
        before = db.execute('SELECT * FROM cfg_users WHERE id=%s FOR UPDATE', (user_id,)).fetchone()
        if not before:
            raise HTTPException(404, 'User not found.')
        if before['version'] != payload.version:
            raise HTTPException(409, 'This user was changed by someone else. Reload before saving.')
        previous_scope = before['account_scope']
        scope = (_validated_scope(db, roles, payload.account_scope) if 'account_scope' in payload.model_fields_set
                 else previous_scope)
        if scope is not None and roles != ['OBSERVER']:
            raise HTTPException(422, 'Assigned accounts require the Observer role only.')
        trade = (_validated_trade_scope(db, roles, payload.trade_account_scope) if 'trade_account_scope' in payload.model_fields_set
                 else before['trade_account_scope'])
        if trade is not None and not {'TRADING_OPS', 'RISK_APPROVER', 'ADMIN'} & set(roles):
            trade = None   # no trading role left: nothing to limit
        scope_changed = scope != previous_scope or trade != before['trade_account_scope']
        if user_id == admin.user_id and (roles != sorted(before['roles']) or payload.status != before['status'] or scope_changed):
            raise HTTPException(422, 'You cannot change your own roles or status. Ask another administrator.')
        losing_admin = 'ADMIN' in before['roles'] and before['status'] == 'ACTIVE' and ('ADMIN' not in roles or payload.status != 'ACTIVE')
        if losing_admin and _admins_remaining(db, user_id) == 0:
            raise HTTPException(422, 'At least one active administrator must remain.')
        after = db.execute('UPDATE cfg_users SET display_name=%s, roles=%s, status=%s, account_scope=%s, trade_account_scope=%s, '
                           'version=version+1, updated_at=now() WHERE id=%s RETURNING *',
                           (payload.display_name, roles, payload.status, scope, trade, user_id)).fetchone()
        if payload.status != 'ACTIVE' or roles != sorted(before['roles']) or scope_changed:
            db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (user_id,))
        store.audit(db, admin.username, 'UPDATE', 'user', user_id, _public(before), _public(after))
        from .access import service as access
        access.sync_legacy(db, user_id)   # 1.33.0: the home organisation's grants follow the classic screen
    return _public(after)


@admin_router.post('/users/{user_id}/mfa-reset')
def reset_mfa(user_id: UUID, payload: MfaReset, response: Response, admin: Principal = Depends(require_role('ADMIN')), __home: Principal = Depends(home_or_platform), _: Principal = Depends(require_reauth)):
    """A user lost their phone: their two-factor set-up is removed (they set it up again at next sign-in). Sessions end."""
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('update') as db:
        row = db.execute('SELECT username, mfa_enabled_at FROM cfg_users WHERE id=%s FOR UPDATE', (user_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'User not found.')
        db.execute("UPDATE cfg_users SET mfa_secret=NULL, mfa_pending=NULL, mfa_enabled_at=NULL, mfa_last_step=NULL, mfa_recovery='{}', "
                   'version=version+1, updated_at=now() WHERE id=%s', (user_id,))
        db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (user_id,))
        store.audit(db, admin.username, 'MFA_RESET', 'user', user_id, {'mfa_enabled_at': str(row['mfa_enabled_at'])}, {'mfa_enabled_at': None}, payload.reason)
    return {'reset': True}


@admin_router.post('/users/{user_id}/password')
def reset_password(user_id: UUID, payload: PasswordReset, response: Response, admin: Principal = Depends(require_role('ADMIN')), __home: Principal = Depends(home_or_platform), _: Principal = Depends(require_reauth)):
    response.headers['Cache-Control'] = 'no-store'
    if user_id == admin.user_id:
        raise HTTPException(422, 'Use Change password for your own account.')
    with store.transaction('update') as db:
        row = db.execute('SELECT username FROM cfg_users WHERE id=%s FOR UPDATE', (user_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'User not found.')
        password_rules(payload.temporary_password, row['username'])
        db.execute('UPDATE cfg_users SET password_hash=%s, must_change_password=true, failed_attempts=0, locked_until=NULL, '
                   'version=version+1, updated_at=now() WHERE id=%s', (hash_password(payload.temporary_password), user_id))
        db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (user_id,))
        store.audit(db, admin.username, 'RESET_PASSWORD', 'user', user_id, None, None, 'Temporary password issued; sessions ended')
    return {'reset': True}
