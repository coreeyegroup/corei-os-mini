"""Alerts: e-mail, Telegram and webhook channels with a durable outbox.

Owns: channel records (secrets encrypted in the credential vault), queuing an alert in
the same transaction as the change that caused it (so an alert is never lost or sent
for a change that rolled back), and delivering queued alerts with retries.
0.76.0: an alert keeps the ids it is about (refs: order, deployment, scan run, plan, account, symbol) so the history
and its webhook open the exact record; with no channel it is still recorded (SKIPPED) for the history.

1.14.0 (S-8.4): a CRITICAL alert whose delivery failed is escalated once to every active channel; the loop pings
COREI_DEADMAN_URL every 5 minutes (an outside service alarms when the pings stop) and its /fail address on a failure.

Delivery settings: e-mail uses COREI_SMTP_HOST, COREI_SMTP_PORT (587), COREI_SMTP_USER,
COREI_SMTP_PASSWORD, COREI_SMTP_FROM, COREI_SMTP_STARTTLS (true). Telegram uses the bot
token stored on the channel. Webhooks are POSTed JSON, signed with HMAC-SHA256 of the
body in X-COREI-Signature when the channel has a secret.
1.43.0 (DEC-204): every alert belongs to one organisation — the account's (refs.account_id), else the session's, else the
home organisation — and goes only to that organisation's channels (a background job with no organisation used to send to
every organisation's channels). Each alert also goes to the organisation's people (notify.fanout: their own Telegram and
e-mail, by their choices, and the in-app inbox). E-mail uses the service set in Platform › Notifications (environment
settings remain the fallback); an organisation's Telegram channel without its own bot uses the platform's COREI bot.
Must never: drop an alert silently, put a credential or secret in a message, or send one organisation's alert to another's.
"""
from __future__ import annotations

import asyncio
import time
import hashlib
import hmac
import json
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from typing import Any
import urllib.request
from uuid import UUID, uuid4

from fastapi import HTTPException

from . import credentials

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
SEVERITY_MARK = {'INFO': 'ℹ️', 'WARNING': '⚠️', 'CRITICAL': '🛑'}


def tenant_for(db, refs: dict | None) -> str:
    """1.43.0: the organisation an alert belongs to — the session's (a request: row security already limits it to that
    organisation); else, in a background job, the account's; else the home organisation."""
    r = db.execute("SELECT NULLIF(current_setting('corei.tenant_id', true), '') AS t").fetchone()
    if (r or {}).get('t'):
        return r['t']
    acc = (refs or {}).get('account_id')
    if acc:
        a = db.execute('SELECT tenant_id FROM cfg_accounts WHERE id=%s', (str(acc),)).fetchone()
        if a and a['tenant_id']:
            return str(a['tenant_id'])
    return HOME


HOME = '00000000-0000-0000-0000-000000000001'


def enqueue(db, event: str, severity: str, title: str, body: str, refs: dict | None = None, tenant_id: str | None = None) -> int:
    """Queue one alert per active channel subscribed to the event. Returns the count.
    refs (0.76.0): the ids the alert is about — order_id, deployment_id, run_id, plan_id, account_id, symbol — kept with
    the alert and sent with its webhook, so a reader can open the exact record."""
    refs = {k: str(v) for k, v in (refs or {}).items() if v is not None} or None
    tenant = str(tenant_id or tenant_for(db, refs))
    channels = db.execute("SELECT id FROM cfg_alert_channels WHERE status='ACTIVE' AND %s = ANY(events) AND tenant_id=%s", (event, tenant)).fetchall()
    for channel in channels:
        db.execute('INSERT INTO cfg_alert_outbox(event, severity, title, body, channel_id, refs, tenant_id) VALUES (%s,%s,%s,%s,%s,%s,%s)',
                   (event, severity, title[:200], body[:2000], channel['id'], json.dumps(refs) if refs else None, tenant))
    if not channels:   # still recorded for the history and its links, never sent
        db.execute("INSERT INTO cfg_alert_outbox(event, severity, title, body, channel_id, status, refs, tenant_id) VALUES (%s,%s,%s,%s,NULL,'SKIPPED',%s,%s)",
                   (event, severity, title[:200], body[:2000], json.dumps(refs) if refs else None, tenant))
    # 1.43.0: the organisation's people — their own Telegram and e-mail, by their choices, and the inbox. A savepoint keeps
    # a problem here from aborting the caller's change; the organisation's channels above are already queued.
    try:
        from . import notify
        with db.transaction():
            notify.fanout(db, tenant, event, severity, title, body, refs)
    except Exception:  # noqa: BLE001
        log.warning('person notifications not queued for %s', event, exc_info=True)
    # Integration webhooks (0.65.0): the same event, to subscribed applications. A savepoint keeps any problem here
    # from aborting the caller's transaction; the alert itself is never affected.
    try:
        from .integration import catalog as int_catalog, webhooks as int_webhooks
        with db.transaction():
            int_webhooks.emit(db, int_catalog.ALERT_EVENT_MAP.get(event, 'system.alert'),
                              {'alert_event': event, 'severity': severity, 'title': title[:200], 'body': body[:2000], 'refs': refs or {}})
    except Exception:  # noqa: BLE001 - webhooks are optional; alerts must still be queued
        log.debug('Integration webhook fan-out skipped', exc_info=True)
    return len(channels)


