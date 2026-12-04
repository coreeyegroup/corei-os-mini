"""Scheduled option-chain reads (release 0.91.0): the server reads watched chains during market hours.

Why it exists: intraday history, report cards and Options desks must not depend on a screen being open. Before 0.91 every
open screen read the broker every 30 s and stored each read; ten screens meant ten copies. Now one watch per underlying /
expiry rule / account reads at its own interval and every screen shows the stored read.
Purpose: watches (CRUD with audit), due() (which watches to read now), run_due() (read them), Reader (a daemon thread the
collector starts).
Responsibilities: read only while the exchange's F&O segment is open (holidays from the calendar); resolve the expiry rule
each time (a new week rolls on its own); record the last result and error on the watch; never stop on one failure.
Must never: place orders, run outside market hours, read more often than every 15 s, or hide an error.
Dependencies: fno.chain (read), fno.calendar (expiry, holidays), md.markets (session hours), config_store.
Consumers: md.collector (Reader thread), oc_api (/watches).
Architectural position: Stage 1 collection for derivatives, inside the existing collector process (no new service).
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException

from .. import config_store as store
from ..md import markets
from . import calendar as fcal
from . import chain, rules

log = logging.getLogger(__name__)


def _segment(underlying: str) -> str:
    return 'BSE_FO' if rules.exchange_of(underlying) == 'BSE' else 'NSE_FO'


def is_open(db, underlying: str, now: datetime) -> bool:
    ex = rules.exchange_of(underlying)
    today = now.astimezone(fcal.IST).date()
    return markets.is_open(_segment(underlying), now, fcal.holidays(db, ex, today, today))


def session(db, underlying: str, now: datetime) -> dict:
    """0.98.0: the exchange session of an underlying's F&O segment now — open, and the next open (IST) when closed — from the
    market hours and the holidays, so the desk can say so before any chain is read."""
    seg, ex = _segment(underlying), rules.exchange_of(underlying)
    m = markets.MARKETS[seg]
    today = now.astimezone(fcal.IST).date()
    hol = fcal.holidays(db, ex, today, today + timedelta(days=15))
    if markets.is_open(seg, now, hol):
        close = datetime.combine(today, m.close, fcal.IST)
        return {'segment': seg, 'open': True, 'closes_at': close, 'next_open': None}
    for n in range(0, 15):
        d = today + timedelta(days=n)
        at = datetime.combine(d, m.open, fcal.IST)
        if d.isoweekday() in m.days and d not in hol and at > now:
            return {'segment': seg, 'open': False, 'closes_at': None, 'next_open': at}
    return {'segment': seg, 'open': False, 'closes_at': None, 'next_open': None}


def watches(db) -> list[dict]:
    return [dict(r) for r in db.execute("""SELECT w.*, a.code AS account_code, t.expires_at AS login_expires_at
                                           FROM oc_watch w JOIN cfg_accounts a ON a.id=w.account_id
                                           LEFT JOIN cfg_session_tokens t ON t.account_id=w.account_id
                                           ORDER BY w.underlying, w.expiry_rule""").fetchall()]


def add(actor: str, data: dict) -> dict:
    with store.transaction() as db:
        if not db.execute('SELECT 1 FROM cfg_accounts WHERE id=%s', (str(data['account_id']),)).fetchone():
            raise HTTPException(404, 'Account not found.')
        if db.execute('SELECT 1 FROM oc_watch WHERE underlying=%s AND expiry_rule=%s AND account_id=%s',
                      (data['underlying'], data['expiry_rule'], str(data['account_id']))).fetchone():
            raise HTTPException(409, 'This chain is already watched with this account.')
        row = dict(db.execute("""INSERT INTO oc_watch(id, underlying, expiry_rule, account_id, every_s, enabled, desk_id, created_by)
                                 VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                              (uuid4(), data['underlying'], data['expiry_rule'], str(data['account_id']), data['every_s'], data.get('enabled', True),
                               str(data['desk_id']) if data.get('desk_id') else None, actor)).fetchone())
        store.audit(db, actor, 'OC_WATCH_ADDED', 'oc_watch', row['id'], None, row, 'scheduled chain reads')
    return row


def change(actor: str, watch_id: UUID, data: dict) -> dict:
    with store.transaction() as db:
        before = db.execute('SELECT * FROM oc_watch WHERE id=%s FOR UPDATE', (str(watch_id),)).fetchone()
        if not before:
            raise HTTPException(404, 'Watch not found.')
        if before['version'] != data['version']:
            raise HTTPException(409, 'Someone changed this watch; reload it.')
        row = dict(db.execute("""UPDATE oc_watch SET every_s=%s, enabled=%s, expiry_rule=%s, version=version+1 WHERE id=%s RETURNING *""",
                              (data['every_s'], data['enabled'], data['expiry_rule'], str(watch_id))).fetchone())
        store.audit(db, actor, 'OC_WATCH_CHANGED', 'oc_watch', watch_id, dict(before), row, 'scheduled chain reads')
    return row


