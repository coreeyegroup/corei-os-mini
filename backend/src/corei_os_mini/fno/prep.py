"""F&O daily preparation and broker status — release 0.94.0.

Why it exists: an options desk needs, every trading day, a valid broker login, today's contract master (lot size, freeze
quantity, listed expiries) and the year's exchange holidays. Until now each was a manual step the operator could forget,
and an expired login only showed as failed reads.
Purpose: `status()` — each Upstox account's login (valid until, minutes left, VALID / EXPIRING / EXPIRED / NONE), today's
preparation, the contract master's age per underlying and the next exchange holidays; `run(account_id, actor)` — sync the
contracts of every underlying the account reads and import the year's holidays (Upstox market-holidays API); `due_today()`
— what the reader thread should run now (after 08:45 IST on a weekday, the login valid, not yet done today, a failed step
retried at most every 15 minutes).
Must never: log in for the operator (the daily 2FA is the account holder's: SEBI retail algo framework), store or show a
token, place or change an order, or hide a failed step (the error is kept and shown).
Dependencies: config_store, fno.rules.sync_contracts, intel.workspace.import_upstox_holidays, fno.calendar.
Consumers: oc_api (/api/oc/broker, /api/oc/prep/run), fno.scheduler.Reader (daily run), the Options desk's broker panel.
Architectural position: operational job over the broker adapters; its state is fno_prep_runs, its audit the callee's.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time as dtime, timedelta, timezone

from .. import config_store as store
from . import calendar as fcal

log = logging.getLogger(__name__)
PREP_AFTER = dtime(8, 45)          # IST: after the broker publishes the day's contract master
RETRY = timedelta(minutes=15)
EXPIRING = timedelta(hours=1)


def _ist(now: datetime) -> datetime:
    return now.astimezone(fcal.IST)


def login_state(expires_at: datetime | None, now: datetime) -> dict:
    if not expires_at:
        return {'status': 'NONE', 'expires_at': None, 'minutes_left': None}
    left = (expires_at - now).total_seconds() / 60
    return {'status': 'EXPIRED' if left <= 0 else 'EXPIRING' if left <= EXPIRING.total_seconds() / 60 else 'VALID',
            'expires_at': expires_at, 'minutes_left': max(0, int(left))}


def _accounts(db) -> list[dict]:
    """Upstox accounts (official host), with their login expiry and the underlyings their scheduled reads use."""
    rs = db.execute("""SELECT a.id, a.code, c.settings->>'api_base_url' AS api_base, t.expires_at,
                              COALESCE(array_agg(DISTINCT w.underlying) FILTER (WHERE w.underlying IS NOT NULL), '{}') AS underlyings
                       FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                       LEFT JOIN cfg_session_tokens t ON t.account_id=a.id
                       LEFT JOIN oc_watch w ON w.account_id=a.id AND w.enabled
                       GROUP BY a.id, a.code, c.settings, t.expires_at ORDER BY a.code""").fetchall()
    from .providers import code_for
    # 1.3.0: also every index an Options desk trades (saved or staged config, its expiry choices included), so SENSEX or
    # BANKNIFTY expiries come from the broker's contract list even before a scheduled read exists for them
    desk = set()
    for r in db.execute("""SELECT config, staged FROM ws_workspaces WHERE template='OPTIONS'""").fetchall():
        for c in (r['config'], r['staged']):
            o = ((c or {}).get('processing') or {}).get('options') or {}
            desk |= {str(u) for u in (o.get('underlyings') or [])} | {str(u) for u in (o.get('expiry_overrides') or {})}
    out = []
    for r in rs:
        if code_for(r['api_base']) == 'UPSTOX':
            a = dict(r)
            a['underlyings'] = sorted(set(a['underlyings']) | desk)
            out.append(a)
    return out


def status(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    day = _ist(now).date()
    with store.transaction('read') as db:
        accts = _accounts(db)
        runs = {(str(r['account_id']), r['step']): dict(r) for r in db.execute('SELECT * FROM fno_prep_runs WHERE day=%s', (day,)).fetchall()}
        synced = {r['underlying']: r for r in db.execute("""SELECT underlying, max(synced_at) AS synced_at, max(seen_on) AS seen_on, count(*) AS contracts
                                                              FROM fno_contracts GROUP BY underlying""").fetchall()}
        hol = {ex: sorted(fcal.holidays(db, ex, day, day + timedelta(days=366))) for ex in ('NSE', 'BSE')}
        imported = {ex: len(fcal.holidays(db, ex, day, day + timedelta(days=366), fixed=False)) for ex in ('NSE', 'BSE')}
    out = []
    for a in accts:
        k = str(a['id'])
        out.append({'account_id': k, 'code': a['code'], 'login': login_state(a['expires_at'], now), 'underlyings': list(a['underlyings']),
                    'prep': {s.lower(): _run(runs.get((k, s))) for s in ('CONTRACTS', 'HOLIDAYS')}})
    return {'day': day, 'now_ist': _ist(now).strftime('%H:%M'), 'prep_after': PREP_AFTER.strftime('%H:%M'), 'accounts': out,
            'contracts': {u: {'synced_at': r['synced_at'], 'seen_on': r['seen_on'], 'contracts': r['contracts'], 'today': r['seen_on'] == day}
                          for u, r in synced.items()},
            'holidays': {ex: {'next': [d.isoformat() for d in ds[:3]], 'known_ahead': len(ds), 'imported_ahead': imported[ex]} for ex, ds in hol.items()}}


def _run(r: dict | None) -> dict | None:
    return None if not r else {'ok': r['ok'], 'at': r['at'], 'attempts': r['attempts'], 'detail': r['detail'], 'actor': r['actor']}


def _record(db, day: date, account_id, step: str, ok: bool, detail: dict, actor: str, now: datetime) -> None:
    db.execute("""INSERT INTO fno_prep_runs(day, account_id, step, ok, detail, attempts, at, actor) VALUES (%s,%s,%s,%s,%s,1,%s,%s)
                  ON CONFLICT (day, account_id, step) DO UPDATE SET ok=EXCLUDED.ok, detail=EXCLUDED.detail, at=EXCLUDED.at,
                      actor=EXCLUDED.actor, attempts=fno_prep_runs.attempts+1""",
               (day, str(account_id), step, ok, store.Jsonb(detail), now, actor))


def run(account_id, actor: str, now: datetime | None = None, steps=('CONTRACTS', 'HOLIDAYS'), sync=None, holidays=None) -> dict:
    """Sync each underlying's contracts and import the holidays for one account; each step's outcome is kept.
    `sync(actor, account_id, underlying)` and `holidays(actor, account_id)` are injectable for tests."""
    from . import rules
    from ..intel import workspace
    sync = sync or rules.sync_contracts
    holidays = holidays or (lambda actor, acc: workspace.import_upstox_holidays(actor, acc))
    now = now or datetime.now(timezone.utc)
    day = _ist(now).date()
    with store.transaction('read') as db:
        acc = next((a for a in _accounts(db) if str(a['id']) == str(account_id)), None)
    if not acc:
        return {'error': 'Not an Upstox account.'}
    out = {}
    if 'CONTRACTS' in steps:
        per, ok = {}, True
        for u in sorted(set(acc['underlyings']) or {'NIFTY'}):
            try:
                per[u] = sync(actor, acc['id'], u)
            except Exception as e:  # noqa: BLE001 - one underlying's failure is kept, the others still run
                ok, per[u] = False, {'error': str(getattr(e, 'detail', e))[:300]}
        with store.transaction() as db:
            _record(db, day, acc['id'], 'CONTRACTS', ok, per, actor, now)
        out['contracts'] = {'ok': ok, 'detail': per}
    if 'HOLIDAYS' in steps:
        try:
            d, ok = holidays(actor, acc['id']), True
        except Exception as e:  # noqa: BLE001
            d, ok = {'error': str(getattr(e, 'detail', e))[:300]}, False
        with store.transaction() as db:
            _record(db, day, acc['id'], 'HOLIDAYS', ok, {k: v for k, v in d.items() if k != 'not_stored'} | {'not_stored': len(d.get('not_stored') or [])}, actor, now)
        out['holidays'] = {'ok': ok, 'detail': d}
    return out


def due_today(now: datetime) -> list[tuple[str, tuple]]:
    """(account_id, steps) the reader should run now: weekday, after 08:45 IST, login valid, step not done today
    (a failed step again after 15 minutes). Holidays are imported once a week (Monday) or when none are known ahead."""
    ist = _ist(now)
    if ist.weekday() >= 5 or ist.time() < PREP_AFTER:
        return []
    day = ist.date()
    with store.transaction('read') as db:
        accts = _accounts(db)
        runs = {(str(r['account_id']), r['step']): r for r in db.execute('SELECT * FROM fno_prep_runs WHERE day=%s', (day,)).fetchall()}
        none_ahead = not fcal.holidays(db, 'NSE', day, day + timedelta(days=366), fixed=False)
    out = []
    for a in accts:
        if not a['underlyings'] or login_state(a['expires_at'], now)['status'] in ('NONE', 'EXPIRED'):
            continue
        k, steps = str(a['id']), []
        for step in ('CONTRACTS', 'HOLIDAYS'):
            if step == 'HOLIDAYS' and not (ist.weekday() == 0 or none_ahead):
                continue
            r = runs.get((k, step))
            if r is None or (not r['ok'] and now - r['at'] >= RETRY):
                steps.append(step)
        if steps:
            out.append((k, tuple(steps)))
    return out


def run_due(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    done = []
    for acc, steps in due_today(now):
        try:
            done.append({'account_id': acc, **run(acc, 'scheduler', now, steps)})
        except Exception:  # noqa: BLE001 - the reader keeps reading chains
            log.exception('F&O daily preparation failed')
    return done