# ---------- channels ----------

def _public(row: dict) -> dict:
    out = {k: (str(v) if isinstance(v, UUID) else v) for k, v in row.items() if k != 'secret'}
    out['has_secret'] = row.get('secret') is not None
    return out


def list_channels(db) -> list[dict]:
    rows = db.execute('SELECT c.*, (SELECT max(sent_at) FROM cfg_alert_outbox o WHERE o.channel_id=c.id) AS last_sent_at, '
                      "(SELECT count(*) FROM cfg_alert_outbox o WHERE o.channel_id=c.id AND o.status='FAILED') AS failed_count "
                      'FROM cfg_alert_channels c ORDER BY c.name').fetchall()
    return [_public(r) for r in rows]


def save_channel(db, actor: str, data, channel_id: UUID | None, version: int | None, audit) -> dict:
    values = data.model_dump(mode='python')
    secret = values.pop('secret', None)
    if data.kind == 'TELEGRAM' and secret is None and channel_id is None:
        raise HTTPException(422, 'A Telegram channel needs the bot token.')
    record_id = channel_id or uuid4()
    encrypted = credentials.encrypt(record_id, {'secret': secret.get_secret_value()}) if secret is not None else None
    if channel_id is None:
        db.execute('INSERT INTO cfg_alert_channels(id, kind, name, target, secret, events, status) VALUES (%s,%s,%s,%s,%s,%s,%s)',
                   (record_id, values['kind'], values['name'], values['target'], encrypted, list(values['events']), values['status']))
        before = None
    else:
        before = db.execute('SELECT * FROM cfg_alert_channels WHERE id=%s FOR UPDATE', (channel_id,)).fetchone()
        if not before:
            raise HTTPException(404, 'Alert channel not found.')
        if before['version'] != version:
            raise HTTPException(409, 'This alert channel was changed by someone else. Reload it before saving.')
        db.execute('UPDATE cfg_alert_channels SET kind=%s, name=%s, target=%s, events=%s, status=%s, '
                   'secret=COALESCE(%s, secret), version=version+1, updated_at=now() WHERE id=%s',
                   (values['kind'], values['name'], values['target'], list(values['events']), values['status'], encrypted, channel_id))
    after = db.execute('SELECT * FROM cfg_alert_channels WHERE id=%s', (record_id,)).fetchone()
    audit(db, actor, 'UPDATE' if before else 'CREATE', 'alert channel', record_id,
          _public(before) if before else None, _public(after))
    return _public(after)


def delete_channel(db, actor: str, channel_id: UUID, audit) -> None:
    before = db.execute('DELETE FROM cfg_alert_channels WHERE id=%s RETURNING *', (channel_id,)).fetchone()
    if not before:
        raise HTTPException(404, 'Alert channel not found.')
    audit(db, actor, 'DELETE', 'alert channel', channel_id, _public(before), None)


# ---------- delivery ----------

def _send_email(target: str, title: str, body: str) -> None:
    """1.43.0: the e-mail service set in Platform › Notifications (notify.send_email), else the environment settings."""
    from . import notify
    return notify.send_email(target, title, body)


def _send_email_env(target: str, title: str, body: str) -> None:
    host = os.getenv('COREI_SMTP_HOST')
    if not host:
        raise RuntimeError('E-mail is not configured on the server (COREI_SMTP_HOST).')
    message = EmailMessage()
    message['Subject'] = f'[COREI] {title}'
    message['From'] = os.getenv('COREI_SMTP_FROM', os.getenv('COREI_SMTP_USER', 'corei@localhost'))
    message['To'] = target
    message.set_content(body)
    with smtplib.SMTP(host, int(os.getenv('COREI_SMTP_PORT', '587')), timeout=15) as smtp:
        if os.getenv('COREI_SMTP_STARTTLS', 'true').lower() != 'false':
            smtp.starttls(context=ssl.create_default_context())
        if os.getenv('COREI_SMTP_USER'):
            smtp.login(os.environ['COREI_SMTP_USER'], os.getenv('COREI_SMTP_PASSWORD', ''))
        smtp.send_message(message)


