"""Recovery chain, nightly steps and open operating problems: what Health shows and what reaches a person (1.46.0).

Why: Health called point-in-time recovery "OK" whenever the archiver counter moved, with no base backup checked and
no restore ever tried (OPS-02); a failed nightly step and a filling disk reached nobody (OPS-03); after an outage the
backups stayed days old until someone noticed (L-06).
Purpose:
  checks     Health rows read from the status file the host tool writes every five minutes
             (scripts/corei_recovery.py -> <COREI_BACKUP_DIR>/recovery/status.json): verified base backups, the
             window a restore can reach, the archive folder, the restore-to-a-time drill (latest attempt and last
             good one), the expiry plan (a report), each volume with bytes and inodes, and every nightly step.
  watch      Open problems kept in ops_conditions by a stable key: told once when one starts, at once when it gets
             worse, again after ops_alert_repeat_hours, once when it is over. Sent as DATA_INTEGRITY alerts.
  catch_up   One database and files backup when the last good one is older than md_backup_late_hours.
Must never: change a PostgreSQL setting, remove an archive file or a backup, or say a restore to a chosen time is
possible from the archiver counter alone. Reads the status file only; a missing or old file is said, never guessed.
Dependencies: config_store, alerts.enqueue, md.jobs (backup, exclusive), md.store (policies).
Consumers: infra.health, alerts.run_forever.
Position: operations; nothing here is used to decide trading.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import config_store as store

log = logging.getLogger('corei.recovery')
STALE_SECONDS = 20 * 60        # the host watch writes every 5 minutes
RETRY_HOURS = 6                # a catch-up that failed or was deferred is not tried again sooner
INSTALL = 'sudo bash scripts/recovery-setup.sh install'
STEP_STATUS = {'OK': 'OK', 'FAILED': 'FAIL', 'NOT_SET_UP': 'UNKNOWN', 'SKIPPED': 'UNKNOWN', 'RUNNING': 'UNKNOWN'}


# ---------- reading ----------

def status_file() -> Path | None:
    target = os.getenv('COREI_BACKUP_DIR', '').strip()
    return Path(target) / 'recovery' / 'status.json' if target else None


def read_status() -> tuple[dict | None, float | None]:
    """The host tool's last report and its age in seconds; (None, None) when there is none or it cannot be read."""
    path = status_file()
    try:
        st = json.loads(path.read_text()) if path else None
        return st, _age(st['generated_at'])
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def archive_mode(db) -> str:
    return db.execute("SELECT current_setting('archive_mode') AS m").fetchone()['m']


def _age(value: Any) -> float:
    at = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return (datetime.now(timezone.utc) - (at if at.tzinfo else at.replace(tzinfo=timezone.utc))).total_seconds()


def _ago(value: Any) -> str:
    seconds = _age(value)
    if seconds < 5400:
        return f'{int(seconds // 60)} min ago'
    return f'{int(seconds // 3600)} h ago' if seconds < 2 * 86400 else f'{int(seconds // 86400)} days ago'


def _gb(n: Any) -> str:
    return f'{(n or 0) / (1 << 30):.1f} GB'


def _usable(b: dict) -> bool:
    return b.get('status') == 'COMPLETE' and (b.get('verified') or {}).get('level') in ('FILES', 'READABLE')


def last_run(db, job: str = 'nightly') -> list[dict]:
    return db.execute('SELECT step, status, error, started_at, finished_at FROM ops_job_runs WHERE run_id = '
                      '(SELECT run_id FROM ops_job_runs WHERE job=%s ORDER BY id DESC LIMIT 1) ORDER BY id', (job,)).fetchall()


# ---------- Health ----------

