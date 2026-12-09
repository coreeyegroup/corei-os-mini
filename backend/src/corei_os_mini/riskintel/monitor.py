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
    b = db.execute('SELECT c.provider_id, a.tenant_id FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s', (account_id,)).fetchone()
    return {'ACCOUNT': account_id, 'BROKER': str(b['provider_id']) if b and b.get('provider_id') else None,
            'FIRM': str(b['tenant_id']) if b and b.get('tenant_id') else None}   # 1.34.0: the account's organisation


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


def _tenant(db, account_id):
    """1.34.0: the organisation an account belongs to (None when unknown: every organisation's playbooks, as before)."""
    if not account_id:
        return None
    row = db.execute('SELECT tenant_id FROM cfg_accounts WHERE id=%s', (str(account_id),)).fetchone()
    return row['tenant_id'] if row else None


def losing_streak(db, account_id: str, mode: str, since: datetime) -> int:
    n = 0
    for f in db.execute('SELECT realised_pnl FROM oms_fills WHERE account_id=%s AND mode=%s AND at >= %s AND realised_pnl <> 0 ORDER BY at DESC LIMIT 50',
                        (account_id, mode, since)).fetchall():
        if D(f['realised_pnl']) >= 0:
            break
        n += 1
    return n


def _record(db, scope: str, target_id: str, mode: str, kind: str, value: Decimal, row: dict, now: datetime, day: str, deferred: list,
            account_id: str | None = None) -> int:
    """Upsert one utilisation row; on a higher ladder level write the event and run the matching playbooks. → events."""
    from ..trading import risk
    threshold = D(row['value'])
    if threshold <= 0:
        return 0
    pct = (value / threshold * 100).quantize(Decimal('0.01'))
    ladder = sorted(int(D(x)) for x in (row.get('warn_levels') or [50, 80, 95]))
    level = 100 if pct >= 100 else max((w for w in ladder if pct >= w), default=0)
    prev = db.execute('SELECT * FROM risk_utilisation WHERE scope=%s AND target_id=%s AND mode=%s AND kind=%s', (scope, target_id, mode, kind)).fetchone()
    projection = None
    if prev and value > D(prev['value']):
        dt = (now - prev['at']).total_seconds() / 60
        if dt > 0:
            speed = (value - D(prev['value'])) / Decimal(str(dt))
            if speed > 0 and value < threshold:
                minutes = (threshold - value) / speed
                # beyond a week the projection means "not on this pace" (and a crawl would overflow the column: seen live in 1.28.0)
                projection = int(minutes) if minutes <= PROJECTION_MAX else None
    db.execute("""INSERT INTO risk_utilisation(scope, target_id, mode, kind, value, threshold, pct, level, limit_id, projection_minutes, at, account_id)
                  VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                  ON CONFLICT (scope, target_id, mode, kind) DO UPDATE SET value=EXCLUDED.value, threshold=EXCLUDED.threshold,
                    pct=EXCLUDED.pct, level=EXCLUDED.level, limit_id=EXCLUDED.limit_id, projection_minutes=EXCLUDED.projection_minutes,
                    at=EXCLUDED.at, account_id=EXCLUDED.account_id""",
               (scope, target_id, mode, kind, value, threshold, pct, level, row['id'], projection, now, account_id))
    if not (level > (prev['level'] if prev else 0) and level > 0):
        return 0
    event = 'BREACH' if level >= 100 else 'WARNING'
    msg = f"{risk.PLAIN.get(kind, kind)} at {pct.normalize()}% of its limit ({value.quantize(Decimal('0.01')).normalize()} of {threshold.normalize()})" \
        + (f' ({scope.lower()})' if scope != 'ACCOUNT' else '')
    db.execute('INSERT INTO risk_events(id, kind, level, scope, target_id, limit_kind, value, threshold, pct, message, data) '
               'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
               (uuid4(), event, 'CRITICAL' if level >= 100 else ('WARN' if level >= 80 else 'INFO'), scope, target_id, kind, value, threshold,
                pct, msg, Jsonb({'mode': mode, 'level': level, 'projection_minutes': projection, 'account_id': account_id})))
    ctx = {'event': event, 'kind': kind, 'level': level, 'mode': mode, 'message': msg}
    for pb in playbooks.match(db, event, kind, level, scope, _tenant(db, account_id or (target_id if scope == 'ACCOUNT' else None))):
        playbooks.run(db, pb, f'{event}:{kind}:{scope}:{target_id}:{mode}:{level}:{day}:{pb["code"]}', scope, target_id, ctx, deferred)
    return 1


