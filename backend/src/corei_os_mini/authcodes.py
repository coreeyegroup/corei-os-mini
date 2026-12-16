"""Codes by e-mail and Telegram for recovery and step-up only, and the platform's sign-in floor (1.43.0, DEC-204).

Why it exists: the owner decided (16 Dec 2026) that e-mail and Telegram codes are never a second factor at sign-in — the
authenticator app is — but they may confirm a sensitive action (step-up, for a person without an authenticator, when the
platform allows it) and prove a person who lost their authenticator, whose two-factor is then reset at once by their
organisation's owner or the developer. The developer controls the floor: two-factor for everyone, developer logins always.
Purpose: `policy`/`save_policy` (auth_policy), `floor`, `must_set_up`; `send_codes`/`check_code` (hashed, single use,
5 minutes — 10 for e-mail —, 5 tries, 3 sends per 15 minutes, tied to one purpose and, for step-up, one session);
recovery: `recovery_start`, `recovery_submit`, `recovery_list`, `recovery_decide`.
Must never: accept an e-mail or Telegram code at the sign-in step; store or log a code; tell an unknown caller whether a
login exists; remove two-factor without an owner's or the developer's decision (audited).
Dependencies: config_store, notify (sending), mfa. Consumers: operator_auth (sign-in, reauth), notify_api.
Architectural position: security, beside operator_auth and mfa.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from . import config_store as store, notify

HOME = notify.HOME
DEFAULT = {'mfa_floor': 'ALL', 'platform_always': True, 'grace_days': 0, 'stepup_channel_codes': True,
           'recovery_all_channels': True, 'code_minutes': 5, 'email_code_minutes': 10}
MODES = ('OFF', 'PRIVILEGED', 'ALL')
RANK = {m: i for i, m in enumerate(MODES)}


def policy(db) -> dict:
    return {**DEFAULT, **(store.policy(db, 'auth_policy', {}) or {})}


def save_policy(actor: str, patch: dict) -> dict:
    allowed = {'mfa_floor': lambda v: v in MODES, 'platform_always': lambda v: isinstance(v, bool), 'grace_days': lambda v: isinstance(v, int) and 0 <= v <= 90,
               'stepup_channel_codes': lambda v: isinstance(v, bool), 'recovery_all_channels': lambda v: isinstance(v, bool),
               'code_minutes': lambda v: isinstance(v, int) and 2 <= v <= 15, 'email_code_minutes': lambda v: isinstance(v, int) and 2 <= v <= 30}
    bad = [k for k, v in patch.items() if k not in allowed or not allowed[k](v)]
    if bad:
        raise HTTPException(422, f'Not accepted: {", ".join(bad)}.')
    with store.transaction() as db:
        before = policy(db)
        after = {**before, **patch}
        db.execute("INSERT INTO cfg_policies(key, value) VALUES ('auth_policy', %s) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (Jsonb(after),))
        store.audit(db, actor, 'UPDATE', 'sign-in policy', 'auth_policy', before, after)
        return after


def stricter(a: str, b: str) -> str:
    return a if RANK.get(a, 0) >= RANK.get(b, 0) else b


def floor(db) -> str:
    return policy(db)['mfa_floor']


def must_set_up(db, row: dict, org_needs: bool) -> bool:
    """Two-factor set-up is required now: the organisation's rule (never below the floor, applied by security.policy),
    or a developer login when 'platform_always'; a new person may have grace_days first."""
    if row.get('mfa_enabled_at'):
        return False
    p = policy(db)
    need = org_needs or (bool(row.get('platform_roles')) and p['platform_always'])
    if need and p['grace_days'] and row.get('created_at'):
        from datetime import datetime, timedelta, timezone
        if row['created_at'] + timedelta(days=int(p['grace_days'])) > datetime.now(timezone.utc):
            return False
    return need


# ---------- codes ----------

def _h(user_id, purpose: str, code: str) -> str:
    return hashlib.sha256(f'{user_id}:{purpose}:{code}'.encode()).hexdigest()


def send_codes(db, user_id, purpose: str, *, session_hash: str | None = None, channels: tuple[str, ...] = ('TELEGRAM', 'EMAIL'),
               all_channels: bool = False) -> list[str]:
    """Send a code on the person's first available channel (Telegram, then e-mail) — or on every channel (recovery):
    a separate code per channel. Returns the masked places sent to."""
    recent = db.execute("SELECT count(*) AS n FROM auth_codes WHERE user_id=%s AND purpose=%s AND created_at > now() - interval '15 minutes'",
                        (str(user_id), purpose)).fetchone()['n']
    if recent >= (6 if all_channels else 3):
        raise HTTPException(429, 'Too many codes asked for. Wait 15 minutes.')
    p = policy(db)
    sent: list[str] = []
    what = {'STEP_UP': 'confirm an action in COREI', 'RECOVERY': 'prove it is you after losing your authenticator'}[purpose]
    for ch in channels:
        for c in notify._active(db, user_id, ch)[:1]:
            code = f'{secrets.randbelow(10**6):06d}'
            minutes = p['email_code_minutes'] if ch == 'EMAIL' else p['code_minutes']
            db.execute("INSERT INTO auth_codes(user_id, purpose, channel, code_hash, session_hash, expires_at) VALUES (%s,%s,%s,%s,%s, now() + make_interval(mins => %s))",
                       (str(user_id), purpose, ch, _h(user_id, purpose, code), session_hash, minutes))
            text = (f'Your COREI code to {what}: {code}\nIt expires in {minutes} minutes and works once.\n'
                    'Never share it: COREI will never ask you for it by phone or chat. If you did not ask for it, change your password.')
            try:
                if ch == 'TELEGRAM':
                    notify.send_telegram(c['address'], '🔐 ' + text)
                else:
                    notify.send_email(c['address'], 'Your COREI code', text)
                sent.append(f'{ch.lower()} {notify.masked(c)}')
            except Exception:  # noqa: BLE001 - try the next channel
                continue
            if not all_channels:
                return sent
    return sent


def check_code(db, user_id, purpose: str, code: str | None, *, channel: str | None = None, session_hash: str | None = None) -> bool:
    if not code:
        return False
    rows = db.execute("""SELECT id, code_hash, attempts FROM auth_codes WHERE user_id=%s AND purpose=%s AND used_at IS NULL AND expires_at > now()
                         AND (%s::text IS NULL OR channel=%s) AND (%s::text IS NULL OR session_hash=%s) ORDER BY created_at DESC FOR UPDATE""",
                      (str(user_id), purpose, channel, channel, session_hash, session_hash)).fetchall()
    want = _h(user_id, purpose, code.strip())
    for r in rows:
        if r['attempts'] >= 5:
            continue
        if hmac.compare_digest(r['code_hash'], want):
            db.execute('UPDATE auth_codes SET used_at=now() WHERE id=%s', (r['id'],))
            return True
    if rows:
        db.execute('UPDATE auth_codes SET attempts=attempts+1 WHERE id = ANY(%s)', ([r['id'] for r in rows],))
    return False


# ---------- recovery: lost authenticator ----------

GENERIC = 'If the login and password are right and the login has two-factor, codes were sent to its connected Telegram and e-mail.'


def recovery_start(username: str, password: str, ip: str | None) -> dict:
    from .operator_auth import verify_password
    with store.transaction() as db:
        u = db.execute("SELECT * FROM cfg_users WHERE username=%s AND status='ACTIVE'", (username.strip().lower(),)).fetchone()
        if not u or not verify_password(password, u['password_hash']) or not u['mfa_enabled_at']:
            if u:
                store.audit(db, u['username'], 'RECOVERY_START_FAILED', 'user', u['id'], None, {'ip': ip})
            return {'message': GENERIC, 'sent': []}
        sent = send_codes(db, u['id'], 'RECOVERY', all_channels=True)
        store.audit(db, u['username'], 'RECOVERY_CODES_SENT', 'user', u['id'], None, {'ip': ip, 'to': sent})
    return {'message': GENERIC if sent else 'No Telegram or e-mail is connected to this login: ask your organisation owner or the platform team to reset '
                                             'your two-factor.', 'sent': sent}


def recovery_submit(username: str, password: str, codes: dict, ip: str | None) -> dict:
    """All codes right (one per connected channel when the policy says so) → a request the owner or developer approves."""
    from .operator_auth import verify_password
    with store.transaction() as db:
        u = db.execute("SELECT * FROM cfg_users WHERE username=%s AND status='ACTIVE' FOR UPDATE", (username.strip().lower(),)).fetchone()
        if not u or not verify_password(password, u['password_hash']):
            raise HTTPException(401, 'Login, password or codes are not correct.')
        pending = db.execute("SELECT DISTINCT channel FROM auth_codes WHERE user_id=%s AND purpose='RECOVERY' AND used_at IS NULL AND expires_at > now()",
                             (u['id'],)).fetchall()
        need = [r['channel'] for r in pending]
        if not need:
            raise HTTPException(409, 'No codes are waiting. Ask for new codes.')
        if not policy(db)['recovery_all_channels']:
            need = need[:1] if not any(codes.get(c) for c in need) else [c for c in need if codes.get(c)]
        ok = all(check_code(db, u['id'], 'RECOVERY', codes.get(ch), channel=ch) for ch in need)
        if not ok:
            store.audit(db, u['username'], 'RECOVERY_CODE_FAILED', 'user', u['id'], None, {'ip': ip})
            raise HTTPException(401, 'Login, password or codes are not correct.')
        db.execute("UPDATE auth_recovery_requests SET status='CANCELLED', decided_at=now(), decided_by='superseded' WHERE user_id=%s AND status='PENDING'", (u['id'],))
        rid = db.execute('INSERT INTO auth_recovery_requests(user_id, tenant_id, channels, ip) VALUES (%s,%s,%s,%s) RETURNING id',
                         (u['id'], str(u['home_tenant_id'] or HOME), need, ip)).fetchone()['id']
        store.audit(db, u['username'], 'RECOVERY_REQUESTED', 'user', u['id'], None, {'request': str(rid), 'ip': ip, 'proved': need})
        notify.to_person(db, u['id'], 'SECURITY', 'CRITICAL', 'Two-factor recovery requested',
                         f'Someone who knows your password and received your codes asked to reset your two-factor (address {ip or "unknown"}). '
                         'Your organisation owner or the platform team will approve it. If this was not you, change your password now and tell them.')
        notify.fanout(db, str(u['home_tenant_id'] or HOME), 'APPROVAL_NEEDED', 'WARNING', f'Two-factor recovery for {u["username"]}',
                      f'{u["username"]} lost their authenticator and proved it with codes on {", ".join(c.lower() for c in need)}. '
                      'Approve or reject in Access › Team (or Platform › Sign-in security).', {'user_id': str(u['id'])})
    return {'requested': True, 'message': 'Request sent. Your organisation owner or the platform team approves it; then sign in with your password and set '
                                         'up the authenticator again.'}


def recovery_list(db, tenant_id: str | None) -> list[dict]:
    rows = db.execute("""SELECT r.id, r.status, r.channels, r.ip, r.created_at, r.decided_by, r.decided_at, r.reason, u.id AS user_id, u.username,
                                u.display_name, t.name AS organisation, r.tenant_id
                         FROM auth_recovery_requests r JOIN cfg_users u ON u.id=r.user_id LEFT JOIN org_tenants t ON t.id=r.tenant_id
                         WHERE (%s::uuid IS NULL OR r.tenant_id=%s::uuid) ORDER BY (r.status='PENDING') DESC, r.created_at DESC LIMIT 100""",
                      (tenant_id, tenant_id)).fetchall()
    return [dict(r) for r in rows]


def recovery_decide(actor: str, request_id, approve: bool, reason: str, tenant_id: str | None) -> dict:
    with store.transaction() as db:
        r = db.execute("SELECT * FROM auth_recovery_requests WHERE id=%s AND status='PENDING' AND (%s::uuid IS NULL OR tenant_id=%s::uuid) FOR UPDATE",
                       (str(request_id), tenant_id, tenant_id)).fetchone()
        if not r:
            raise HTTPException(404, 'No pending request.')
        u = db.execute('SELECT username FROM cfg_users WHERE id=%s', (r['user_id'],)).fetchone()
        if u and u['username'] == actor:
            raise HTTPException(409, 'Someone else decides your own recovery.')
        db.execute('UPDATE auth_recovery_requests SET status=%s, decided_by=%s, decided_at=now(), reason=%s WHERE id=%s',
                   ('APPROVED' if approve else 'REJECTED', actor, reason, r['id']))
        if approve:
            db.execute("UPDATE cfg_users SET mfa_secret=NULL, mfa_pending=NULL, mfa_enabled_at=NULL, mfa_last_step=NULL, mfa_recovery='{}', "
                       'version=version+1, updated_at=now() WHERE id=%s', (r['user_id'],))
            db.execute('DELETE FROM cfg_sessions WHERE user_id=%s', (r['user_id'],))
        store.audit(db, actor, 'RECOVERY_APPROVED' if approve else 'RECOVERY_REJECTED', 'user', r['user_id'], None, {'request': str(r['id'])}, reason)
        notify.to_person(db, r['user_id'], 'SECURITY', 'CRITICAL', 'Two-factor recovery ' + ('approved' if approve else 'rejected'),
                         ('Your two-factor was reset by ' + actor + '. Sign in with your password and set up the authenticator again.') if approve
                         else f'{actor} rejected the request: {reason}')
    return {'decided': 'APPROVED' if approve else 'REJECTED'}


def monitor(db, hours: int = 72) -> dict:
    acts = ('SIGN_IN', 'SIGN_IN_FAILED', 'SIGN_IN_BLOCKED', 'REAUTH_FAILED', 'RECOVERY_REQUESTED', 'RECOVERY_CODE_FAILED', 'RECOVERY_APPROVED',
            'RECOVERY_REJECTED', 'MFA_RESET', 'STEP_UP_CODE_SENT')
    counts = {r['action']: r['n'] for r in db.execute('SELECT action, count(*) AS n FROM cfg_audit_log WHERE action = ANY(%s) AND occurred_at > now() - make_interval(hours => %s) '
                                                       'GROUP BY action', (list(acts), hours)).fetchall()}
    recent = db.execute("""SELECT occurred_at, actor, action, after_state, reason FROM cfg_audit_log WHERE action = ANY(%s) AND action <> 'SIGN_IN'
                           ORDER BY id DESC LIMIT 100""", (list(acts),)).fetchall()
    no_mfa = db.execute("SELECT username, platform_roles FROM cfg_users WHERE status='ACTIVE' AND mfa_enabled_at IS NULL ORDER BY username LIMIT 200").fetchall()
    locked = db.execute("SELECT username, locked_until FROM cfg_users WHERE locked_until > now()").fetchall()
    return {'hours': hours, 'counts': counts, 'recent': [dict(r) for r in recent], 'without_two_factor': [dict(r) for r in no_mfa],
            'locked': [dict(r) for r in locked]}