def checks(add: Callable[..., None], db) -> None:
    st, age = read_status()
    mode = archive_mode(db)
    archiver = db.execute('SELECT archived_count, last_archived_time, failed_count, last_failed_time FROM pg_stat_archiver').fetchone()
    stale = age is not None and age > STALE_SECONDS

    # The archiver only: files are leaving the database's own log folder. This says nothing about a restore.
    if mode == 'on':
        failing = archiver['last_failed_time'] and (not archiver['last_archived_time'] or archiver['last_failed_time'] > archiver['last_archived_time'])
        add('Backups', 'WAL archiving', 'FAIL' if failing else 'OK',
            f"on · {archiver['archived_count']} files stored" + (f", last {_ago(archiver['last_archived_time'])}" if archiver['last_archived_time'] else '')
            + (f" · failing ({archiver['failed_count']} failures): the database's log folder grows until this is fixed" if failing else ''))
    else:
        add('Backups', 'WAL archiving', 'UNKNOWN', 'off')

    if st is None:
        add('Backups', 'Recovery checks', 'WARN' if mode == 'on' else 'UNKNOWN',
            f'Not installed: base backups, the archive folder and restores are not checked. Run {INSTALL}' if status_file()
            else 'Backups are not set up (COREI_BACKUP_DIR)')
        add('Backups', 'Point-in-time recovery', 'WARN',
            f'Archiving is on, but whether a restore to a chosen time would work is not checked. Run {INSTALL}' if mode == 'on'
            else 'Off: a restore returns to the last nightly dump. Turn on with sudo bash scripts/enable-wal-archiving.sh')
        return

    outside = st.get('outside_check') or {}
    add('Backups', 'Recovery checks', 'WARN' if stale else 'OK',
        (f'Last report {_ago(st["generated_at"])}: the 5-minute host check is not running (systemctl status corei-os-mini-recovery-watch.timer); '
         'the rows below are from that report' if stale else f'checked {_ago(st["generated_at"])}')
        + (f" · archive walked {_ago(st['inventory_at'])}" if st.get('inventory_at') else ' · archive not walked yet (runs daily)')
        + (' · outside check ' + ('answering' if outside.get('ok') else 'NOT answering') if outside.get('configured')
           else ' · no outside check: nothing can warn you while PostgreSQL is down (sudo bash scripts/recovery-setup.sh outside-check)'))

    backups, plan, inv = st.get('backups') or [], st.get('plan') or {}, st.get('archive') or {}
    conf = st.get('settings') or {}
    good = [b for b in backups if _usable(b)]
    bad = [b for b in backups if not _usable(b)]
    want = int(conf.get('MIN_BACKUPS', 2))
    if not st.get('inventory_at'):
        add('Backups', 'Base backups', 'UNKNOWN', 'Not walked yet: sudo bash scripts/recovery-setup.sh status')
    else:
        newest = max((b['finished_at'] for b in good), default=None)
        add('Backups', 'Base backups', 'FAIL' if not good else 'WARN' if len(good) < want or _age(newest) > 2 * int(conf.get('BASE_EVERY_DAYS', 7)) * 86400 else 'OK',
            (f"{len(good)} verified (at least {want} wanted) · newest {_ago(newest)} · oldest {_ago(min(b['finished_at'] for b in good))} · {_gb(sum(b.get('bytes') or 0 for b in good))}"
             if good else 'No verified base backup: a restore to a chosen time is not possible. Run sudo bash scripts/recovery-setup.sh base')
            + (f" · {len(bad)} not usable ({', '.join(sorted({b.get('status') or '?' for b in bad}))}), kept for review" if bad else ''))

    problems = {p['key']: p for p in st.get('problems') or []}
    if mode != 'on':
        add('Backups', 'Point-in-time recovery', 'WARN', 'Off: a restore returns to the last nightly dump. Turn on with sudo bash scripts/enable-wal-archiving.sh')
    elif not st.get('inventory_at'):
        add('Backups', 'Point-in-time recovery', 'WARN', 'Archiving is on; the base backups and the archive are not walked yet (sudo bash scripts/recovery-setup.sh status)')
    else:
        broken = [problems[k]['text'] for k in ('base', 'chain', 'files', 'archiver') if k in problems and problems[k]['level'] == 'CRITICAL']
        start, end = plan.get('restorable_from'), plan.get('restorable_to')
        if broken or not start:
            add('Backups', 'Point-in-time recovery', 'FAIL', 'A restore to a chosen time is NOT possible now: ' + ('; '.join(broken) or 'no verified base backup with an unbroken archive after it'))
        else:
            add('Backups', 'Point-in-time recovery', 'WARN' if stale or not plan.get('window_covered') else 'OK',
                f"A restore can reach any moment from {start[:16].replace('T', ' ')} UTC ({int(_age(start) // 86400)} days back) to about {(end or '')[:16].replace('T', ' ')} UTC"
                + (f" · the {plan.get('window_days', conf.get('WINDOW_DAYS', 7))}-day window is not covered yet" if not plan.get('window_covered') else '')
                + (' · from an old report' if stale else ''))

    if inv:
        wrong = (inv.get('damaged_count') or 0) + (inv.get('conflicts_count') or 0)
        gaps = sum(len(t.get('gaps') or []) for t in (inv.get('timelines') or {}).values())
        per_day, days = inv.get('bytes_per_day'), inv.get('days_to_full')
        add('Backups', 'WAL archive folder', 'FAIL' if wrong else 'WARN' if gaps or (days is not None and days < 14) else 'OK',
            f"{_gb(inv.get('bytes'))} in {inv.get('files', 0)} files ({inv.get('compressed', 0)} compressed, {inv.get('plain', 0)} plain)"
            + (f" · grows {_gb(per_day)} a day, about {int(days)} days until the volume is full" if per_day and days is not None else ' · growth not measured yet (needs two daily walks)')
            + (f" · {inv.get('damaged_count', 0)} damaged, {inv.get('conflicts_count', 0)} conflicting" if wrong else '')
            + (f' · {gaps} gap(s)' if gaps else '')
            + (f" · {inv['set_aside_count']} set aside, kept" if inv.get('set_aside_count') else '')
            + (f" · {inv['unchecked']} not checked yet" if inv.get('unchecked') else ''))

    drill = st.get('drill') or {}
    latest, last_good = drill.get('latest'), drill.get('last_good')
    limit = 35
    if not latest:
        add('Backups', 'Restore-to-a-time drill', 'WARN' if mode == 'on' else 'UNKNOWN', 'Never run: sudo bash scripts/recovery-setup.sh drill')
    else:
        good_text = (f"last good {_ago(last_good['at'])}: backup {last_good.get('backup')} restored to {str(last_good.get('reached') or '')[:19]} in {last_good.get('seconds')} s"
                     if last_good else 'no good drill yet')
        if latest.get('ok'):
            old = _age(latest['at']) > limit * 86400
            add('Backups', 'Restore-to-a-time drill', 'WARN' if old else 'OK', good_text + (' — due again (monthly): sudo bash scripts/recovery-setup.sh drill' if old else ''))
        else:
            add('Backups', 'Restore-to-a-time drill', 'WARN', f"Latest attempt {_ago(latest['at'])} FAILED: {latest.get('error') or 'see the drill record'} · {good_text}")

    if plan:
        cut = plan.get('expire_if_unblocked') or plan.get('expire') or {}
        blocked = plan.get('blocked') or []
        add('Backups', 'Expiry plan', 'WARN' if blocked else 'OK',
            f"Report only, nothing is removed · could expire {cut.get('files', 0)} archive files ({_gb(cut.get('bytes'))})"
            + (f" and base backups {', '.join(cut['backups'])}" if cut.get('backups') else '')
            + (' · blocked: ' + '; '.join(blocked[:3]) if blocked else ' · not blocked'))

    warn, crit, floor = float(conf.get('DISK_WARN_PCT', 80)), float(conf.get('DISK_CRITICAL_PCT', 90)), int(conf.get('MIN_FREE_GB', 5)) << 30
    for v in st.get('volumes') or []:
        worst = max(v['used_pct'], v['inodes_used_pct'])
        add('Host', 'Disk · ' + ' + '.join(v['holds']), 'FAIL' if worst >= crit or v['free_bytes'] < floor else 'WARN' if worst >= warn else 'OK',
            f"{_gb(v['free_bytes'])} free of {_gb(v['total_bytes'])} ({v['used_pct']}% used) · inodes {v['inodes_used_pct']}% used · warns at {warn:g}%, critical at {crit:g}%")


