"""Notifications to people (1.43.0, DEC-204): each person's own Telegram and e-mail, their choices, and the bell inbox.

Why it exists: alerts went only to organisation channels (a bot token and chat id typed by hand). Nobody received news
about their own accounts, nothing proved a chat belonged to the person, and an alert raised by a background job could
reach every organisation's channels.
Purpose:
  - providers: the platform's one COREI Telegram bot and its e-mail service, set on screen (secrets in the credential
    vault); `send_email` and `send_telegram` used by everything that sends (alerts, codes, password reset);
  - contacts: connect Telegram by a one-time deep link (t.me/<bot>?start=<code>, matched by polling the bot), add and
    verify an extra e-mail address; the sign-in e-mail counts as a contact;
  - catalogue: every alert event belongs to a category; Security and critical events cannot be turned off;
  - preferences: categories × channels, accounts, quiet hours (critical ignores them);
  - fan-out: an organisation's event goes to the people of that organisation allowed to see it (an account's event only
    to people who may view that account, checked when it is queued), one row per person × channel, plus the in-app
    inbox row; `to_person` for events about one person (sign-ins, codes are separate — authcodes);
  - delivery with retries, "bot blocked" handling, and receipts.
Must never: put a password, token or code in a notification; send one organisation's event to another organisation's
people; send a group or e-mail more than a summary; let a person read another person's contacts or inbox.
Dependencies: config_store, credentials, access.service (permissions). Consumers: alerts (enqueue, loop), operator_auth,
authcodes, notify_api.
Architectural position: delivery layer beside alerts (organisation channels stay in alerts).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import smtplib
import ssl
import urllib.parse
import urllib.request
from datetime import datetime, time as dtime, timedelta, timezone
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from . import config_store as store, credentials

log = logging.getLogger(__name__)
HOME = '00000000-0000-0000-0000-000000000001'
MAX_ATTEMPTS = 5
MARK = {'INFO': 'ℹ️', 'WARNING': '⚠️', 'CRITICAL': '🛑'}

# ---------- catalogue ----------

CATEGORIES = {
    'SECURITY': {'label': 'Security (sign-ins, password, two-factor, contacts)', 'mandatory': True, 'default': ('TELEGRAM', 'EMAIL')},
    'BROKER': {'label': 'Broker connections and logins', 'mandatory': False, 'default': ('TELEGRAM', 'EMAIL')},
    'ORDERS': {'label': 'Orders and fills', 'mandatory': False, 'default': ('TELEGRAM',)},
    'RISK': {'label': 'Risk, limits and kill switch', 'mandatory': False, 'default': ('TELEGRAM', 'EMAIL')},
    'APPROVALS': {'label': 'Approvals', 'mandatory': False, 'default': ('TELEGRAM',)},
    'SIGNALS': {'label': 'Signals and rules', 'mandatory': False, 'default': ('TELEGRAM',)},
    'MARKET_DATA': {'label': 'Market data', 'mandatory': False, 'default': ('TELEGRAM',)},
    'PLATFORM': {'label': 'Platform (backups, integrity, delivery) — platform team', 'mandatory': True, 'default': ('TELEGRAM', 'EMAIL')},
}
EVENT_CATEGORY = {
    'LOGIN_FAILED': 'BROKER', 'EXPIRY': 'BROKER', 'TRADING': 'ORDERS', 'ROUTE_FALLBACK': 'ORDERS', 'ORDER_SENDING': 'ORDERS',
    'RISK': 'RISK', 'KILL_SWITCH': 'RISK', 'LIVE_CHANGE': 'RISK', 'APPROVAL_NEEDED': 'APPROVALS', 'INTEL_RULE': 'SIGNALS',
    'MARKET_DATA': 'MARKET_DATA', 'DATA_INTEGRITY': 'PLATFORM', 'ESCALATION': 'PLATFORM', 'TEST': 'SECURITY', 'SECURITY': 'SECURITY',
}
CHANNELS = ('TELEGRAM', 'EMAIL')


def category_of(event: str) -> str:
    return EVENT_CATEGORY.get(event, 'PLATFORM')


def catalogue() -> list[dict]:
    return [{'code': k, **v, 'default': list(v['default'])} for k, v in CATEGORIES.items()]


# ---------- providers (the platform's) ----------

def _provider(db, kind: str) -> dict | None:
    r = db.execute('SELECT * FROM ntf_providers WHERE kind=%s', (kind,)).fetchone()
    return dict(r) if r else None


def _secret(p: dict | None) -> str | None:
    if not p or p.get('secret') is None:
        return None
    return credentials.decrypt(p['id'], bytes(p['secret'])).get('secret')


def providers_public(db) -> dict:
    out = {}
    for kind in ('TELEGRAM', 'EMAIL'):
        p = _provider(db, kind) or {}
        s = dict(p.get('settings') or {})
        s.pop('offset', None)
        out[kind] = {**s, 'secret_set': p.get('secret') is not None, 'updated_by': p.get('updated_by'), 'updated_at': p.get('updated_at')}
    out['EMAIL']['env_fallback'] = bool(os.getenv('COREI_SMTP_HOST')) and not out['EMAIL'].get('host')
    out['TELEGRAM']['ready'] = bool(out['TELEGRAM']['secret_set'] and out['TELEGRAM'].get('username'))
    out['EMAIL']['ready'] = bool(out['EMAIL'].get('host')) or out['EMAIL']['env_fallback']
    return out


def save_provider(actor: str, kind: str, settings: dict, secret: str | None) -> dict:
    keys = {'TELEGRAM': ('username', 'enabled'), 'EMAIL': ('host', 'port', 'user', 'sender', 'starttls', 'enabled')}[kind]
    clean = {k: settings[k] for k in keys if k in settings}
    if kind == 'TELEGRAM' and clean.get('username'):
        clean['username'] = str(clean['username']).lstrip('@')
    with store.transaction() as db:
        before = _provider(db, kind)
        pid = before['id'] if before else None
        if before is None:
            pid = db.execute('INSERT INTO ntf_providers(kind) VALUES (%s) RETURNING id', (kind,)).fetchone()['id']
        merged = {**((before or {}).get('settings') or {}), **clean}
        enc = credentials.encrypt(pid, {'secret': secret}) if secret else None
        db.execute('UPDATE ntf_providers SET settings=%s, secret=COALESCE(%s, secret), updated_by=%s, updated_at=now() WHERE kind=%s',
                   (Jsonb(merged), enc, actor, kind))
        store.audit(db, actor, 'UPDATE', 'notification provider', pid, {k: v for k, v in ((before or {}).get('settings') or {}).items() if k != 'offset'},
                    {k: v for k, v in merged.items() if k != 'offset'} | {'secret_changed': bool(secret)})
        return providers_public(db)


def send_email(to: str, subject: str, body: str) -> None:
    """The e-mail service set in Platform › Notifications; else the server's COREI_SMTP_* settings (as before)."""
    with store.transaction('read') as db:
        p = _provider(db, 'EMAIL')
    s = dict((p or {}).get('settings') or {})
    host = s.get('host') or os.getenv('COREI_SMTP_HOST')
    if not host or s.get('enabled') is False:
        raise RuntimeError('No e-mail service is set (Platform › Notifications › E-mail).')
    from_s = s.get('host') and s
    user = (s.get('user') if from_s else os.getenv('COREI_SMTP_USER')) or None
    password = _secret(p) if from_s else os.getenv('COREI_SMTP_PASSWORD', '')
    port = int((s.get('port') if from_s else os.getenv('COREI_SMTP_PORT', '587')) or 587)
    starttls = (s.get('starttls', True) if from_s else os.getenv('COREI_SMTP_STARTTLS', 'true').lower() != 'false')
    sender = (s.get('sender') if from_s else os.getenv('COREI_SMTP_FROM')) or user or 'corei@localhost'
    msg = EmailMessage()
    msg['Subject'] = f'[COREI] {subject}'
    msg['From'] = sender
    msg['To'] = to
    msg.set_content(body)
    smtp_cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
    with smtp_cls(host, port, timeout=15) as smtp:
        if starttls and port != 465:
            smtp.starttls(context=ssl.create_default_context())
        if user:
            smtp.login(user, password or '')
        smtp.send_message(msg)


