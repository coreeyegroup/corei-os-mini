"""Live strategy intelligence (1.30.0, SI-10/SI-17/SI-25/SI-28/SI-30): health, edge decay, live vs backtest, and the
retirement and re-validation proposals — on a loop, for every running deployment.

Why it exists: a strategy that worked in testing degrades in silence — data goes stale, signals stop, the gate refuses
more, fills cost more than the backtest assumed, the edge fades. This loop measures each deployment against its own
evidence every minute and acts by the mode: Retail pauses on decay (owner default), Professional notifies,
Institutional opens a case. It proposes (never decides) re-validation and retirement.
Purpose: measure(db, dep) → metrics, health (0–100 with parts), decay (OK / WATCH / DECAY), shortfall; tick() (one
pass, one transaction, each deployment in a savepoint); run_forever() (lease 'strategy-monitor', COREI_STRATEGY=off
disables it); health(db).
Must never: resume a paused deployment; pause one outside the mode's decay action; place an order; let one deployment's
error stop the others.
Dependencies: trading.strategy_health (drift, CUSUM, pause), stratintel.settings / cases. Consumers: api lifespan,
stratintel_api, stratintel.gates (G4/G5 read the metrics).
Architectural position: Stage 4, live loop.
"""
from __future__ import annotations

import logging
import os
import time
from decimal import Decimal
from uuid import uuid4

from psycopg.types.json import Jsonb

from .. import config_store as store
from ..trading.common import D, ZERO
from . import cases, settings

log = logging.getLogger(__name__)
LEASE = 'strategy-monitor'
C2 = Decimal('0.01')


def _trade_stats(pnls: list[Decimal]) -> dict:
    if not pnls:
        return {'trades': 0}
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    mean = sum(pnls, ZERO) / len(pnls)
    sd = (sum(((p - mean) ** 2 for p in pnls), ZERO) / (len(pnls) - 1)).sqrt() if len(pnls) > 1 else ZERO
    return {'trades': len(pnls), 'net': str(sum(pnls, ZERO).quantize(C2)), 'hit_rate_pct': str((Decimal(len(wins)) / len(pnls) * 100).quantize(Decimal('0.1'))),
            'payoff': str((sum(wins, ZERO) / len(wins) / (-sum(losses, ZERO) / len(losses))).quantize(C2)) if wins and losses else None,
            'expectancy': str(mean.quantize(C2)), 'sharpe_per_trade': str((mean / sd).quantize(Decimal('0.001'))) if sd else None}