def _post(url: str, payload: bytes, headers: dict[str, str]) -> None:
    request = urllib.request.Request(url, data=payload, headers={'Content-Type': 'application/json', **headers}, method='POST')
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - https enforced on save
        if response.status >= 300:
            raise RuntimeError(f'HTTP {response.status}')


def deliver(channel: dict, severity: str, title: str, body: str) -> None:
    secret = None
    if channel.get('secret') is not None:
        secret = credentials.decrypt(channel['id'], bytes(channel['secret']))['secret']
    if channel['kind'] == 'EMAIL':
        _send_email(channel['target'], title, body)
    elif channel['kind'] == 'TELEGRAM':
        if not secret:   # 1.43.0: an organisation channel without its own bot uses the platform's COREI bot
            from . import notify
            secret = notify._bot()[0]
        text = f"{SEVERITY_MARK.get(severity, '')} COREI · {title}\n\n{body}"
        _post(f'https://api.telegram.org/bot{secret}/sendMessage',
              json.dumps({'chat_id': channel['target'], 'text': text[:4000], 'disable_web_page_preview': True}).encode(), {})
    else:
        payload = json.dumps({'source': 'corei-os-mini', 'severity': severity, 'title': title, 'body': body}).encode()
        headers = {'X-COREI-Signature': 'sha256=' + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()} if secret else {}
        _post(channel['target'], payload, headers)


def send_pending(transaction, limit: int = 20) -> int:
    """Deliver queued alerts. Each is marked before and after so a crash never sends twice
    in a tight loop; failures are retried up to MAX_ATTEMPTS."""
    sent = 0
    with transaction('update') as db:
        rows = db.execute("SELECT o.*, c.kind, c.target, c.secret, c.id AS cid FROM cfg_alert_outbox o JOIN cfg_alert_channels c ON c.id=o.channel_id "
                          "WHERE o.status='PENDING' ORDER BY o.id LIMIT %s FOR UPDATE OF o SKIP LOCKED", (limit,)).fetchall()
        for row in rows:
            channel = {'id': row['cid'], 'kind': row['kind'], 'target': row['target'], 'secret': row['secret']}
            try:
                deliver(channel, row['severity'], row['title'], row['body'])
                db.execute("UPDATE cfg_alert_outbox SET status='SENT', sent_at=now(), attempts=attempts+1 WHERE id=%s", (row['id'],))
                sent += 1
            except Exception as exc:  # noqa: BLE001 - any delivery failure is recorded, never raised
                attempts = row['attempts'] + 1
                db.execute('UPDATE cfg_alert_outbox SET attempts=%s, last_error=%s, status=%s WHERE id=%s',
                           (attempts, str(exc)[:300], 'FAILED' if attempts >= MAX_ATTEMPTS else 'PENDING', row['id']))
    return sent


def daily_checks(transaction) -> int:
    """Queue EXPIRY alerts for accounts and mandates about to expire (once per day each)."""
    with transaction('update') as db:
        days = db.execute("SELECT value FROM cfg_policies WHERE key='expiry_warning_days'").fetchone()
        days = int(days['value']) if days else 7
        rows = db.execute("SELECT code, tenant_id, expires_on, mandate_expires_on FROM cfg_accounts WHERE status='ACTIVE' AND "
                          "(expires_on BETWEEN current_date AND current_date + %s OR mandate_expires_on BETWEEN current_date AND current_date + %s) ORDER BY tenant_id, code",
                          (days, days)).fetchall()
        n = 0
        by_org: dict[str, list] = {}
        for r in rows:   # 1.43.0: one message per organisation, to that organisation only
            by_org.setdefault(str(r['tenant_id'] or HOME), []).append(r)
        for tenant, rs in by_org.items():
            if db.execute("SELECT 1 FROM cfg_alert_outbox WHERE event='EXPIRY' AND tenant_id=%s AND created_at > now() - interval '20 hours'", (tenant,)).fetchone():
                continue
            body = '\n'.join(f"{r['code']}: account expires {r['expires_on'] or '—'}, mandate expires {r['mandate_expires_on'] or '—'}" for r in rs)
            n += enqueue(db, 'EXPIRY', 'WARNING', f'{len(rs)} account(s) expiring within {days} days', body, tenant_id=tenant)
        return n


heartbeat: dict[str, float | None] = {'at': None, 'failed_at': None}
DEADMAN_SECONDS = 300


def deadman(ok: bool) -> None:
    """S-8.4 external dead-man check: ping COREI_DEADMAN_URL (e.g. a healthchecks.io check) while the alert loop runs;
    /fail when a cycle failed. If COREI stops, the pings stop and the outside service raises the alarm."""
    url = os.getenv('COREI_DEADMAN_URL', '').strip()
    if not url:
        return
    try:
        _post(url if ok else url.rstrip('/') + '/fail', b'', {})
    except Exception:  # noqa: BLE001 - a missed ping is what the outside service watches for
        log.warning('Dead-man ping failed', exc_info=True)


