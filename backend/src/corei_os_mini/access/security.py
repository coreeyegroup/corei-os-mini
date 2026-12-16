"""Sign-in security policy of an organisation (1.38.0, DEC-190).

Why it exists: an organisation must be able to require two-factor sign-in (mfa_mode, at sign-in; the older mfa_required
setting still guards sensitive actions in access.decide), set a password policy (lock-out after failed
attempts, expiry, no reuse), end idle sessions, cap sessions per person, limit sign-in addresses and alert people about a
new sign-in. Before 1.38.0 "two-factor required" was a setting nothing enforced at sign-in (gap M4/S1).
Purpose:
  policy(tenant)          — the effective policy (organisation settings over the built-in defaults).
  mfa_needed(...)         — whether this person must have two-factor sign-in in this organisation (OFF / PRIVILEGED / ALL,
                            plus "require for this person" on the person page).
  ip_allowed(ip, rules)   — the sign-in address check (exact addresses and networks, IPv4 and IPv6).
  check_reuse / remember  — the password reuse rule (the last N hashes are kept, never the passwords).
  client(request)         — the address and browser of a request (for the device list and sign-in history).
  alert_new_sign_in(...)  — the new-device e-mail, when e-mail is configured and the person has an address.
Must never: lower the platform password minimum (6, DEC-186: platform_mode decides it); store a password or a code;
block every owner out of an organisation (the IP rule never applies to a platform login, and the settings screen shows the
caller's address before saving); raise on a failed e-mail (an alert is best effort and logged).
Dependencies: operator_auth (password hashing), alerts (e-mail). Consumers: operator_auth (login, session), access.service
(settings validation), access.manage, access_manage_api. Architectural position: access layer.
"""
from __future__ import annotations

import ipaddress
import logging

from fastapi import HTTPException, Request

log = logging.getLogger(__name__)

DEFAULTS = {'mfa_mode': 'OFF', 'lockout_attempts': 5, 'lockout_minutes': 15, 'password_expiry_days': 0, 'password_reuse': 0,
            'idle_minutes': 0, 'max_sessions': 0, 'sign_in_alerts': False}
MFA_MODES = ('OFF', 'PRIVILEGED', 'ALL')
# Permissions that make a person "privileged" for the PRIVILEGED two-factor mode: they change people, money or risk.
PRIVILEGED_PERMS = frozenset(('org.admin', 'org.members.manage', 'org.roles.edit', 'org.settings.edit', 'risk.approve', 'risk.limit.edit',
                              'trading.live', 'account.credentials.rotate', 'account.connect', 'strategy.version.approve'))
CLASSIC_PRIVILEGED = frozenset(('ADMIN', 'RISK_APPROVER', 'TRADING_OPS'))


_FLOOR: dict = {'at': 0.0, 'mode': None}


def platform_floor() -> str:
    """1.43.0 (DEC-204): the platform's minimum two-factor rule (Platform › Sign-in security); cached 30 s."""
    import time as _t
    if _FLOOR['mode'] is None or _t.monotonic() - _FLOOR['at'] > 30:
        try:
            from .. import authcodes, config_store as store
            with store.transaction('read') as db:
                _FLOOR['mode'] = authcodes.floor(db)
        except Exception:  # noqa: BLE001 - unreadable: the strictest
            _FLOOR['mode'] = 'ALL'
        _FLOOR['at'] = _t.monotonic()
    return _FLOOR['mode']


def policy(t: dict | None) -> dict:
    s = dict((t or {}).get('settings') or {})
    out = {k: s.get(k, v) for k, v in DEFAULTS.items()}
    out['ip_allow'] = list(s.get('ip_allow') or [])
    floor = platform_floor()   # 1.43.0: an organisation's rule is never weaker than the platform's floor
    out['mfa_floor'] = floor
    if MFA_MODES.index(out['mfa_mode'] if out['mfa_mode'] in MFA_MODES else 'OFF') < MFA_MODES.index(floor):
        out['mfa_mode'] = floor
    return out


def validate(patch: dict) -> None:
    if 'mfa_mode' in patch and patch['mfa_mode'] not in MFA_MODES:
        raise HTTPException(422, 'Two-factor rule is OFF, PRIVILEGED or ALL.')
    if 'mfa_mode' in patch and MFA_MODES.index(patch['mfa_mode']) < MFA_MODES.index(platform_floor()):
        raise HTTPException(422, f"The platform requires at least {platform_floor()} for two-factor sign-in; an organisation can be stricter, not weaker.")
    for k, lo, hi in (('lockout_attempts', 3, 50), ('lockout_minutes', 1, 1440), ('password_expiry_days', 0, 3650), ('password_reuse', 0, 24),
                      ('idle_minutes', 0, 1440), ('max_sessions', 0, 100), ('session_minutes', 15, 43200)):
        if k in patch and patch[k] is not None and not (isinstance(patch[k], int) and lo <= patch[k] <= hi):
            raise HTTPException(422, f"{k.replace('_', ' ')} must be a whole number from {lo} to {hi}.")
    if 'orders_paused' in patch and not (isinstance(patch['orders_paused'], dict) and set(patch['orders_paused']) <= {'DEMO', 'LIVE'}
                                         and all(isinstance(v, bool) for v in patch['orders_paused'].values())):
        raise HTTPException(422, 'Order sending is a DEMO / LIVE on-off choice.')
    if 'advanced_screens' in patch and not isinstance(patch['advanced_screens'], bool):
        raise HTTPException(422, 'Advanced screens is on or off.')
    if 'oc_sources' in patch:   # 1.42.0: option-chain sources in order (account ids of this organisation)
        import uuid as _uuid
        v = patch['oc_sources']
        try:
            ok = isinstance(v, list) and len(v) <= 50 and all(_uuid.UUID(str(x)) for x in v)
        except ValueError:
            ok = False
        if not ok:
            raise HTTPException(422, 'Option-chain sources are a list of your account ids, in order.')
    for rule in patch.get('ip_allow') or []:
        try:
            ipaddress.ip_network(str(rule).strip(), strict=False)
        except ValueError:
            raise HTTPException(422, f'Not an address or network: {rule}') from None