def measure(db, dep: dict, cfg: dict) -> dict:
    from ..trading import strategy_health
    window = int(cfg['decay']['window_trades'])
    rows = db.execute('SELECT realised_pnl, slippage, quantity FROM oms_fills WHERE deployment_id=%s AND realised_pnl <> 0 ORDER BY at DESC LIMIT %s',
                      (str(dep['id']), window)).fetchall()
    pnls = [D(r['realised_pnl']) for r in reversed(rows)]
    stats = _trade_stats(pnls)
    # Edge decay: the existing drift report (its CUSUM on per-lot results against the evidence backtest)
    tcfg = {'drift_min_trades': max(5, window // 3), 'drift_tolerance_pct': 50, 'drift_cusum_k': cfg['decay']['k'], 'drift_cusum_h': cfg['decay']['h']}
    drift = strategy_health.drift_for(db, dep, tcfg)
    if drift['status'] in ('NO_BACKTEST', 'NOT_ENOUGH_TRADES'):
        decay = 'NO_DATA'
    elif drift['status'] == 'DRIFT':
        decay = 'DECAY'
    elif (drift.get('cusum') or {}).get('statistic_sd', 0) and float((drift['cusum'] or {}).get('statistic_sd', 0)) > float(cfg['decay']['h']) / 2:
        decay = 'WATCH'
    else:
        decay = 'OK'
    # Implementation shortfall: live expectancy per lot against the backtest's, and slippage paid
    bt_avg = D(((drift.get('backtest') or {}).get('avg_trade'))) if (drift.get('backtest') or {}).get('avg_trade') else None
    slips = [abs(D(r['slippage']) * D(r['quantity'])) for r in rows if r['slippage'] is not None]   # money per fill
    slip = (sum(slips, ZERO) / len(slips)) if slips else None
    shortfall = {'live_expectancy': stats.get('expectancy'), 'backtest_avg_trade': str(bt_avg) if bt_avg is not None else None,
                 'avg_slippage': str(slip.quantize(Decimal('0.000001'))) if slip is not None else None}
    if bt_avg is not None and stats.get('expectancy') is not None and len(pnls) >= 5:
        gap = D(stats['expectancy']) - bt_avg
        within = not (bt_avg > 0 and D(stats['expectancy']) < bt_avg / 2)
        shortfall |= {'gap_per_trade': str(gap.quantize(C2)), 'within': within,
                      'detail': f"live {stats['expectancy']} per trade vs backtest {bt_avg}" + ('' if within else ' (below half the backtest)')}
    # Health parts (0–100 each), weighted
    w = cfg['health']['weights']
    age = db.execute("""SELECT EXTRACT(EPOCH FROM now() - max(l.received_at))::int AS age FROM cfg_symbol_mappings m JOIN md_latest l
                        ON l.broker_symbol=m.broker_symbol WHERE m.id=%s""", (str(dep['data_mapping_id']),)).fetchone()
    data_age = age['age'] if age else None
    parts = {'data': 100 if data_age is not None and data_age < 120 else (50 if data_age is not None and data_age < 900 else 0)}
    last_sig = db.execute('SELECT EXTRACT(EPOCH FROM now() - max(created_at))::int AS age FROM tr_signals WHERE deployment_id=%s', (str(dep['id']),)).fetchone()
    tf_min = {'M1': 1, 'M5': 5, 'M15': 15, 'M30': 30, 'H1': 60, 'H4': 240, 'D1': 1440}.get(dep.get('tf') or 'H1', 60)
    sig_age = last_sig['age'] if last_sig else None
    parts['signals'] = 100 if sig_age is not None and sig_age < tf_min * 60 * 3 else (50 if sig_age is None else 20)
    rej = db.execute("SELECT count(*) FILTER (WHERE NOT approved) AS r, count(*) AS n FROM risk_decisions WHERE deployment_id=%s AND at > now() - interval '1 day'",
                     (str(dep['id']),)).fetchone()
    parts['rejects'] = 100 if not rej['n'] else max(0, int(100 - 100 * rej['r'] / rej['n']))
    parts['slippage'] = 100 if slip is None or bt_avg is None or bt_avg <= 0 else max(0, min(100, int(100 - (slip / bt_avg) * 100)))
    parts['decay'] = {'OK': 100, 'NO_DATA': 80, 'WATCH': 50, 'DECAY': 0}[decay]
    total_w = sum(int(v) for v in w.values())
    health = int(sum(parts[k] * int(w[k]) for k in w) / total_w) if total_w else 100
    return {'stats': stats, 'drift': {k: drift.get(k) for k in ('status', 'reasons', 'cusum', 'backtest')}, 'decay': decay, 'shortfall': shortfall,
            'health': health, 'parts': parts, 'data_age_s': data_age, 'signal_age_s': sig_age}


def _act_on_decay(db, dep: dict, case: dict, m: dict, actor: str) -> int:
    from ..trading import strategy_health
    mode = settings.mode_of(db, case)
    action = settings.get(db)['decay']['action'].get(mode, 'NOTIFY')
    why = 'edge decay against the evidence backtest: ' + '; '.join(m['drift'].get('reasons') or [])[:400]
    cases.event(db, dep['strategy_id'], 'DECAY', actor, why, data={'deployment_id': str(dep['id']), 'action': action})
    if action == 'PAUSE':
        strategy_health._pause(db, {'id': dep['id'], 'code': dep['code'], 'symbol': dep['symbol'], 'account_code': dep['account_code']}, why)
    else:
        try:
            from .. import alerts
            with db.transaction():
                alerts.enqueue(db, 'TRADING', 'WARNING' if action == 'NOTIFY' else 'CRITICAL', f"Edge decay: {dep['code']} {dep['symbol']}", why,
                               {'deployment_id': dep['id']})
        except Exception:  # noqa: BLE001 - an alert never stops the loop
            pass
        if action == 'CASE':
            from ..riskintel import cases as risk_cases
            risk_cases.open_case(db, actor, title=f"Edge decay: {dep['code']} {dep['symbol']}"[:200], severity='MEDIUM', scope='DEPLOYMENT',
                                 target_id=dep['id'], source={'trigger_key': f"decay:{dep['id']}"})
    return 1


def tick(holder: str = 'strategy-monitor') -> dict:
    t0 = time.monotonic()
    errors, events, n = [], 0, 0
    with store.transaction('write') as db:
        cfg = settings.get(db)
        cases.ensure(db)
        deps = db.execute("""SELECT d.*, s.code, i.symbol, a.code AS account_code, COALESCE(d.timeframe, v.parameters->>'timeframe') AS tf
                             FROM cfg_deployments d JOIN cfg_strategies s ON s.id=d.strategy_id JOIN cfg_instruments i ON i.id=d.instrument_id
                             JOIN cfg_accounts a ON a.id=d.account_id JOIN cfg_strategy_versions v ON v.id=d.strategy_version_id
                             WHERE d.status='ACTIVE'""").fetchall()
        for d in deps:
            dep = dict(d)
            try:
                with db.transaction():
                    m = measure(db, dep, cfg)
                    prev = db.execute('SELECT decay, decay_since FROM si_live_metrics WHERE deployment_id=%s', (str(dep['id']),)).fetchone()
                    since = (prev['decay_since'] if prev and prev['decay'] == 'DECAY' else None) if m['decay'] == 'DECAY' else None
                    db.execute("""INSERT INTO si_live_metrics(deployment_id, strategy_id, trades, metrics, health, health_parts, decay, decay_since, shortfall, updated_at)
                                  VALUES (%s,%s,%s,%s,%s,%s,%s,COALESCE(%s, CASE WHEN %s='DECAY' THEN now() END),%s,now())
                                  ON CONFLICT (deployment_id) DO UPDATE SET trades=EXCLUDED.trades, metrics=EXCLUDED.metrics, health=EXCLUDED.health,
                                    health_parts=EXCLUDED.health_parts, decay=EXCLUDED.decay, decay_since=EXCLUDED.decay_since, shortfall=EXCLUDED.shortfall,
                                    updated_at=now()""",
                               (dep['id'], dep['strategy_id'], m['stats'].get('trades', 0), Jsonb(_j(m)), m['health'], Jsonb(m['parts']), m['decay'],
                                since, m['decay'], Jsonb(_j(m['shortfall']))))
                    case = cases._case(db, dep['strategy_id'])
                    if m['decay'] == 'DECAY' and (not prev or prev['decay'] != 'DECAY'):
                        events += _act_on_decay(db, dep, case, m, holder)
                    if m['health'] < int(cfg['health']['warn_below']) and not db.execute(
                            "SELECT 1 FROM si_case_events WHERE strategy_id=%s AND kind='HEALTH' AND at > now() - interval '6 hours'", (dep['strategy_id'],)).fetchone():
                        cases.event(db, dep['strategy_id'], 'HEALTH', holder, f"health {m['health']}: " + ', '.join(f'{k} {v}' for k, v in m['parts'].items() if v < 100),
                                    data={'deployment_id': str(dep['id'])})
                        events += 1
                n += 1
            except Exception as exc:  # noqa: BLE001 - one deployment never stops the others
                log.exception('strategy monitor: deployment %s', dep['id'])
                errors.append({'deployment_id': str(dep['id']), 'error': f'{type(exc).__name__}: {str(exc)[:200]}'})
        try:
            with db.transaction():
                events += _proposals(db, cfg, holder)
                db.execute('DELETE FROM si_traces WHERE at < now() - make_interval(days => %s)', (int(cfg['traces_keep_days']),))
        except Exception as exc:  # noqa: BLE001
            errors.append({'stage': 'proposals', 'error': f'{type(exc).__name__}: {str(exc)[:200]}'})
        db.execute('INSERT INTO si_monitor_runs(id, holder, ms, deployments, events, errors) VALUES (%s,%s,%s,%s,%s,%s)',
                   (uuid4(), holder, int((time.monotonic() - t0) * 1000), n, events, Jsonb(errors)))
        db.execute("DELETE FROM si_monitor_runs WHERE at < now() - interval '3 days'")
    return {'deployments': n, 'events': events, 'errors': errors}


def _j(x):
    import json
    return json.loads(json.dumps(x, default=str))


def _proposals(db, cfg: dict, holder: str) -> int:
    """Re-validation of LIVE cases whose last robustness run is older than revalidate_days, and retirement of cases whose
    decay has lasted retire_after_days — proposals in the case history, once a week each; the owner decides."""
    n = 0
    for c in db.execute("SELECT c.strategy_id, (SELECT max(created_at) FROM si_runs r WHERE r.strategy_id=c.strategy_id AND r.kind='ROBUSTNESS') AS last "
                        "FROM si_cases c WHERE c.stage='LIVE'").fetchall():
        stale = c['last'] is None or db.execute('SELECT now() - %s > make_interval(days => %s) AS s', (c['last'], int(cfg['revalidate_days']))).fetchone()['s']
        if stale and not db.execute("SELECT 1 FROM si_case_events WHERE strategy_id=%s AND kind='PROPOSAL' AND data->>'type'='REVALIDATE' "
                                    "AND at > now() - interval '7 days'", (c['strategy_id'],)).fetchone():
            cases.event(db, c['strategy_id'], 'PROPOSAL', holder, f"re-validate: no robustness run in the last {cfg['revalidate_days']} days",
                        data={'type': 'REVALIDATE'})
            n += 1
    for r in db.execute("SELECT DISTINCT m.strategy_id FROM si_live_metrics m WHERE m.decay='DECAY' AND m.decay_since < now() - make_interval(days => %s)",
                        (int(cfg['decay']['retire_after_days']),)).fetchall():
        if not db.execute("SELECT 1 FROM si_case_events WHERE strategy_id=%s AND kind='PROPOSAL' AND data->>'type'='RETIRE' AND at > now() - interval '7 days'",
                          (r['strategy_id'],)).fetchone():
            cases.event(db, r['strategy_id'], 'PROPOSAL', holder, f"retire: edge decay has lasted more than {cfg['decay']['retire_after_days']} days",
                        data={'type': 'RETIRE'})
            n += 1
    return n


def health(db) -> dict:
    last = db.execute('SELECT * FROM si_monitor_runs ORDER BY at DESC LIMIT 1').fetchone()
    recent = [store.clean(r) for r in db.execute('SELECT * FROM si_monitor_runs ORDER BY at DESC LIMIT 20').fetchall()]
    return {'status': 'NEVER_RUN' if not last else ('ERRORS' if last['errors'] else 'OK'), 'last': store.clean(last) if last else None, 'recent': recent,
            'in_api': os.getenv('COREI_STRATEGY', 'on') != 'off'}


def _interval() -> int:
    with store.transaction('read') as db:
        return int(settings.get(db)['monitor_seconds'])


async def run_forever() -> None:
    import asyncio
    import socket
    from ..md import lease
    await asyncio.sleep(20)
    me = f'{socket.gethostname()}:{os.getpid()}'
    while True:
        interval = 60
        try:
            interval = await asyncio.to_thread(_interval)
            if await asyncio.to_thread(lease.acquire, LEASE, me, max(30, interval * 3)):
                await asyncio.to_thread(tick, me)
        except Exception:  # noqa: BLE001 - keep the loop alive
            log.exception('Strategy monitor cycle failed')
        await asyncio.sleep(interval)