def job_checks(add: Callable[..., None], db) -> None:
    """One row per step of the last nightly run: a failed step is visible by name, not hidden in a log."""
    steps = last_run(db)
    if not steps:
        add('Nightly job', 'Nightly run', 'UNKNOWN', 'No run recorded yet (02:30 IST; results are kept from 1.46.0 on)')
        return
    failed = [s['step'] for s in steps if s['status'] == 'FAILED']
    add('Nightly job', 'Nightly run', 'FAIL' if failed else 'WARN' if _age(steps[0]['started_at']) > 30 * 3600 else 'OK',
        f"{_ago(steps[0]['started_at'])} · " + (f"{len(failed)} step(s) failed: {', '.join(failed)}" if failed else f'{len(steps)} steps, none failed'))
    for s in steps:
        add('Nightly job', f"Nightly · {s['step']}", STEP_STATUS[s['status']],
            {'OK': 'done', 'FAILED': 'FAILED', 'NOT_SET_UP': 'not set up', 'SKIPPED': 'skipped', 'RUNNING': 'running, or stopped before it finished'}[s['status']]
            + (f": {s['error']}" if s['error'] else ''))


# ---------- open problems -> alerts ----------

def conditions(db) -> list[dict]:
    """Every operating problem open now, each with a stable key. A step or feature that is not set up is not one."""
    out: list[dict] = []
    add = lambda key, severity, title, detail='': out.append({'key': key, 'severity': severity, 'title': title[:180], 'detail': detail})   # noqa: E731
    st, age = read_status()
    if st is None:
        if status_file() and archive_mode(db) == 'on':
            add('recovery:not-installed', 'WARNING', 'Archiving is on, but nothing checks that a restore would work',
                f'Base backups, the archive folder and restores to a chosen time are not checked on this server. Run {INSTALL}')
    else:
        if age is not None and age > STALE_SECONDS:
            add('recovery:silent', 'WARNING', f'The host recovery checks have not reported for {int(age // 60)} minutes',
                'Disk, archive and base-backup figures in Health are old. On the server: systemctl status corei-os-mini-recovery-watch.timer')
        for p in st.get('problems') or []:
            if p['key'] != 'database':   # this code runs only while the database answers
                add('host:' + p['key'], p['level'] if p['level'] in ('WARNING', 'CRITICAL') else 'WARNING', p['text'])
    for s in last_run(db):
        if s['status'] == 'FAILED':
            add('nightly:' + s['step'], 'CRITICAL', f"Nightly step {s['step']} failed", s['error'] or '')
    if os.getenv('COREI_BACKUP_DIR', '').strip():
        late = float(store.policy(db, 'md_backup_late_hours', 26) or 26)
        good = db.execute("SELECT max(finished_at) AS at FROM md_backups WHERE kind='DATABASE' AND ok").fetchone()['at']
        if good is None or _age(good) > late * 3600:
            add('backup:late', 'WARNING', f'The last good database backup is {int(_age(good) // 3600)} hours old' if good else 'No good database backup exists',
                f'Backups are late after {late:g} hours. A catch-up backup is tried by itself; or run one: Market data › Archive › Run backup now')
    return out