def mfa_needed(t: dict | None, permissions, classic_roles, restrictions: dict | None) -> bool:
    if (restrictions or {}).get('require_mfa'):
        return True
    mode = policy(t)['mfa_mode']
    if mode == 'ALL':
        return True
    if mode == 'PRIVILEGED':
        return bool(set(permissions or ()) & PRIVILEGED_PERMS) or bool(set(classic_roles or ()) & CLASSIC_PRIVILEGED)
    return False


def ip_allowed(ip: str, rules: list[str]) -> bool:
    if not rules:
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for rule in rules:
        try:
            if addr in ipaddress.ip_network(str(rule).strip(), strict=False):
                return True
        except ValueError:
            continue
    return False


def client(request: Request | None) -> tuple[str, str]:
    if request is None:
        return '', ''
    fwd = request.headers.get('x-forwarded-for', '')
    ip = (fwd.split(',')[0].strip() if fwd else (request.client.host if request.client else '')) or ''
    return ip[:64], (request.headers.get('user-agent') or '')[:300]


def device_name(user_agent: str) -> str:
    ua = user_agent or ''
    browser = next((n for k, n in (('Edg/', 'Edge'), ('OPR/', 'Opera'), ('Firefox/', 'Firefox'), ('Chrome/', 'Chrome'), ('Safari/', 'Safari'))
                    if k in ua), 'Browser' if ua else 'Unknown')
    system = next((n for k, n in (('Windows', 'Windows'), ('Android', 'Android'), ('iPhone', 'iPhone'), ('iPad', 'iPad'), ('Mac OS', 'macOS'),
                                  ('Linux', 'Linux')) if k in ua), '')
    return f'{browser} on {system}' if system else browser


def check_reuse(row: dict, new_password: str, keep: int) -> None:
    if keep <= 0:
        return
    from .. import operator_auth as oa
    for old in [row.get('password_hash')] + list(row.get('password_history') or [])[:keep]:
        if old and oa.verify_password(new_password, old):
            raise HTTPException(422, f'Choose a password you have not used before (your last {keep} are kept for this check).')


def remember(db, user_id, old_hash: str | None) -> None:
    """Keeps the previous hash for the reuse rule (24 at most) and stamps the change time (for expiry)."""
    db.execute("""UPDATE cfg_users SET password_changed_at=now(),
                  password_history=(CASE WHEN %s::text IS NULL THEN password_history ELSE ARRAY[%s::text] || password_history END)[1:24]
                  WHERE id=%s""", (old_hash, old_hash, str(user_id)))


def expired(row: dict, t: dict | None) -> bool:
    days = int(policy(t)['password_expiry_days'] or 0)
    if not days:
        return False
    from datetime import datetime, timedelta, timezone
    since = row.get('password_changed_at') or row.get('created_at')
    return bool(since) and since < datetime.now(timezone.utc) - timedelta(days=days)


def send_email(to: str | None, subject: str, body: str) -> bool:
    """True when sent. Never raises: no e-mail server or no address means the caller shows the link or code instead."""
    if not to:
        return False
    try:
        from ..alerts import _send_email
        _send_email(to, subject, body)
        return True
    except Exception as exc:  # noqa: BLE001 - e-mail is best effort; the caller reports it was not sent
        log.warning('e-mail to %s not sent: %s', to.split('@')[-1], exc)
        return False


def email_configured() -> bool:
    import os
    try:   # 1.43.0: the service set in Platform › Notifications, or the environment settings
        from .. import config_store as store, notify
        with store.transaction('read') as db:
            return bool(notify.providers_public(db)['EMAIL']['ready'])
    except Exception:  # noqa: BLE001
        return bool(os.getenv('COREI_SMTP_HOST'))


def alert_new_sign_in(db, row: dict, ip: str, ua: str, t: dict | None) -> None:
    if not policy(t)['sign_in_alerts']:
        return
    seen = db.execute('SELECT 1 FROM cfg_sessions WHERE user_id=%s AND ip=%s AND user_agent=%s LIMIT 1', (row['id'], ip, ua)).fetchone()
    if seen:
        return
    # 1.43.0: to every contact of the person (Telegram and e-mail) and their inbox, through the notification outbox
    from .. import notify
    notify.to_person(db, row['id'], 'SECURITY', 'WARNING', 'New sign-in to your COREI account',
                     f"Your login {row['username']} signed in from {device_name(ua)} at address {ip or 'unknown'}.\n"
                     'If this was not you, change your password now and ask your administrator to end your sessions.')