class TelegramBlocked(RuntimeError):
    """The person blocked the bot or deleted the chat: the contact is disconnected."""


def _bot(db=None) -> tuple[str, dict]:
    if db is None:
        with store.transaction('read') as d:
            p = _provider(d, 'TELEGRAM')
    else:
        p = _provider(db, 'TELEGRAM')
    token = _secret(p)
    if not token or ((p or {}).get('settings') or {}).get('enabled') is False:
        raise RuntimeError('The COREI Telegram bot is not set (Platform › Notifications › Telegram).')
    return token, dict(p.get('settings') or {})


def _telegram(token: str, method: str, payload: dict, timeout: int = 15) -> dict:
    req = urllib.request.Request(f'https://api.telegram.org/bot{token}/{method}', data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 - fixed https host
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:300]
        if e.code == 403:
            raise TelegramBlocked(detail) from None
        raise RuntimeError(f'Telegram {e.code}: {detail}') from None


def send_telegram(chat_id: str, text: str, token: str | None = None) -> None:
    token = token or _bot()[0]
    _telegram(token, 'sendMessage', {'chat_id': chat_id, 'text': text[:4000], 'disable_web_page_preview': True})


# ---------- contacts ----------

def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def contacts(db, user_id) -> list[dict]:
    """The person's contacts: their sign-in e-mail (always), and connected Telegram chats and extra e-mail addresses."""
    u = db.execute('SELECT email FROM cfg_users WHERE id=%s', (str(user_id),)).fetchone()
    out = []
    if u and u['email']:
        out.append({'id': None, 'kind': 'EMAIL', 'address': u['email'], 'label': 'Sign-in e-mail', 'status': 'ACTIVE', 'source': 'login'})
    for r in db.execute('SELECT id, kind, address, label, status, verified_at, last_error FROM ntf_contacts WHERE user_id=%s ORDER BY kind, created_at',
                        (str(user_id),)).fetchall():
        out.append(dict(r) | {'id': str(r['id']), 'source': 'connected'})
    return out