def watch(transaction) -> dict:
    """Compare the open problems with the stored ones; queue an alert only for a change or a due reminder."""
    from .alerts import enqueue
    counts = {'raised': 0, 'reminded': 0, 'cleared': 0, 'open': 0}
    with transaction('update') as db:
        repeat = float(store.policy(db, 'ops_alert_repeat_hours', 24) or 24)
        now_open = {c['key']: c for c in conditions(db)}
        known = {r['key']: r for r in db.execute('SELECT * FROM ops_conditions FOR UPDATE').fetchall()}
        counts['open'] = len(now_open)
        for key, c in now_open.items():
            old = known.get(key)
            new = old is None or old['cleared_at'] is not None
            worse = not new and old['severity'] == 'WARNING' and c['severity'] == 'CRITICAL'
            due = not new and not worse and old['alerted_at'] is not None and _age(old['alerted_at']) > repeat * 3600
            db.execute('INSERT INTO ops_conditions(key, severity, title, detail) VALUES (%s,%s,%s,%s) ON CONFLICT (key) DO UPDATE SET '
                       'severity=EXCLUDED.severity, title=EXCLUDED.title, detail=EXCLUDED.detail, last_at=now(), '
                       'first_at=CASE WHEN ops_conditions.cleared_at IS NULL THEN ops_conditions.first_at ELSE now() END, cleared_at=NULL',
                       (key, c['severity'], c['title'], c['detail']))
            if new or worse or due:
                since = '' if new else f"\nOpen since {old['first_at']:%d %b %H:%M} UTC."
                enqueue(db, 'DATA_INTEGRITY', c['severity'], ('Still open: ' if due else 'Recovery and disk: ') + c['title'], (c['detail'] + since).strip())
                db.execute('UPDATE ops_conditions SET alerted_at=now() WHERE key=%s', (key,))
                counts['reminded' if due else 'raised'] += 1
        for key, old in known.items():
            if key not in now_open and old['cleared_at'] is None:
                db.execute('UPDATE ops_conditions SET cleared_at=now() WHERE key=%s', (key,))
                enqueue(db, 'DATA_INTEGRITY', 'INFO', 'Recovered: ' + old['title'], f"Open from {old['first_at']:%d %b %H:%M} UTC until now.")
                counts['cleared'] += 1
    return counts


