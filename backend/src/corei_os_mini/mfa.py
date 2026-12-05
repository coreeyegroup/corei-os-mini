"""Operator two-factor sign-in (S-8.3, 1.13.0): authenticator-app codes (TOTP, RFC 6238) and recovery codes; and the
compromised-password check.

Why it exists: a password alone guards accounts that can change risk limits, credentials and order sending. A second
factor the operator holds (a phone authenticator) stops a stolen password from being enough.
Purpose: TOTP generation and verification (SHA-1, 30-second steps, 6 digits, ±1 step for clock drift), with replay
protection (a step is accepted once per user); setting up (pending secret → confirmed with a code → 10 recovery
codes shown once); verifying a code or a recovery code; the breach lookup (Have I Been Pwned range API: only the first
5 hex characters of the password's SHA-1 leave the server).
Responsibilities: the secret is encrypted with the credential key (credentials.encrypt, bound to the user id) and
never returned after set-up; recovery codes are stored as SHA-256 hashes and removed when used.
Must never: log or return a stored secret or recovery code; accept a code twice; send a password or its full hash
anywhere.
Dependencies: credentials (encryption), config_store (policies). Standard library only for TOTP.
Consumers: operator_auth (sign-in, step-up, set-up routes, admin reset, password rules).
Architectural position: security, beside operator_auth.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
import urllib.request
from uuid import UUID

from fastapi import HTTPException

from . import config_store as store
from . import credentials

STEP, DIGITS, DRIFT = 30, 6, 1
PRIVILEGED = ('ADMIN', 'TRADING_OPS', 'RISK_APPROVER')


def _now() -> float:
    return time.time()


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')


def totp(secret: str, at: float, step_offset: int = 0) -> str:
    key = base64.b32decode(secret + '=' * (-len(secret) % 8))
    counter = int(at // STEP) + step_offset
    digest = hmac.new(key, struct.pack('>Q', counter), hashlib.sha1).digest()
    o = digest[-1] & 0x0F
    return str((struct.unpack('>I', digest[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS).zfill(DIGITS)


def uri(username: str, secret: str) -> str:
    return f'otpauth://totp/COREI:{username}?secret={secret}&issuer=COREI&algorithm=SHA1&digits={DIGITS}&period={STEP}'


def seal(user_id: UUID, secret: str) -> bytes:
    return credentials.encrypt(user_id, {'totp': secret})


def _open(user_id: UUID, sealed: bytes) -> str:
    return credentials.decrypt(user_id, bytes(sealed))['totp']


def _hash(code: str) -> str:
    return hashlib.sha256(code.replace('-', '').strip().lower().encode()).hexdigest()


def recovery_codes() -> tuple[list[str], list[str]]:
    codes = [f'{secrets.token_hex(3)}-{secrets.token_hex(3)}' for _ in range(10)]
    return codes, [_hash(c) for c in codes]


def matching_step(secret: str, code: str, last_step: int | None) -> int | None:
    """The 30-second step the code belongs to (now ±1), if it is newer than the last accepted one."""
    code = code.strip().replace(' ', '')
    now = _now()
    for off in (0, -1, 1):
        step = int(now // STEP) + off
        if (last_step is None or step > last_step) and hmac.compare_digest(totp(secret, now, off), code):
            return step
    return None


def verify(db, user: dict, code: str | None, actor: str) -> str | None:
    """'TOTP' or 'RECOVERY' when the code is good (and consumes it), else None. The caller's transaction holds the row."""
    if not code or not user.get('mfa_enabled_at'):
        return None
    step = matching_step(_open(user['id'], user['mfa_secret']), code, user.get('mfa_last_step'))
    if step is not None:
        db.execute('UPDATE cfg_users SET mfa_last_step=%s WHERE id=%s', (step, user['id']))
        return 'TOTP'
    h = _hash(code)
    if h in (user.get('mfa_recovery') or []):
        db.execute('UPDATE cfg_users SET mfa_recovery=array_remove(mfa_recovery, %s) WHERE id=%s', (h, user['id']))
        store.audit(db, actor, 'MFA_RECOVERY_USED', 'user', user['id'], None, None,
                    f"{len(user['mfa_recovery']) - 1} recovery codes left")
        return 'RECOVERY'
    return None


def required(db, roles) -> bool:
    return bool(store.policy(db, 'mfa_required_privileged', False)) and bool(set(roles) & set(PRIVILEGED))


# ---------- compromised passwords ----------

def breach_count(password: str) -> int | None:
    """How often the password appears in known breaches; None when the lookup service cannot be reached."""
    sha = hashlib.sha1(password.encode()).hexdigest().upper()
    try:
        req = urllib.request.Request(f'https://api.pwnedpasswords.com/range/{sha[:5]}', headers={'Add-Padding': 'true', 'User-Agent': 'COREI'})
        with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310 - fixed https host
            for line in r.read().decode().splitlines():
                suffix, _, count = line.partition(':')
                if suffix == sha[5:]:
                    return int(count)
        return 0
    except (OSError, ValueError):
        return None


def refuse_if_breached(password: str) -> None:
    """With the policy on, a password seen in a breach is refused. If the service cannot be reached, the password is
    accepted (the length rule still applies): a lookup outage must not lock people out of changing passwords."""
    try:
        with store.transaction('read') as db:
            on = bool(store.policy(db, 'password_breach_check', False))
    except Exception:  # noqa: BLE001 - no database yet (first setup)
        return
    if on and (breach_count(password) or 0) > 0:
        raise HTTPException(422, 'This password appears in known data breaches. Choose another one (a phrase of unrelated words works well).')