def _active(db, user_id, kind: str) -> list[dict]:
    return [c for c in contacts(db, user_id) if c['kind'] == kind and c['status'] == 'ACTIVE']


def masked(c: dict) -> str:
    a = c['address']
    if c['kind'] == 'EMAIL' and '@' in a:
        n, d = a.split('@', 1)
        return f'{n[:2]}…@{d}'
    return c.get('label') or 'Telegram'


def telegram_link(actor: str, user_id) -> dict:
    """A one-time link (10 minutes) that connects the person's Telegram when they press Start."""
    with store.transaction() as db:
        token, s = _bot(db)
        code = secrets.token_urlsafe(24).replace('-', 'x').replace('_', 'y')[:32]
        db.execute("INSERT INTO ntf_link_codes(code_hash, user_id, kind, expires_at) VALUES (%s,%s,'TELEGRAM', now() + interval '10 minutes')",
                   (_hash(code), str(user_id)))
        store.audit(db, actor, 'TELEGRAM_LINK_STARTED', 'user', user_id, None, None)
    url = f"https://t.me/{s['username']}?start={code}"
    return {'url': url, 'bot': s['username'], 'expires_in_s': 600}


def poll_telegram(transaction=store.transaction) -> int:
    """Read the bot's new messages; '/start <code>' connects that chat to the person who asked for the code."""
    try:
        token, s = _bot()
    except RuntimeError:
        return 0
    offset = int(s.get('offset') or 0)
    res = _telegram(token, 'getUpdates', {'offset': offset + 1 if offset else 0, 'timeout': 0, 'allowed_updates': ['message']})
    linked = 0
    last = offset
    for u in res.get('result', []):
        last = max(last, int(u['update_id']))
        m = u.get('message') or {}
        text = (m.get('text') or '').strip()
        chat = m.get('chat') or {}
        if chat.get('type') != 'private' or not text.startswith('/start'):
            continue
        parts = text.split(maxsplit=1)
        reply = 'Open COREI › My account › Notifications › Telegram › Connect to link this chat.'
        if len(parts) == 2:
            with transaction() as db:
                row = db.execute("SELECT * FROM ntf_link_codes WHERE code_hash=%s AND kind='TELEGRAM' AND used_at IS NULL AND expires_at > now() FOR UPDATE",
                                 (_hash(parts[1].strip()),)).fetchone()
                if row:
                    who = m.get('from') or {}
                    label = '@' + who['username'] if who.get('username') else (who.get('first_name') or 'Telegram')
                    old = [c for c in _active(db, row['user_id'], 'TELEGRAM') if c['address'] != str(chat['id'])]
                    db.execute("""INSERT INTO ntf_contacts(user_id, kind, address, label) VALUES (%s,'TELEGRAM',%s,%s)
                                  ON CONFLICT (user_id, kind, address) DO UPDATE SET status='ACTIVE', label=EXCLUDED.label, verified_at=now(), last_error=NULL""",
                               (str(row['user_id']), str(chat['id']), label))
                    db.execute('UPDATE ntf_link_codes SET used_at=now() WHERE code_hash=%s', (row['code_hash'],))
                    u = db.execute('SELECT username, display_name FROM cfg_users WHERE id=%s', (str(row['user_id']),)).fetchone()
                    store.audit(db, u['username'], 'TELEGRAM_CONNECTED', 'user', row['user_id'], None, {'label': label})
                    to_person(db, row['user_id'], 'SECURITY', 'INFO', 'Telegram connected',
                              f'Telegram {label} now receives COREI notifications for {u["display_name"] or u["username"]}.'
                              + (' Your other Telegram chat still receives them too; disconnect it in My account if it is not yours.' if old else ''))
                    reply = f'Connected to COREI as {u["display_name"] or u["username"]}. You will get your notifications here. ' \
                            'COREI will never ask you for a password or code in this chat.'
                    linked += 1
                else:
                    reply = 'This link is not valid any more (used or older than 10 minutes). Open COREI and press Connect again.'
        try:
            send_telegram(str(chat['id']), reply, token)
        except Exception:  # noqa: BLE001 - the reply is a courtesy
            log.warning('Telegram reply failed', exc_info=True)
    if last != offset:
        with transaction() as db:
            db.execute("UPDATE ntf_providers SET settings = settings || jsonb_build_object('offset', %s::bigint) WHERE kind='TELEGRAM'", (last,))
    return linked


