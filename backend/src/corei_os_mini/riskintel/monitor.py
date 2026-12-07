"""The risk monitor (1.28.0, R1/R2/R6/R7/R8/R9): continuous, not only at order time.

Why it exists: limits were checked only when an order was placed, so a book could drift past its daily loss on price
moves with nobody told until the next order. Leading platforms watch utilisation all the time, warn on a ladder
(50/80/95%), project the time to breach, and respond by playbook. This loop does that, plus the operational signals
(UNKNOWN orders, reconciliation breaks, frozen feeds), the behaviour guard, square-off times, the longest holding time,
FLATTEN states, time-based releases, overdue approvals and the daily report.
Purpose: tick() (one pass, one transaction, each stage in a savepoint so one failure never hides the others; cancels and
flattens run after commit), degraded(db) (the gate's check that the monitor is current), health(db), run_forever()
(the API lifespan loop, one holder at a time by lease 'risk-monitor'; COREI_RISK=off turns it off) and main() for the
optional separate service corei-os-mini-risk.
Must never: place an order that adds risk; cancel or resend an UNKNOWN order; loosen a state a person set; use the
machine clock for trading decisions (database time is used for the monitor's own schedule, which is operational).
Dependencies: config_store, trading.risk / portfolio / var, riskintel.states / playbooks / timecontrols / settings /
analytics. Consumers: api lifespan, scripts/deploy-workstation (optional unit), trading.risk (degraded), trading_api.
Architectural position: Stage 5, continuous risk.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from psycopg.types.json import Jsonb

from .. import config_store as store
from ..trading import portfolio
from ..trading.common import D, ZERO
from . import playbooks, settings, states

log = logging.getLogger(__name__)
LEASE = 'risk-monitor'
WATCHED = ('MAX_DAILY_LOSS', 'MAX_DRAWDOWN_PCT', 'MAX_GROSS_EXPOSURE', 'MAX_LEVERAGE', 'MAX_OPEN_POSITIONS', 'MAX_TRADES_PER_DAY',
           'MAX_LOSING_STREAK', 'MAX_CONCENTRATION_PCT', 'MAX_MARGIN_PCT', 'MAX_VAR_PCT', 'MAX_ES_PCT', 'MAX_STRESS_LOSS_PCT',
           'MAX_BROKER_EXPOSURE')


def degraded(db) -> tuple[str, str] | None:
    """(state, why) when the monitor is required and behind; None when current, off by setting, or never started
    (a fresh install shows 'never run' in Risk › Health instead of blocking every order)."""
    cfg = settings.get(db)
    if not cfg['monitor_required']:
        return None
    row = db.execute("SELECT EXTRACT(EPOCH FROM now() - max(at))::int AS age FROM risk_monitor_runs WHERE errors = '[]'::jsonb").fetchone()
    if row is None or row['age'] is None:
        return None
    if row['age'] > int(cfg['degraded_after_seconds']):
        return cfg['degraded_state'], f"the risk monitor last completed {row['age']} s ago (limit {cfg['degraded_after_seconds']} s)"
    return None


def _accounts(db) -> list[tuple[str, str]]:
    rows = db.execute("""SELECT DISTINCT account_id, mode FROM pf_positions WHERE quantity <> 0
                         UNION SELECT DISTINCT account_id, mode FROM oms_orders WHERE created_at > now() - interval '2 days'""").fetchall()
    return [(str(r['account_id']), r['mode']) for r in rows]


def _scopes(db, account_id: str) -> dict:
    b = db.execute('SELECT c.provider_id FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s', (account_id,)).fetchone()
    return {'ACCOUNT': account_id, 'BROKER': str(b['provider_id']) if b and b.get('provider_id') else None}


def measure(db, account_id: str, mode: str, now: datetime, kinds: set[str]) -> dict[str, Decimal]:
    """Current value of each watched measure the account has a limit for (account currency or %)."""
    from ..trading import risk
    out: dict[str, Decimal] = {}
    eq = portfolio.equity(db, account_id, mode)
    equity = D(eq['equity'])
    day_start = portfolio.trading_day_start(db, now)
    if 'MAX_DAILY_LOSS' in kinds:
        out['MAX_DAILY_LOSS'] = max(-portfolio.day_pnl(db, account_id, day_start, mode), ZERO)
    if 'MAX_DRAWDOWN_PCT' in kinds:
        out['MAX_DRAWDOWN_PCT'] = D(eq['drawdown_pct'])
    exp = portfolio.exposure(db, account_id, mode)
    gross = sum((a['gross'] for a in exp['accounts']), ZERO)
    if 'MAX_GROSS_EXPOSURE' in kinds:
        out['MAX_GROSS_EXPOSURE'] = gross
    if 'MAX_LEVERAGE' in kinds and equity > 0:
        out['MAX_LEVERAGE'] = gross / equity
    if 'MAX_CONCENTRATION_PCT' in kinds and gross > 0:
        out['MAX_CONCENTRATION_PCT'] = max((i['gross'] for i in exp['instruments']), default=ZERO) / gross * 100
    if 'MAX_OPEN_POSITIONS' in kinds:
        out['MAX_OPEN_POSITIONS'] = Decimal(len({i['instrument_id'] for i in exp['instruments'] if i['gross']}))
    if 'MAX_TRADES_PER_DAY' in kinds:
        out['MAX_TRADES_PER_DAY'] = Decimal(db.execute("SELECT count(*) AS n FROM oms_orders WHERE account_id=%s AND mode=%s AND created_at >= %s "
                                                       "AND source <> 'FLATTEN'", (account_id, mode, day_start)).fetchone()['n'])
    if 'MAX_LOSING_STREAK' in kinds:
        out['MAX_LOSING_STREAK'] = Decimal(losing_streak(db, account_id, mode, day_start))
    if 'MAX_MARGIN_PCT' in kinds and equity > 0:
        m = risk.margin(db, account_id, None, mode)
        out['MAX_MARGIN_PCT'] = D(m['used']) / equity * 100
    if kinds & {'MAX_VAR_PCT', 'MAX_ES_PCT'} and equity > 0:
        from ..trading import var
        v = var.account_var(db, account_id, mode=mode)
        if not v.get('error'):
            out['MAX_VAR_PCT'] = D(v['var']) / equity * 100
            out['MAX_ES_PCT'] = D(v['es']) / equity * 100
    if 'MAX_STRESS_LOSS_PCT' in kinds and equity > 0:
        from ..trading import var
        worst = ZERO
        for s in var.stress(db, account_id)['scenarios']:
            for a in s['by_account']:
                worst = max(worst, -D(a['pnl']))
        out['MAX_STRESS_LOSS_PCT'] = worst / equity * 100
    if 'MAX_BROKER_EXPOSURE' in kinds:
        from ..trading.risk import _broker_gross
        bg = _broker_gross(db, account_id, mode, eq['currency'])
        if bg is not None:
            out['MAX_BROKER_EXPOSURE'] = bg
    return out


def losing_streak(db, account_id: str, mode: str, since: datetime) -> int:
    n = 0
    for f in db.execute('SELECT realised_pnl FROM oms_fills WHERE account_id=%s AND mode=%s AND at >= %s AND realised_pnl <> 0 ORDER BY at DESC LIMIT 50',
                        (account_id, mode, since)).fetchall():
        if D(f['realised_pnl']) >= 0:
            break
        n += 1
    return n


def _utilisation(db, now: datetime, deferred: list) -> int:
    from ..trading import risk
    events = 0
    day = portfolio.trading_day_start(db, now).date().isoformat()
    seen = set()
    for account_id, mode in _accounts(db):
        lim = {k: v for k, v in risk.applicable(db, _scopes(db, account_id)).items() if k in WATCHED}
        if not lim:
            continue
        values = measure(db, account_id, mode, now, set(lim))
        for kind, value in values.items():
            row = lim[kind]
            threshold = D(row['value'])
            if threshold <= 0:
                continue
            pct = (value / threshold * 100).quantize(Decimal('0.01'))
            ladder = sorted(int(x) for x in (row.get('warn_levels') or [50, 80, 95]))
            level = 100 if pct >= 100 else max((w for w in ladder if pct >= w), default=0)
            prev = db.execute('SELECT * FROM risk_utilisation WHERE scope=%s AND target_id=%s AND mode=%s AND kind=%s',
                              ('ACCOUNT', account_id, mode, kind)).fetchone()
            projection = None
            if prev and value > D(prev['value']):
                dt = (now - prev['at']).total_seconds() / 60
                if dt > 0:
                    speed = (value - D(prev['value'])) / Decimal(str(dt))
                    if speed > 0 and value < threshold:
                        projection = int((threshold - value) / speed)
            db.execute("""INSERT INTO risk_utilisation(scope, target_id, mode, kind, value, threshold, pct, level, limit_id, projection_minutes, at)
                          VALUES ('ACCOUNT', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                          ON CONFLICT (scope, target_id, mode, kind) DO UPDATE SET value=EXCLUDED.value, threshold=EXCLUDED.threshold,
                            pct=EXCLUDED.pct, level=EXCLUDED.level, limit_id=EXCLUDED.limit_id, projection_minutes=EXCLUDED.projection_minutes,
                            at=EXCLUDED.at""",
                       (account_id, mode, kind, value, threshold, pct, level, row['id'], projection, now))
            seen.add((account_id, mode, kind))
            if level > (prev['level'] if prev else 0) and level > 0:
                event = 'BREACH' if level >= 100 else 'WARNING'
                msg = f"{risk.PLAIN.get(kind, kind)} at {pct.normalize()}% of its limit ({value.quantize(Decimal('0.01')).normalize()} of {threshold.normalize()})"
                db.execute('INSERT INTO risk_events(id, kind, level, scope, target_id, limit_kind, value, threshold, pct, message, data) '
                           "VALUES (%s,%s,%s,'ACCOUNT',%s,%s,%s,%s,%s,%s,%s)",
                           (uuid4(), event, 'CRITICAL' if level >= 100 else ('WARN' if level >= 80 else 'INFO'), account_id, kind, value, threshold,
                            pct, msg, Jsonb({'mode': mode, 'level': level, 'projection_minutes': projection})))
                events += 1
                ctx = {'event': event, 'kind': kind, 'level': level, 'mode': mode, 'message': msg}
                for pb in playbooks.match(db, event, kind, level, 'ACCOUNT'):
                    playbooks.run(db, pb, f'{event}:{kind}:ACCOUNT:{account_id}:{mode}:{level}:{day}:{pb["code"]}', 'ACCOUNT', account_id, ctx, deferred)
    for r in db.execute("SELECT scope, target_id, mode, kind FROM risk_utilisation WHERE scope='ACCOUNT'").fetchall():
        if (str(r['target_id']), r['mode'], r['kind']) not in seen:   # limit removed or account idle: drop the row
            db.execute('DELETE FROM risk_utilisation WHERE scope=%s AND target_id=%s AND mode=%s AND kind=%s',
                       (r['scope'], r['target_id'], r['mode'], r['kind']))
    return events


def signals(db) -> dict[str, dict[str, str]]:
    """{signal: {account_id: detail}} for the operational signals present now."""
    out: dict[str, dict[str, str]] = {'UNKNOWN_ORDER': {}, 'RECON_BREAK': {}, 'FEED_FROZEN': {}}
    for r in db.execute("SELECT account_id, count(*) AS n FROM oms_orders WHERE state='UNKNOWN' GROUP BY account_id").fetchall():
        out['UNKNOWN_ORDER'][str(r['account_id'])] = f"{r['n']} order(s) with an unknown outcome at the broker"
    for r in db.execute("SELECT account_id, count(*) AS n FROM pt_breaks WHERE state='OPEN' GROUP BY account_id").fetchall():
        out['RECON_BREAK'][str(r['account_id'])] = f"{r['n']} open reconciliation break(s)"
    for r in db.execute("""SELECT p.account_id, string_agg(DISTINCT i.symbol, ', ') AS s FROM pf_positions p JOIN md_feed_state f ON f.instrument_id=p.instrument_id
                           JOIN cfg_instruments i ON i.id=p.instrument_id WHERE p.quantity <> 0 AND f.frozen GROUP BY p.account_id""").fetchall():
        out['FEED_FROZEN'][str(r['account_id'])] = f"no healthy price for {r['s']}"
    return out


def _signals(db, now: datetime, deferred: list) -> int:
    cfg = settings.get(db)
    day = portfolio.trading_day_start(db, now).date().isoformat()
    present = signals(db)
    n = 0
    for name, accounts in present.items():
        target = (cfg['ops_signals'] or {}).get(name, 'NONE')
        for account_id, detail in accounts.items():
            own = db.execute("SELECT * FROM risk_states WHERE scope='ACCOUNT' AND target_id=%s", (account_id,)).fetchone()
            if target != 'NONE' and (not own or states.RANK[own['state']] < states.RANK[target]):
                states.set_state(db, 'risk-engine', states.StateIn(scope='ACCOUNT', target_id=account_id, state=target, cancel_working='NONE',
                                                                   reason=f'{name}: {detail}'), trigger=f'SIGNAL:{name}')
                n += 1
            ctx = {'event': 'SIGNAL', 'kind': name, 'message': f'{name}: {detail}'}
            for pb in playbooks.match(db, 'SIGNAL', name, None, 'ACCOUNT'):
                playbooks.run(db, pb, f'SIGNAL:{name}:{account_id}:{day}:{pb["code"]}', 'ACCOUNT', account_id, ctx, deferred)
    for r in db.execute("SELECT * FROM risk_states WHERE trigger LIKE 'SIGNAL:%%'").fetchall():   # the signal cleared: release
        name = r['trigger'].split(':', 1)[1]
        if str(r['target_id']) not in present.get(name, {}):
            db.execute('DELETE FROM risk_states WHERE id=%s', (r['id'],))
            store.audit(db, 'risk-engine', 'RELEASE_RISK_STATE', 'risk_state', r['id'], dict(r), None, f'{name} cleared')
            db.execute("INSERT INTO risk_events(id, kind, level, scope, target_id, message) VALUES (%s,'STATE','INFO',%s,%s,%s)",
                       (uuid4(), r['scope'], r['target_id'], f'{name} cleared: back to ACTIVE'))
            n += 1
    return n


def _behaviour(db, now: datetime, deferred: list) -> int:
    cfg = settings.get(db)
    b = cfg['behaviour']
    if not (b.get('on') or cfg['mode'] == 'RETAIL'):   # owner default: on for Retail
        return 0
    n = 0
    day_start = portfolio.trading_day_start(db, now)
    rows = db.execute("SELECT account_id, mode, count(*) AS n FROM oms_orders WHERE source='MANUAL' AND created_at > %s GROUP BY account_id, mode",
                      (now - timedelta(hours=1),)).fetchall()
    hot = {(str(r['account_id']), r['mode']): f"{r['n']} manual orders in the last hour (guard {b['trades_per_hour']})"
           for r in rows if int(r['n']) > int(b['trades_per_hour'])}
    for account_id, mode in _accounts(db):
        s = losing_streak(db, account_id, mode, day_start)
        if s >= int(b['losing_streak']):
            hot.setdefault((account_id, mode), f'{s} losing closes in a row today (guard {b["losing_streak"]})')
    for (account_id, mode), why in hot.items():
        db.execute("INSERT INTO risk_events(id, kind, level, scope, target_id, message, data) SELECT %s,'BEHAVIOUR','WARN','ACCOUNT',%s,%s,%s "
                   "WHERE NOT EXISTS (SELECT 1 FROM risk_events WHERE kind='BEHAVIOUR' AND target_id=%s AND message=%s AND at > now() - interval '1 hour')",
                   (uuid4(), account_id, why, Jsonb({'mode': mode}), account_id, why))
        ctx = {'event': 'BEHAVIOUR', 'message': why, 'mode': mode}
        for pb in playbooks.match(db, 'BEHAVIOUR', None, None, 'ACCOUNT'):
            playbooks.run(db, pb, f'BEHAVIOUR:{account_id}:{mode}:{now:%Y%m%d%H}:{pb["code"]}', 'ACCOUNT', account_id, ctx, deferred)
        n += 1
    return n


def _square_off(db, now: datetime, last: datetime | None, deferred: list) -> int:
    from . import timecontrols
    n = 0
    for sq in timecontrols.due_square_offs(db, now, last):
        scope, tid = sq.get('scope', 'FIRM'), sq.get('target_id')
        ctx = {'event': 'SQUARE_OFF', 'message': f"square-off at {sq['time']} ({scope.lower()})"}
        for pb in playbooks.match(db, 'SQUARE_OFF', None, None, scope):
            playbooks.run(db, pb, f'SQUARE_OFF:{scope}:{tid}:{now:%Y%m%d}:{pb["code"]}', scope, tid, ctx, deferred)
        n += 1
    return n


def _holding(db, now: datetime, deferred: list) -> int:
    from ..trading import risk
    n = 0
    for p in db.execute('SELECT p.*, i.symbol FROM pf_positions p JOIN cfg_instruments i ON i.id=p.instrument_id WHERE p.quantity <> 0').fetchall():
        lim = risk.applicable(db, {**_scopes(db, str(p['account_id'])), 'INSTRUMENT': str(p['instrument_id']),
                                   'DEPLOYMENT': str(p['deployment_id']) if p['deployment_id'] else None}).get('MAX_HOLDING_MINUTES')
        if not lim or not p['opened_at']:
            continue
        held = int((now - p['opened_at']).total_seconds() // 60)
        if held <= int(D(lim['value'])):
            continue
        ctx = {'event': 'MAX_HOLDING', 'message': f"{p['symbol']} held {held} min (limit {D(lim['value']).normalize()})"}
        for pb in playbooks.match(db, 'MAX_HOLDING', None, None, 'POSITION'):
            playbooks.run(db, pb, f'MAX_HOLDING:{p["id"]}:{p["opened_at"]:%Y%m%d%H%M}:{pb["code"]}', 'POSITION', p['id'], ctx, deferred)
        n += 1
    return n


def _flatten_states(db, deferred: list) -> int:
    from . import scope as sc
    n = 0
    for r in db.execute("SELECT * FROM risk_states WHERE state='FLATTEN'").fetchall():
        if sc.positions(db, r['scope'], r['target_id']):
            deferred.append({'op': 'CANCEL', 'scope': r['scope'], 'target_id': r['target_id'], 'adding_only': False, 'reason': f"FLATTEN: {r['reason']}"})
            deferred.append({'op': 'FLATTEN', 'scope': r['scope'], 'target_id': r['target_id'], 'key': f"state:{r['id']}:{r['version']}",
                             'reason': f"FLATTEN: {r['reason']}"})
        else:   # nothing left open: the scope stays HALTED until a person releases it
            after = db.execute("UPDATE risk_states SET state='HALTED', version=version+1 WHERE id=%s RETURNING *", (r['id'],)).fetchone()
            store.audit(db, 'risk-engine', 'SET_RISK_STATE', 'risk_state', r['id'], dict(r), dict(after), 'Flattened: now HALTED')
            db.execute("INSERT INTO risk_events(id, kind, level, scope, target_id, message) VALUES (%s,'STATE','WARN',%s,%s,%s)",
                       (uuid4(), r['scope'], r['target_id'], f"{r['scope'].lower()} flattened; now HALTED"))
        n += 1
    return n


def _report(db, now: datetime) -> int:
    from . import analytics
    cfg = settings.get(db)
    local = now.astimezone()
    hh, mm = (int(x) for x in cfg['report_time'].split(':'))
    if (local.hour, local.minute) < (hh, mm):
        return 0
    day = portfolio.trading_day_start(db, now).date()
    if db.execute("SELECT 1 FROM risk_reports WHERE kind='DAILY' AND trading_day=%s", (day,)).fetchone():
        return 0
    analytics.save_report(db, 'risk-engine', 'DAILY', now)
    return 1


STAGES = ('auto_release', 'utilisation', 'signals', 'behaviour', 'square_off', 'holding', 'flatten_states', 'approvals', 'report')


def tick(holder: str = 'risk-engine') -> dict:
    t0 = time.monotonic()
    deferred: list = []
    errors: list = []
    counts: dict = {}
    with store.transaction('write') as db:
        now = db.execute('SELECT now() AS n').fetchone()['n']
        last = db.execute('SELECT max(at) AS t FROM risk_monitor_runs').fetchone()['t']
        playbooks.seed(db)
        for stage in STAGES:
            try:
                with db.transaction():
                    if stage == 'auto_release':
                        counts[stage] = len(states.auto_release(db, now))
                    elif stage == 'utilisation':
                        counts[stage] = _utilisation(db, now, deferred)
                    elif stage == 'signals':
                        counts[stage] = _signals(db, now, deferred)
                    elif stage == 'behaviour':
                        counts[stage] = _behaviour(db, now, deferred)
                    elif stage == 'square_off':
                        counts[stage] = _square_off(db, now, last, deferred)
                    elif stage == 'holding':
                        counts[stage] = _holding(db, now, deferred)
                    elif stage == 'flatten_states':
                        counts[stage] = _flatten_states(db, deferred)
                    elif stage == 'approvals':
                        counts[stage] = playbooks.escalate(db)
                    elif stage == 'report':
                        counts[stage] = _report(db, now)
            except Exception as exc:  # noqa: BLE001 - one stage failing is recorded and the others still run
                log.exception('risk monitor stage %s failed', stage)
                errors.append({'stage': stage, 'error': f'{type(exc).__name__}: {str(exc)[:200]}'})
        accounts = len({a for a, _ in _accounts(db)})
        db.execute('INSERT INTO risk_monitor_runs(id, holder, ms, accounts, events, errors) VALUES (%s,%s,%s,%s,%s,%s)',
                   (uuid4(), holder, int((time.monotonic() - t0) * 1000), accounts, sum(counts.values()), Jsonb(errors)))
        db.execute("DELETE FROM risk_monitor_runs WHERE at < now() - interval '3 days'")
    actions = playbooks.execute_deferred(deferred) if deferred else []
    return {'counts': counts, 'errors': errors, 'actions': actions, 'ms': int((time.monotonic() - t0) * 1000)}


def health(db) -> dict:
    cfg = settings.get(db)
    last = db.execute('SELECT * FROM risk_monitor_runs ORDER BY at DESC LIMIT 1').fetchone()
    ok = db.execute("SELECT max(at) AS t, EXTRACT(EPOCH FROM now() - max(at))::int AS age FROM risk_monitor_runs WHERE errors='[]'::jsonb").fetchone()
    lease = db.execute('SELECT holder, renewed_at, expires_at FROM md_leases WHERE name=%s', (LEASE,)).fetchone()
    recent = db.execute("SELECT count(*) AS n, avg(ms)::int AS ms, count(*) FILTER (WHERE errors <> '[]'::jsonb) AS failed "
                        "FROM risk_monitor_runs WHERE at > now() - interval '1 hour'").fetchone()
    deg = degraded(db)
    return {'last_run': store.clean(last) if last else None, 'last_ok_at': ok['t'], 'age_seconds': ok['age'], 'lease': store.clean(lease) if lease else None,
            'hour': dict(recent), 'degraded': {'state': deg[0], 'why': deg[1]} if deg else None,
            'status': 'NEVER_RUN' if not last else ('DEGRADED' if deg else ('ERRORS' if last['errors'] else 'OK')),
            'settings': {k: cfg[k] for k in ('monitor_seconds', 'monitor_required', 'degraded_after_seconds', 'degraded_state')},
            'signals': {k: len(v) for k, v in signals(db).items()}, 'in_api': os.getenv('COREI_RISK', 'on') != 'off'}


def _lease(me: str, interval: int) -> bool:
    from ..md import lease
    return lease.acquire(LEASE, me, max(15, int(interval) * 3))


async def run_forever() -> None:
    import asyncio
    import socket
    await asyncio.sleep(10)
    me = f'{socket.gethostname()}:{os.getpid()}'
    while True:
        interval = 5
        try:
            interval = int((await asyncio.to_thread(_interval)))
            if await asyncio.to_thread(_lease, me, interval):
                await asyncio.to_thread(tick, me)
        except Exception:  # noqa: BLE001 - keep the loop alive (database restarting, …)
            log.exception('Risk monitor cycle failed')
        await asyncio.sleep(interval)


def _interval() -> int:
    with store.transaction('read') as db:
        return int(settings.get(db)['monitor_seconds'])


def main() -> None:   # the optional separate service corei-os-mini-risk (python -m corei_os_mini.riskintel.monitor)
    import asyncio
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_forever())


if __name__ == '__main__':
    main()