# ---------- catch-up backup ----------

def catch_up() -> dict:
    """One backup when the last good one is too old (after an outage, a missed night). Never two at once; never when
    the disk has no room; a failed or deferred try is not repeated for RETRY_HOURS. {'ran': bool, 'why': str}."""
    from .md import jobs
    if not os.getenv('COREI_BACKUP_DIR', '').strip():
        return {'ran': False, 'why': 'Backups are not set up (COREI_BACKUP_DIR)'}
    with store.transaction('read') as db:
        late = float(store.policy(db, 'md_backup_late_hours', 26) or 26)
        good = db.execute("SELECT max(finished_at) AS at FROM md_backups WHERE kind='DATABASE' AND ok").fetchone()['at']
        tried = db.execute("SELECT max(started_at) AS at FROM md_backups WHERE kind='DATABASE' AND NOT COALESCE(ok, false)").fetchone()['at']
    if good is not None and _age(good) <= late * 3600:
        return {'ran': False, 'why': f'The last good backup is {int(_age(good) // 3600)} hours old (late after {late:g})'}
    if tried is not None and _age(tried) < RETRY_HOURS * 3600 and (good is None or tried > good):
        return {'ran': False, 'why': f'The last try {_ago(tried)} did not succeed; not retried for {RETRY_HOURS} hours (Market data › Archive › Run backup now tries at once)'}
    result = jobs.backup()
    status, error = jobs.outcome(result)
    if status != 'OK':
        return {'ran': False, 'why': error or status}
    log.info('catch-up backup done: %s', (result.get('database') or {}).get('path'))
    if os.getenv('COREI_OFFSITE_COMMAND', '').strip():
        jobs._offsite()   # recorded and alerted by itself
    return {'ran': True, 'why': 'The last good backup was too old', 'path': (result.get('database') or {}).get('path')}