def add_email(actor: str, user_id, address: str) -> dict:
    """An extra e-mail address: a 6-digit code is sent to it; it receives nothing until verified."""
    address = address.strip().lower()
    code = f'{secrets.randbelow(10**6):06d}'
    with store.transaction() as db:
        db.execute("UPDATE ntf_link_codes SET used_at=now() WHERE user_id=%s AND kind='EMAIL' AND used_at IS NULL", (str(user_id),))
        db.execute("INSERT INTO ntf_link_codes(code_hash, user_id, kind, address, expires_at) VALUES (%s,%s,'EMAIL',%s, now() + interval '15 minutes')",
                   (_hash(f'{user_id}:{code}'), str(user_id), address))
        store.audit(db, actor, 'EMAIL_CONTACT_STARTED', 'user', user_id, None, {'address': address})
    try:
        send_email(address, 'Verify this address for COREI notifications',
                   f'Your verification code is {code}. It expires in 15 minutes.\n'
                   'Enter it in COREI › My account › Notifications. If you did not ask for this, ignore this e-mail.')
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f'The code could not be sent: {e}') from None
    return {'sent_to': address}


def verify_email(actor: str, user_id, code: str) -> dict:
    with store.transaction() as db:
        row = db.execute("SELECT * FROM ntf_link_codes WHERE user_id=%s AND kind='EMAIL' AND used_at IS NULL AND expires_at > now() "
                         'ORDER BY created_at DESC LIMIT 1 FOR UPDATE', (str(user_id),)).fetchone()
        if not row or row['attempts'] >= 5:
            raise HTTPException(409, 'No code is waiting (or too many tries). Add the address again.')
        if row['code_hash'] != _hash(f'{user_id}:{code.strip()}'):
            db.execute('UPDATE ntf_link_codes SET attempts=attempts+1 WHERE code_hash=%s', (row['code_hash'],))
            raise HTTPException(422, 'The code is not correct.')
        db.execute('UPDATE ntf_link_codes SET used_at=now() WHERE code_hash=%s', (row['code_hash'],))
        db.execute("""INSERT INTO ntf_contacts(user_id, kind, address, label) VALUES (%s,'EMAIL',%s,%s)
                      ON CONFLICT (user_id, kind, address) DO UPDATE SET status='ACTIVE', verified_at=now(), last_error=NULL""",
                   (str(user_id), row['address'], row['address']))
        store.audit(db, actor, 'EMAIL_CONTACT_VERIFIED', 'user', user_id, None, {'address': row['address']})
        to_person(db, user_id, 'SECURITY', 'INFO', 'E-mail address added', f'{row["address"]} now receives COREI notifications.')
    return {'verified': row['address']}