def escalate(db) -> int:
    """S-8.4: a CRITICAL alert that could not be delivered (all retries failed) goes once to every active channel."""
    rows = db.execute("SELECT o.id, o.event, o.title, o.body, o.last_error, o.tenant_id, c.name AS channel FROM cfg_alert_outbox o "
                      "LEFT JOIN cfg_alert_channels c ON c.id=o.channel_id WHERE o.severity='CRITICAL' AND o.status='FAILED' "
                      "AND o.escalated_at IS NULL AND o.event <> 'ESCALATION' FOR UPDATE OF o SKIP LOCKED").fetchall()
    queued = 0
    for r in rows:
        for ch in db.execute("SELECT id FROM cfg_alert_channels WHERE status='ACTIVE' AND tenant_id=%s", (r['tenant_id'],)).fetchall():   # 1.43.0: its organisation's
            db.execute("INSERT INTO cfg_alert_outbox(event, severity, title, body, channel_id, tenant_id) VALUES ('ESCALATION','CRITICAL',%s,%s,%s,%s)",
                       (f"Not delivered: {r['title']}", f"Channel {r['channel'] or '—'} failed ({r['last_error'] or 'no reason'}).\n\n{r['body']}", ch['id'], r['tenant_id']))
            queued += 1
        db.execute('UPDATE cfg_alert_outbox SET escalated_at=now() WHERE id=%s', (r['id'],))
    return queued


async def run_forever(transaction, interval: float = 15.0) -> None:
    loop = asyncio.get_running_loop()
    last_daily, last_ping = 0.0, -DEADMAN_SECONDS
    last_watch, last_catch_up = loop.time() - 300, loop.time() - 3000   # watch at once; catch-up 10 minutes after start, then hourly
    from . import recovery   # 1.46.0: open operating problems (disk, archive, backups, nightly steps) and the catch-up backup
    while True:
        ok = True
        try:
            await loop.run_in_executor(None, send_pending, transaction)
            from . import notify   # 1.43.0: people's notifications (Telegram connect links, then delivery)
            await loop.run_in_executor(None, notify.cycle, transaction)

            def _escalate() -> int:
                with transaction('update') as db:
                    return escalate(db)
            await loop.run_in_executor(None, _escalate)
            if loop.time() - last_daily > 3600:
                await loop.run_in_executor(None, daily_checks, transaction)
                last_daily = loop.time()
            if loop.time() - last_watch >= 300:
                last_watch = loop.time()
                try:
                    await loop.run_in_executor(None, recovery.watch, transaction)
                except Exception:  # noqa: BLE001 - never stops alert delivery
                    log.warning('Recovery watch failed', exc_info=True)
            if loop.time() - last_catch_up >= 3600:   # not awaited: a dump takes minutes and alerts must keep going
                last_catch_up = loop.time()
                loop.run_in_executor(None, _catch_up)
            heartbeat['at'] = time.time()
        except Exception:  # noqa: BLE001 - the loop must survive a database restart
            ok = False
            heartbeat['failed_at'] = time.time()
            log.warning('Alert delivery cycle failed', exc_info=True)
        if not ok or loop.time() - last_ping >= DEADMAN_SECONDS:
            await loop.run_in_executor(None, deadman, ok)
            last_ping = loop.time()
        await asyncio.sleep(interval)


def _catch_up() -> None:
    from . import recovery
    try:
        done = recovery.catch_up()
        if done.get('ran'):
            log.info('Catch-up backup: %s', done)
    except Exception:  # noqa: BLE001 - tried again next hour
        log.warning('Catch-up backup failed', exc_info=True)


def queue_test(db, channel_id: UUID, actor: str) -> None:
    if not db.execute('SELECT 1 FROM cfg_alert_channels WHERE id=%s', (channel_id,)).fetchone():
        raise HTTPException(404, 'Alert channel not found.')
    db.execute("INSERT INTO cfg_alert_outbox(event, severity, title, body, channel_id) VALUES ('TEST','INFO',%s,%s,%s)",
               ('Test alert', f'Test sent by {actor}. If you can read this, the channel works.', channel_id))


def outbox(db, limit: int = 50) -> list[dict[str, Any]]:
    rows = db.execute('SELECT o.id, o.event, o.severity, o.title, o.created_at, o.status, o.attempts, o.last_error, o.sent_at, o.refs, c.name AS channel '
                      'FROM cfg_alert_outbox o LEFT JOIN cfg_alert_channels c ON c.id=o.channel_id ORDER BY o.id DESC LIMIT %s', (limit,)).fetchall()
    return [dict(r) for r in rows]