RUN_SCOPES = ('STRATEGY', 'DEPLOYMENT', 'DESK')
PROJECTION_MAX = 7 * 24 * 60   # minutes
SCOPE_KINDS = ('MAX_DAILY_LOSS', 'MAX_GROSS_EXPOSURE', 'MAX_OPEN_POSITIONS', 'MAX_TRADES_PER_DAY', 'MAX_POSITION_QTY')


def _scope_accounts(db, scope: str, target_id: str) -> dict[str, list[str]]:
    """{account_id: [deployment ids]} under a non-account scope (deployment ids only for run scopes)."""
    if scope in RUN_SCOPES:
        sql = {'STRATEGY': 'SELECT id, account_id FROM cfg_deployments WHERE strategy_id=%s',
               'DEPLOYMENT': 'SELECT id, account_id FROM cfg_deployments WHERE id=%s',
               'DESK': 'SELECT d.id, d.account_id FROM ws_runs r JOIN cfg_deployments d ON d.id=r.deployment_id WHERE r.workspace_id=%s'}[scope]
        out: dict[str, list[str]] = {}
        for r in db.execute(sql, (target_id,)).fetchall():
            out.setdefault(str(r['account_id']), []).append(str(r['id']))
        return out
    sql = {'INSTRUMENT': "SELECT DISTINCT account_id FROM pf_positions WHERE instrument_id=%s AND quantity <> 0 UNION "
                         "SELECT DISTINCT account_id FROM oms_orders WHERE instrument_id=%s AND created_at > now() - interval '1 day'",
           'BROKER': 'SELECT a.id AS account_id FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE c.provider_id=%s AND %s IS NOT NULL',
           'USER': "SELECT DISTINCT account_id FROM oms_orders WHERE created_by=(SELECT username FROM cfg_users WHERE id=%s) "
                   "AND created_at > now() - interval '2 days' AND %s IS NOT NULL"}[scope]
    return {str(r['account_id']): [] for r in db.execute(sql, (target_id, target_id)).fetchall()}


def scope_measure(db, scope: str, target_id: str, account_id: str, deps: list[str], mode: str, kind: str, now: datetime) -> Decimal | None:
    """The figure the pre-trade gate compares with this scope's limit for one account (run scopes: their own runs)."""
    from ..trading import governance
    day_start = portfolio.trading_day_start(db, now)
    if kind == 'MAX_DAILY_LOSS':
        if scope in RUN_SCOPES:
            return governance.run_day_loss(db, deps, account_id, day_start)
        return max(-portfolio.day_pnl(db, account_id, day_start, mode), ZERO)
    if kind == 'MAX_POSITION_QTY':
        if scope != 'INSTRUMENT':
            return None
        r = db.execute('SELECT COALESCE(sum(quantity), 0) AS q FROM pf_positions WHERE account_id=%s AND instrument_id=%s AND mode=%s',
                       (account_id, target_id, mode)).fetchone()
        return abs(D(r['q']))
    if scope in RUN_SCOPES and kind in ('MAX_GROSS_EXPOSURE', 'MAX_OPEN_POSITIONS'):
        rows = [p for p in portfolio.positions(db, account_id, mode=mode) if p.get('deployment_id') and str(p['deployment_id']) in deps]
        if kind == 'MAX_OPEN_POSITIONS':
            return Decimal(len({str(p['instrument_id']) for p in rows if D(p['quantity'])}))
        return sum((abs(p['notional_account']) for p in rows if p['notional_account'] is not None), ZERO)
    if scope in RUN_SCOPES and kind == 'MAX_TRADES_PER_DAY':
        return Decimal(db.execute("SELECT count(*) AS n FROM oms_orders WHERE deployment_id = ANY(%s) AND account_id=%s AND mode=%s AND created_at >= %s "
                                  "AND source <> 'FLATTEN'", (deps, account_id, mode, day_start)).fetchone()['n'])
    v = measure(db, account_id, mode, now, {kind})
    return v.get(kind)