def remove_contact(actor: str, user_id, contact_id) -> None:
    with store.transaction() as db:
        r = db.execute('DELETE FROM ntf_contacts WHERE id=%s AND user_id=%s RETURNING kind, address, label', (str(contact_id), str(user_id))).fetchone()
        if not r:
            raise HTTPException(404, 'Contact not found.')
        store.audit(db, actor, 'CONTACT_REMOVED', 'user', user_id, {'kind': r['kind'], 'label': r['label']}, None)
        to_person(db, user_id, 'SECURITY', 'WARNING', f'{r["kind"].title()} contact removed',
                  f'{r["label"] or r["kind"]} no longer receives COREI notifications. If this was not you, change your password now.')


# ---------- preferences ----------

DEFAULT_PREFS = {'categories': {}, 'accounts': None, 'quiet': None, 'min_severity': 'INFO'}
SEV = {'INFO': 0, 'WARNING': 1, 'CRITICAL': 2}


def prefs(db, user_id) -> dict:
    r = db.execute('SELECT prefs FROM ntf_prefs WHERE user_id=%s', (str(user_id),)).fetchone()
    p = {**DEFAULT_PREFS, **((r or {}).get('prefs') or {})}
    cats = {}
    for code, c in CATEGORIES.items():
        mine = (p['categories'] or {}).get(code) or {}
        cats[code] = {ch: (True if c['mandatory'] else bool(mine.get(ch, ch in c['default']))) for ch in CHANNELS}
    return {**p, 'categories': cats}