def remove(actor: str, watch_id: UUID) -> None:
    with store.transaction() as db:
        before = db.execute('DELETE FROM oc_watch WHERE id=%s RETURNING *', (str(watch_id),)).fetchone()
        if not before:
            raise HTTPException(404, 'Watch not found.')
        store.audit(db, actor, 'OC_WATCH_REMOVED', 'oc_watch', watch_id, dict(before), None, 'scheduled chain reads')


def due(db, now: datetime) -> list[dict]:
    out = []
    for w in watches(db):
        if not w['enabled']:
            continue
        if w['last_run_at'] and (now - w['last_run_at']).total_seconds() < w['every_s']:
            continue
        if not is_open(db, w['underlying'], now):
            continue
        out.append(w)
    return out


def run_one(w: dict, now: datetime, fetch=None) -> dict:
    """Read one watched chain now. The outcome (or the error) is recorded on the watch."""
    with store.transaction('read') as db:
        exp = fcal.resolve(db, w['underlying'], w['expiry_rule'], now.astimezone(fcal.IST).date())
    err, expiry = None, exp.get('expiry')
    try:
        if fetch is None and (not w.get('login_expires_at') or w['login_expires_at'] <= now):   # 0.94.0: no broker call without the day's login (an injected fetch is no broker)
            raise HTTPException(409, f"LOGIN_NEEDED: the {w.get('account_code') or 'broker'} login "
                                     + (f"expired at {w['login_expires_at'].astimezone(fcal.IST):%d %b %H:%M} IST" if w.get('login_expires_at') else 'is missing')
                                     + ': log in (daily 2FA) to resume the reads')
        if not expiry:
            raise HTTPException(409, exp.get('reason') or 'No expiry.')
        chain.read('scheduler', w['underlying'], expiry, w['account_id'], min_age=max(5, w['every_s'] - 5), fetch=fetch, now=now)
    except HTTPException as e:
        err = str(e.detail)[:300]
    except Exception as e:  # noqa: BLE001 - one failed read must not stop the others
        log.exception('Scheduled chain read failed')
        err = f'{type(e).__name__}: {e}'[:300]
    with store.transaction() as db:
        if err is None and expiry:   # 0.95.0: the read's option prices for registered contracts (paper fills, working orders, stops)
            from . import orders
            snap = chain.latest(db, w['underlying'], expiry)
            if snap and snap.get('rows'):
                orders.publish_quotes(db, snap, w['account_id'])
                try:   # 1.0.0: a shadow signal on every read and labels for the ones whose horizon passed (the learning data)
                    with db.transaction():
                        from . import intelligence, signals
                        intelligence.shadow(db, snap, now)
                        signals.label_due(db)
                except Exception:  # noqa: BLE001 - the intelligence must never stop the reads
                    log.exception('Shadow signal or labelling failed')
        db.execute("""UPDATE oc_watch SET last_run_at=%s, runs=runs+1, last_expiry=%s, last_error=%s,
                      last_ok_at=CASE WHEN %s THEN %s ELSE last_ok_at END WHERE id=%s""",
                   (now, expiry, err, err is None, now, str(w['id'])))
    if err is None and expiry:   # 1.1.0: enforced basket exits on the new read (each closes through flatten, outside this transaction)
        try:
            from . import exits
            exits.check_all(w['underlying'], expiry)
        except Exception:  # noqa: BLE001 - an exit failure is logged and retried on the next read; it must not stop the reads
            log.exception('Basket exit check failed')
    return {'id': str(w['id']), 'underlying': w['underlying'], 'expiry': expiry, 'error': err}


def run_due(now: datetime | None = None, fetch=None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    with store.transaction('read') as db:
        ws = due(db, now)
    return [run_one(w, now, fetch) for w in ws]


class Reader(threading.Thread):
    """Daemon thread in the collector: every `interval` seconds, read the watches that are due."""

    def __init__(self, stop: threading.Event, interval: float = 5.0):
        super().__init__(name='oc-reader', daemon=True)
        self.stop, self.interval = stop, interval

    def run(self) -> None:
        last_prep = 0.0
        while not self.stop.is_set():
            try:
                run_due()
            except Exception:  # noqa: BLE001 - the reader survives a database restart
                log.exception('Option-chain reader cycle failed')
            if time.monotonic() - last_prep >= 60:   # 0.94.0: the F&O daily preparation, checked once a minute
                last_prep = time.monotonic()
                try:
                    from . import prep
                    prep.run_due()
                except Exception:  # noqa: BLE001
                    log.exception('F&O daily preparation cycle failed')
            self.stop.wait(self.interval)


def prune(keep_days: int = 30) -> dict:
    """Nightly: empty per-strike rows older than keep_days (metrics, intelligence and plans' reads are kept)."""
    with store.transaction() as db:
        n = chain.prune(db, keep_days)
        if n:
            store.audit(db, 'nightly', 'OC_ROWS_PRUNED', 'oc_snapshots', None, None, {'reads': n, 'keep_days': keep_days}, 'retention')
    return {'pruned_reads': n, 'keep_days': keep_days}


def stale_after(w: dict) -> timedelta:
    return timedelta(seconds=max(60, 3 * w['every_s']))