def _utilisation(db, now: datetime, deferred: list) -> int:
    from ..trading import risk
    events = 0
    day = portfolio.trading_day_start(db, now).date().isoformat()
    seen = set()
    active = _accounts(db)
    for account_id, mode in active:
        lim = {k: v for k, v in risk.applicable(db, _scopes(db, account_id)).items() if k in WATCHED}
        if not lim:
            continue
        for kind, value in measure(db, account_id, mode, now, set(lim)).items():
            events += _record(db, 'ACCOUNT', account_id, mode, kind, value, lim[kind], now, day, deferred)
            seen.add(('ACCOUNT', account_id, mode, kind))
    # 1.29.0 (RI-17): limits set on a strategy, run, desk, instrument, broker or user — the worst account under each.
    modes = {}
    for a, m in active:
        modes.setdefault(a, []).append(m)
    for row in db.execute("SELECT * FROM risk_limits WHERE enabled AND hard AND expires_at IS NULL AND (effective_from IS NULL OR effective_from <= now()) "
                          "AND scope IN ('STRATEGY','DEPLOYMENT','DESK','INSTRUMENT','BROKER','USER') AND kind = ANY(%s)", (list(SCOPE_KINDS),)).fetchall():
        tid = str(row['target_id'])
        best: dict[str, tuple] = {}
        for account_id, deps in _scope_accounts(db, row['scope'], tid).items():
            for mode in modes.get(account_id, []):
                v = scope_measure(db, row['scope'], tid, account_id, deps, mode, row['kind'], now)
                if v is None:
                    continue
                if mode not in best or v > best[mode][0]:
                    best[mode] = (v, account_id)
        for mode, (v, account_id) in best.items():
            key = (row['scope'], tid, mode, row['kind'])
            if key in seen:   # two limits of one kind on one scope (factor or source variants): the tighter one shows
                cur = db.execute('SELECT threshold FROM risk_utilisation WHERE scope=%s AND target_id=%s AND mode=%s AND kind=%s', key).fetchone()
                if cur and D(cur['threshold']) <= D(row['value']):
                    continue
            events += _record(db, row['scope'], tid, mode, row['kind'], v, dict(row), now, day, deferred, account_id)
            seen.add(key)
    for r in db.execute('SELECT scope, target_id, mode, kind FROM risk_utilisation').fetchall():
        if (r['scope'], str(r['target_id']), r['mode'], r['kind']) not in seen:   # limit removed or idle: drop the row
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
            for pb in playbooks.match(db, 'SIGNAL', name, None, 'ACCOUNT', _tenant(db, account_id)):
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
        for pb in playbooks.match(db, 'BEHAVIOUR', None, None, 'ACCOUNT', _tenant(db, account_id)):
            playbooks.run(db, pb, f'BEHAVIOUR:{account_id}:{mode}:{now:%Y%m%d%H}:{pb["code"]}', 'ACCOUNT', account_id, ctx, deferred)
        n += 1
    return n


def _square_off(db, now: datetime, last: datetime | None, deferred: list) -> int:
    from . import timecontrols
    n = 0
    for sq in timecontrols.due_square_offs(db, now, last):
        scope, tid = sq.get('scope', 'FIRM'), sq.get('target_id')
        ctx = {'event': 'SQUARE_OFF', 'message': f"square-off at {sq['time']} ({scope.lower()})"}
        for pb in playbooks.match(db, 'SQUARE_OFF', None, None, scope, sq.get('tenant_id')):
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
        for pb in playbooks.match(db, 'MAX_HOLDING', None, None, 'POSITION', _tenant(db, p['account_id'])):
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
                from ..access import tiers   # 1.34.0: the shared tables, then each organisation's own schema
                await asyncio.to_thread(tiers.each, tick, me)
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