def save_prefs(actor: str, user_id, patch: dict) -> dict:
    cats = patch.get('categories') or {}
    if not isinstance(cats, dict) or any(k not in CATEGORIES or not isinstance(v, dict) or any(ch not in CHANNELS or not isinstance(b, bool) for ch, b in v.items())
                                         for k, v in cats.items()):
        raise HTTPException(422, 'Categories are {CATEGORY: {TELEGRAM|EMAIL: true|false}}.')
    acc = patch.get('accounts')
    if acc is not None and not (isinstance(acc, list) and all(isinstance(x, str) for x in acc) and len(acc) <= 500):
        raise HTTPException(422, 'Accounts is null (all I can see) or a list of account ids.')
    q = patch.get('quiet')
    if q is not None:
        try:
            ok = isinstance(q, dict) and dtime.fromisoformat(q['from']) is not None and dtime.fromisoformat(q['to']) is not None and ZoneInfo(q.get('tz') or 'Asia/Kolkata')
        except Exception:  # noqa: BLE001
            ok = False
        if not ok:
            raise HTTPException(422, 'Quiet hours are {"from": "22:00", "to": "07:00", "tz": "Asia/Kolkata"}.')
    if patch.get('min_severity', 'INFO') not in SEV:
        raise HTTPException(422, 'Minimum severity is INFO, WARNING or CRITICAL.')
    with store.transaction() as db:
        before = prefs(db, user_id)
        new = {'categories': {k: {**before['categories'][k], **cats.get(k, {})} for k in CATEGORIES},
               'accounts': acc, 'quiet': q, 'min_severity': patch.get('min_severity', 'INFO')}
        db.execute('INSERT INTO ntf_prefs(user_id, prefs) VALUES (%s,%s) ON CONFLICT (user_id) DO UPDATE SET prefs=EXCLUDED.prefs, updated_at=now()',
                   (str(user_id), Jsonb(new)))
        store.audit(db, actor, 'NOTIFICATION_PREFS', 'user', user_id, before, new)
        return prefs(db, user_id)


def _quiet_until(p: dict, now: datetime) -> datetime | None:
    q = p.get('quiet')
    if not q:
        return None
    tz = ZoneInfo(q.get('tz') or 'Asia/Kolkata')
    local = now.astimezone(tz)
    a, b = dtime.fromisoformat(q['from']), dtime.fromisoformat(q['to'])
    t = local.time()
    inside = (a <= t < b) if a < b else (t >= a or t < b)
    if not inside:
        return None
    end = datetime.combine(local.date() + (timedelta(days=1) if a > b and t >= a else timedelta()), b, tz)
    return end


# ---------- recipients and fan-out ----------

def _people(db, tenant_id: str, category: str) -> list[dict]:
    if category == 'PLATFORM':
        return [dict(r) for r in db.execute("SELECT id, username, roles, platform_roles, home_tenant_id FROM cfg_users WHERE status='ACTIVE' "
                                            "AND cardinality(platform_roles) > 0").fetchall()]
    return [dict(r) for r in db.execute(
        """SELECT DISTINCT u.id, u.username, u.roles, u.platform_roles, u.home_tenant_id FROM cfg_users u
           LEFT JOIN org_memberships m ON m.user_id=u.id AND m.tenant_id=%s AND m.status='ACTIVE'
           WHERE u.status='ACTIVE' AND (m.id IS NOT NULL OR (%s = %s AND COALESCE(u.home_tenant_id, %s::uuid) = %s::uuid))""",
        (tenant_id, tenant_id, HOME, HOME, HOME)).fetchall()]


def may_see(db, user: dict, tenant_id: str, category: str, account_id: str | None) -> bool:
    """Whether a person may receive this event: an account's event only if they may view that account now."""
    from .access import service as svc
    if category == 'PLATFORM':
        return bool(user.get('platform_roles'))
    r = svc.resolve(db, user, tenant_id)
    if tenant_id == HOME and user.get('roles') and not r['grants']:
        return True   # classic home-organisation users: as before
    if category == 'APPROVALS' and not any('approve' in p for p in r['permissions']) and not ({'ADMIN', 'RISK_APPROVER'} & set(r['legacy'])):
        return False
    if not account_id:
        return bool(r['permissions'] or r['legacy'])
    cover = svc.scope_accounts(db, tenant_id, r['grants'], 'account.view')
    return cover is None or account_id in cover


def fanout(db, tenant_id, event: str, severity: str, title: str, body: str, refs: dict | None) -> int:
    """Queue an organisation's event to its people (in-app always; Telegram and e-mail by their choices)."""
    category = category_of(event)
    tenant_id = str(tenant_id or HOME)
    account_id = (refs or {}).get('account_id')
    n = 0
    for u in _people(db, tenant_id, category):
        if not may_see(db, u, tenant_id, category, account_id):
            continue
        n += _queue(db, u['id'], tenant_id, event, category, severity, title, body, refs)
    return n


def to_person(db, user_id, event: str, severity: str, title: str, body: str, refs: dict | None = None) -> int:
    """An event about one person (sign-in, contact change, recovery): to them only, on every connected channel."""
    u = db.execute('SELECT home_tenant_id FROM cfg_users WHERE id=%s', (str(user_id),)).fetchone()
    return _queue(db, user_id, str((u or {}).get('home_tenant_id') or HOME), event, category_of(event), severity, title, body, refs)


def _queue(db, user_id, tenant_id: str, event: str, category: str, severity: str, title: str, body: str, refs: dict | None) -> int:
    p = prefs(db, user_id)
    critical = severity == 'CRITICAL' or CATEGORIES[category]['mandatory']
    acc_filter = p.get('accounts')
    if not critical and acc_filter is not None and (refs or {}).get('account_id') and refs['account_id'] not in acc_filter:
        return 0
    rj = Jsonb(refs) if refs else None
    db.execute("INSERT INTO ntf_deliveries(user_id, tenant_id, event, category, severity, title, body, refs, channel, status, sent_at) "
               "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'IN_APP','SENT', now())", (str(user_id), tenant_id, event, category, severity, title[:200], body[:4000], rj))
    if not critical and SEV[severity] < SEV.get(p.get('min_severity') or 'INFO', 0):
        return 1
    hold = None if critical else _quiet_until(p, datetime.now(timezone.utc))
    n = 1
    for ch in CHANNELS:
        if not (critical or p['categories'][category][ch]):
            continue
        for c in _active(db, user_id, ch):
            db.execute('INSERT INTO ntf_deliveries(user_id, tenant_id, event, category, severity, title, body, refs, channel, contact_id, address, not_before) '
                       'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                       (str(user_id), tenant_id, event, category, severity, title[:200], body[:4000], rj, ch, c['id'], c['address'], hold))
            n += 1
    return n


# ---------- delivery ----------

def _render(d: dict) -> tuple[str, str]:
    """Telegram (the person's private chat): full. E-mail: the same text with a pointer to COREI for the record."""
    text = f"{MARK.get(d['severity'], '')} COREI · {d['title']}\n\n{d['body']}"
    mail = f"{d['body']}\n\n— Open COREI for the full record. This message was sent to you because of your notification choices " \
           '(My account › Notifications). COREI never asks for passwords or codes by e-mail.'
    return text, mail


def send_pending(transaction=store.transaction, limit: int = 30) -> int:
    """1.43.3: one delivery per transaction. Sending up to `limit` messages inside one transaction kept it open (idle in
    transaction) for 20 s and more on the live server while Telegram and e-mail answered; now each message holds only its
    own row, and only while it is sent."""
    sent = 0
    token = None
    for _ in range(limit):
        with transaction('update') as db:
            d = db.execute("SELECT * FROM ntf_deliveries WHERE status='PENDING' AND (not_before IS NULL OR not_before <= now()) "
                           'ORDER BY (severity = %s) DESC, id LIMIT 1 FOR UPDATE SKIP LOCKED', ('CRITICAL',)).fetchone()
            if not d:
                break
            text, mail = _render(d)
            try:
                if d['channel'] == 'TELEGRAM':
                    token = token or _bot(db)[0]
                    send_telegram(d['address'], text, token)
                else:
                    send_email(d['address'], d['title'], mail)
                db.execute("UPDATE ntf_deliveries SET status='SENT', sent_at=now(), attempts=attempts+1 WHERE id=%s", (d['id'],))
                sent += 1
            except TelegramBlocked as e:
                db.execute("UPDATE ntf_deliveries SET status='FAILED', attempts=attempts+1, last_error=%s WHERE id=%s", (str(e)[:300], d['id']))
                if d['contact_id']:
                    db.execute("UPDATE ntf_contacts SET status='DISCONNECTED', last_error=%s WHERE id=%s", ('Telegram refused: the bot was blocked or the chat deleted', d['contact_id']))
                    for c in _active(db, d['user_id'], 'EMAIL'):
                        db.execute("INSERT INTO ntf_deliveries(user_id, tenant_id, event, category, severity, title, body, channel, contact_id, address) "
                                   "VALUES (%s,%s,'SECURITY','SECURITY','WARNING','Telegram disconnected',%s,'EMAIL',%s,%s)",
                                   (str(d['user_id']), d['tenant_id'], 'Telegram refused our messages (the bot was blocked or the chat deleted). '
                                    'Connect it again in COREI › My account › Notifications.', c['id'], c['address']))
            except Exception as e:  # noqa: BLE001 - recorded and retried
                attempts = d['attempts'] + 1
                db.execute('UPDATE ntf_deliveries SET attempts=%s, last_error=%s, status=%s, not_before=now() + make_interval(secs => %s) WHERE id=%s',
                           (attempts, str(e)[:300], 'FAILED' if attempts >= MAX_ATTEMPTS else 'PENDING', 30 * attempts, d['id']))
    return sent


def inbox(db, user_id, limit: int = 100) -> dict:
    rows = db.execute("SELECT id, event, category, severity, title, body, refs, created_at, read_at FROM ntf_deliveries "
                      "WHERE user_id=%s AND channel='IN_APP' ORDER BY id DESC LIMIT %s", (str(user_id), limit)).fetchall()
    unread = db.execute("SELECT count(*) AS n FROM ntf_deliveries WHERE user_id=%s AND channel='IN_APP' AND read_at IS NULL", (str(user_id),)).fetchone()['n']
    return {'items': [dict(r) for r in rows], 'unread': unread}


def mark_read(db, user_id, ids: list[int] | None) -> int:
    if ids:
        return db.execute("UPDATE ntf_deliveries SET read_at=now() WHERE user_id=%s AND channel='IN_APP' AND read_at IS NULL AND id = ANY(%s)",
                          (str(user_id), ids)).rowcount
    return db.execute("UPDATE ntf_deliveries SET read_at=now() WHERE user_id=%s AND channel='IN_APP' AND read_at IS NULL", (str(user_id),)).rowcount


def log_rows(db, *, user: str | None = None, status: str | None = None, limit: int = 200) -> list[dict]:
    rows = db.execute("""SELECT d.id, u.username, t.name AS organisation, d.event, d.category, d.severity, d.title, d.channel, d.status,
                                d.attempts, d.last_error, d.created_at, d.sent_at
                         FROM ntf_deliveries d JOIN cfg_users u ON u.id=d.user_id LEFT JOIN org_tenants t ON t.id=d.tenant_id
                         WHERE d.channel <> 'IN_APP' AND (%s::text IS NULL OR u.username=%s) AND (%s::text IS NULL OR d.status=%s)
                         ORDER BY d.id DESC LIMIT %s""", (user, user, status, status, limit)).fetchall()
    return [dict(r) for r in rows]


def test_person(actor: str, user_id) -> int:
    with store.transaction() as db:
        n = to_person(db, user_id, 'TEST', 'INFO', 'Test notification',
                      f'Test sent by {actor}. If you can read this on Telegram or e-mail, notifications reach you.')
        store.audit(db, actor, 'NOTIFICATION_TEST', 'user', user_id, None, None)
    return n


def cycle(transaction=store.transaction) -> None:
    """One pass of the delivery loop: connect new Telegram chats, then deliver."""
    try:
        poll_telegram(transaction)
    except Exception:  # noqa: BLE001 - a Telegram outage must not stop e-mail delivery
        log.warning('Telegram poll failed', exc_info=True)
    send_pending(transaction)


def quote(s: str) -> str:
    return urllib.parse.quote(s)
