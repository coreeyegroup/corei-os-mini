"""One research engine (1.31.0, SI-3/SI-21/U3): every kind of test of a strategy version is a research job with one
record and one result shape, run by the engine that already does it well.

Why it exists: scans, campaigns, backtests, optimisations and the 1.30.0 robustness / regime / capacity runs each kept
their own table and result shape, so results could not be compared and the number of tries behind a result was
invisible. StrategyQuant runs robustness as an ordered funnel that rejects a strategy at the first failed check; its own
study found the retest on other markets the strongest single check.
Purpose: run(actor, version_id, kind, params) → job (BACKTEST, OTHER_MARKETS, ROBUSTNESS, REGIME, CAPACITY, OPTIMISE,
WALK_FORWARD, FUNNEL); index(db) (a job row for every older run, pointing at its table); jobs(db, strategy_id);
trials(db, strategy_id). A backtest job records the logic hash it ran, so the gates can tell whether the tested logic is
still the logic.
Must never: change a strategy; hide a failed or discarded run (every job counts as a trial, FAILED included); run a
backtest with costs the test settings did not set (the funnel's cost stress doubles the user's costs, it does not add new ones).
Dependencies: trading.backtest / optimise, stratintel.research / settings, studio.definition. Consumers: studio_api,
stratintel.live (re-validation), stratintel.gates (trial count, tested hash).
Architectural position: Stage 4 research.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import config_store as store
from ..trading.common import D
from . import definition as defn

KINDS = ('BACKTEST', 'OTHER_MARKETS', 'ROBUSTNESS', 'REGIME', 'CAPACITY', 'OPTIMISE', 'WALK_FORWARD', 'FUNNEL')


def _j(x):
    return json.loads(json.dumps(x, default=str))


def _version(db, version_id) -> dict:
    v = db.execute('SELECT v.*, s.code FROM cfg_strategy_versions v JOIN cfg_strategies s ON s.id=v.strategy_id WHERE v.id=%s', (str(version_id),)).fetchone()
    if not v:
        raise HTTPException(404, 'Strategy version not found.')
    return dict(v)


def _source(db, d: defn.Definition, v: dict) -> tuple[str, str]:
    ts = d.test_settings
    if ts.account_id and ts.broker_symbol:
        return ts.account_id, ts.broker_symbol
    dep = db.execute("""SELECT dm.account_id, dm.broker_symbol FROM cfg_deployments d JOIN cfg_symbol_mappings dm ON dm.id=d.data_mapping_id
                        WHERE d.strategy_version_id=%s OR d.strategy_id=%s ORDER BY d.created_at DESC LIMIT 1""",
                     (str(v['id']), str(v['strategy_id']))).fetchone()
    if dep:
        return str(dep['account_id']), dep['broker_symbol']
    raise HTTPException(422, 'Set the data source in Test settings (account and broker symbol) or deploy the strategy once on paper.')


def window(ts) -> tuple[datetime, datetime]:
    end = ts.range_to or datetime.now(timezone.utc)
    return (ts.range_from or end - timedelta(days=ts.days)), end


def _bt_in(v: dict, d: defn.Definition, account: str, symbol: str, *, timeframe: str | None = None, cost_mult: int = 1):
    from ..trading import backtest
    ts = d.test_settings
    start, end = window(ts)
    return backtest.BacktestIn(strategy_version_id=v['id'], account_id=account, broker_symbol=symbol, timeframe=timeframe,
                               range_from=start, range_to=end, quantity=ts.quantity, spread_ticks=ts.spread_ticks * cost_mult,
                               commission_per_lot=ts.commission_per_lot * cost_mult, starting_capital=ts.starting_capital, fill_model=ts.fill_model, cost_model=ts.cost_model,
                               latency_bars=ts.latency_bars, slippage_bps=ts.slippage_bps * cost_mult,
                               slippage_model='BPS' if ts.slippage_bps else 'NONE')


def _headline(kind: str, r: dict) -> str:
    m = r.get('metrics') or {}
    if kind == 'BACKTEST':
        return f"{m.get('trades')} trades · net {m.get('net_pnl')} · Sharpe {m.get('sharpe')}"
    if kind == 'ROBUSTNESS':
        return f"score {r.get('score')} / 100"
    if kind == 'REGIME':
        return f"allowed {', '.join(r.get('proposed_allowed') or []) or 'none yet'}"
    if kind == 'OTHER_MARKETS':
        return f"{r.get('profitable')} of {r.get('tested')} profitable after costs"
    if kind == 'FUNNEL':
        return ' → '.join(f"{s['check']} {s['verdict'].lower()}" for s in r.get('steps') or [])
    if kind in ('OPTIMISE', 'WALK_FORWARD'):
        return f"{r.get('combinations')} combinations · PBO {(r.get('overfit') or {}).get('pbo')}"
    return kind.lower()


def _start(db, actor, v, kind, params, h) -> UUID:
    jid = uuid4()
    ih = hashlib.sha256(json.dumps({'k': kind, 'v': str(v['id']), 'p': params}, sort_keys=True, default=str).encode()).hexdigest()[:16]
    db.execute("INSERT INTO studio_research_jobs(id, kind, strategy_id, strategy_version_id, logic_hash, inputs_hash, status, params, created_by) "
               "VALUES (%s,%s,%s,%s,%s,%s,'RUNNING',%s,%s)", (jid, kind, str(v['strategy_id']), str(v['id']), h, ih, Jsonb(_j(params)), actor))
    return jid


def _finish(jid, status, verdict, result, source=('', None), error='') -> dict:
    with store.transaction('write') as db:
        row = db.execute("""UPDATE studio_research_jobs SET status=%s, verdict=%s, result=%s, source_table=%s, source_id=%s, error=%s, finished_at=now()
                            WHERE id=%s RETURNING *""", (status, verdict, Jsonb(_j(result)), source[0], source[1], error[:1000], jid)).fetchone()
        return store.clean(row)


def _backtest(actor, v, d, account, symbol, **kw) -> dict:
    from ..trading import backtest
    return backtest.run(actor, _bt_in(v, d, account, symbol, **kw))


def run(actor: str, version_id: UUID, kind: str, params: dict | None = None) -> dict:
    """One research job, run now (synchronously), recorded whatever its outcome."""
    from ..stratintel import research as sir
    from ..stratintel import settings as sis
    params = dict(params or {})
    if kind not in KINDS:
        raise HTTPException(422, f'Unknown research kind {kind}; one of {", ".join(KINDS)}.')
    with store.transaction('write') as db:
        v = _version(db, version_id)
        d = defn.from_version(db, v)
        h = defn.logic_hash(db, v)
        jid = _start(db, actor, v, kind, params, h)
        account, symbol, need = None, None, None
        try:
            account, symbol = _source(db, d, v)
        except HTTPException as exc:
            need = None if kind == 'CAPACITY' else exc.detail
        case = db.execute('SELECT * FROM si_cases WHERE strategy_id=%s', (str(v['strategy_id']),)).fetchone()
        th = sis.thresholds(db, sis.mode_of(db, dict(case) if case else None))
    if need:
        return _finish(jid, 'FAILED', 'FAIL', {}, error=need)
    try:
        if kind == 'BACKTEST':
            r = _backtest(actor, v, d, account, symbol, timeframe=params.get('timeframe'))
            m = r['metrics']
            verdict = 'PASS' if D(m.get('net_pnl')) > 0 else 'FAIL'
            return _finish(jid, 'DONE', verdict, {'backtest_id': r['id'], 'metrics': m, 'headline': _headline(kind, r)}, ('tr_backtests', r['id']))
        if kind == 'OTHER_MARKETS':
            symbols = params.get('symbols') or d.test_settings.other_markets
            tfs = params.get('timeframes') or d.test_settings.other_timeframes
            if not symbols and not tfs:
                raise HTTPException(422, 'Name other instruments or timeframes in Test settings for the other-markets retest.')
            rows = []
            for sym in symbols or [symbol]:
                for tf in (tfs or [None]):
                    try:
                        r = _backtest(actor, v, d, account, sym, timeframe=tf)
                        rows.append({'symbol': sym, 'timeframe': r['timeframe'], 'backtest_id': r['id'], 'trades': r['metrics'].get('trades'),
                                     'net_pnl': r['metrics'].get('net_pnl'), 'sharpe': r['metrics'].get('sharpe')})
                    except HTTPException as exc:
                        rows.append({'symbol': sym, 'timeframe': tf, 'error': str(exc.detail)[:200]})
            tested = [x for x in rows if 'error' not in x]
            good = [x for x in tested if D(x['net_pnl']) > 0]
            res = {'items': rows, 'tested': len(tested), 'profitable': len(good)}
            verdict = 'PASS' if tested and len(good) * 2 >= len(tested) else ('FAIL' if tested else 'WARN')
            return _finish(jid, 'DONE', verdict, res | {'headline': _headline(kind, res)})
        if kind in ('ROBUSTNESS', 'REGIME'):
            bt_id = params.get('backtest_id') or _latest_bt(v)
            r = sir.robustness(actor, bt_id) if kind == 'ROBUSTNESS' else sir.regime(actor, bt_id)
            verdict = ('PASS' if int(r['score']) >= int(th['robustness_min']) else 'FAIL') if kind == 'ROBUSTNESS' else ('PASS' if r.get('proposed_allowed') else 'WARN')
            return _finish(jid, 'DONE', verdict, {**r, 'headline': _headline(kind, r)}, ('si_runs', r['id']))
        if kind == 'CAPACITY':
            r = sir.capacity(actor, v['strategy_id'])
            return _finish(jid, 'DONE', 'INFO', {**r, 'headline': 'capacity'}, ('si_runs', r['id']) if r.get('id') else ('', None))
        if kind in ('OPTIMISE', 'WALK_FORWARD'):
            from ..trading import optimise
            if not params.get('grid'):
                raise HTTPException(422, 'Give the grid: {parameter: [values]}.')
            ts = d.test_settings
            start, end = window(ts)
            base = {k: val for k, val in (v['parameters'] or {}).items()}
            r = optimise.run(actor, optimise.OptimiseIn(algorithm=v['algorithm'], base_parameters=base, grid=params['grid'],
                                                        objective=params.get('objective', 'SHARPE'), account_id=account, broker_symbol=symbol,
                                                        range_from=start, range_to=end, quantity=ts.quantity,
                                                        spread_ticks=ts.spread_ticks, commission_per_lot=ts.commission_per_lot,
                                                        starting_capital=ts.starting_capital,
                                                        walk_forward_folds=int(params.get('folds', 4)) if kind == 'WALK_FORWARD' else 0,
                                                        fill_model=ts.fill_model, latency_bars=ts.latency_bars, slippage_bps=ts.slippage_bps))
            pbo = (r.get('overfit') or {}).get('pbo')
            verdict = 'INFO' if pbo is None else ('PASS' if D(pbo) <= D(th['pbo_max']) else 'FAIL')
            return _finish(jid, 'DONE', verdict, {**{k: r.get(k) for k in ('id', 'overfit', 'robustness', 'combinations', 'best', 'timeframe')},
                                                  'headline': _headline(kind, r)}, ('tr_optimisations', r['id']))
        if kind == 'FUNNEL':
            return _funnel(actor, jid, v, d, account, symbol, th)
    except HTTPException as exc:
        return _finish(jid, 'FAILED', 'FAIL', {}, error=str(exc.detail))
    except Exception as exc:  # noqa: BLE001 - recorded as a failed trial, never hidden
        return _finish(jid, 'FAILED', 'FAIL', {}, error=f'{type(exc).__name__}: {exc}')
    raise HTTPException(422, kind)


def _latest_bt(v: dict) -> str:
    with store.transaction('read') as db:
        r = db.execute('SELECT id FROM tr_backtests WHERE strategy_version_id=%s ORDER BY created_at DESC LIMIT 1', (str(v['id']),)).fetchone()
    if not r:
        raise HTTPException(409, 'Run a backtest of this version first.')
    return str(r['id'])


def _funnel(actor, jid, v, d, account, symbol, th) -> dict:
    """Ordered checks; the first FAIL stops the funnel (StrategyQuant-style). Marks come from the case's mode."""
    from ..stratintel import research as sir
    steps = []

    def add(check, verdict, detail, ref=None):
        steps.append({'check': check, 'verdict': verdict, 'detail': detail, 'ref': ref})
        return verdict != 'FAIL'
    base = _backtest(actor, v, d, account, symbol)
    m = base['metrics']
    ok = add('backtest after costs', 'PASS' if D(m.get('net_pnl')) > 0 and (m.get('trades') or 0) > 0 else 'FAIL',
             f"{m.get('trades')} trades, net {m.get('net_pnl')}", base['id'])
    if ok:
        stress = _backtest(actor, v, d, account, symbol, cost_mult=2)
        sm = stress['metrics']
        costs_set = d.test_settings.spread_ticks or d.test_settings.commission_per_lot or d.test_settings.slippage_bps
        ok = add('costs doubled', ('PASS' if D(sm.get('net_pnl')) > 0 else 'FAIL') if costs_set else 'WARN',
                 f"net {sm.get('net_pnl')}" if costs_set else 'no costs in Test settings: nothing to double (set spread, commission or slippage)', stress['id'])
    if ok:
        r = sir.robustness(actor, base['id'])
        ok = add('robustness score', 'PASS' if int(r['score']) >= int(th['robustness_min']) else 'FAIL', f"{r['score']} (needs {th['robustness_min']})", r['id'])
        pbo = ((r.get('parts') or {}).get('pbo') or {}).get('pbo')
        dsr = ((r.get('parts') or {}).get('dsr') or {}).get('dsr')
        if ok and th.get('pbo_max') not in (None, ''):
            ok = add('probability of overfitting', 'WARN' if pbo is None else ('PASS' if D(pbo) <= D(th['pbo_max']) else 'FAIL'),
                     'not measured (run walk-forward optimisation)' if pbo is None else f'{pbo} (max {th["pbo_max"]})')
        if ok and th.get('dsr_min') not in (None, ''):
            ok = add('deflated Sharpe', 'WARN' if dsr is None else ('PASS' if D(dsr) >= D(th['dsr_min']) else 'FAIL'),
                     'not measured' if dsr is None else f'{dsr} (min {th["dsr_min"]})')
    if ok and (d.test_settings.other_markets or d.test_settings.other_timeframes):
        sub = run(actor, v['id'], 'OTHER_MARKETS')
        ok = add('other markets and timeframes', sub['verdict'] or 'WARN', (sub.get('result') or {}).get('headline') or sub.get('error'), sub['id'])
    elif ok:
        add('other markets and timeframes', 'WARN', 'not configured: name other instruments or timeframes in Test settings')
    if ok:
        rg = sir.regime(actor, base['id'])
        add('regime fitness', 'PASS' if rg.get('proposed_allowed') else 'WARN', f"allowed {', '.join(rg.get('proposed_allowed') or []) or 'none yet'}", rg['id'])
    verdict = 'FAIL' if any(s['verdict'] == 'FAIL' for s in steps) else ('WARN' if any(s['verdict'] == 'WARN' for s in steps) else 'PASS')
    res = {'steps': steps, 'stopped_at': next((s['check'] for s in steps if s['verdict'] == 'FAIL'), None)}
    return _finish(jid, 'DONE', verdict, res | {'headline': _headline('FUNNEL', res)})


def index(db) -> int:
    """A job row for every run made outside the Studio (older backtests, optimisations, campaigns, scans, 1.30.0 runs)."""
    n = 0
    for table, sql in (
        ('tr_backtests', """SELECT b.id, 'BACKTEST' AS kind, v.strategy_id, b.strategy_version_id, b.created_by, b.created_at, b.metrics AS r, b.range_from, b.range_to
                            FROM tr_backtests b LEFT JOIN cfg_strategy_versions v ON v.id=b.strategy_version_id"""),
        ('tr_optimisations', """SELECT id, CASE WHEN walk_forward IS NULL THEN 'OPTIMISE' ELSE 'WALK_FORWARD' END AS kind, NULL::uuid AS strategy_id,
                                NULL::uuid AS strategy_version_id, created_by, created_at, overfit AS r, range_from, range_to FROM tr_optimisations"""),
        ('research_campaigns', """SELECT id, 'CAMPAIGN' AS kind, NULL::uuid AS strategy_id, NULL::uuid AS strategy_version_id, created_by, created_at,
                                  to_jsonb(status) AS r, NULL::timestamptz AS range_from, NULL::timestamptz AS range_to FROM research_campaigns"""),
        ('studio_scan_runs', """SELECT id, 'SCAN' AS kind, NULL::uuid AS strategy_id, NULL::uuid AS strategy_version_id, operator AS created_by, created_at,
                                to_jsonb(status) AS r, NULL::timestamptz AS range_from, NULL::timestamptz AS range_to FROM studio_scan_runs"""),
        ('si_runs', """SELECT id, kind, strategy_id, strategy_version_id, created_by, created_at, result AS r, NULL::timestamptz AS range_from,
                       NULL::timestamptz AS range_to FROM si_runs WHERE kind IN ('ROBUSTNESS', 'REGIME', 'CAPACITY')"""),
    ):
        rows = db.execute(f"SELECT x.* FROM ({sql}) x WHERE NOT EXISTS (SELECT 1 FROM studio_research_jobs j WHERE j.source_table='{table}' AND j.source_id=x.id)").fetchall()
        for r in rows:
            res = r['r'] if isinstance(r['r'], dict) else {'status': r['r']}
            db.execute("""INSERT INTO studio_research_jobs(id, kind, strategy_id, strategy_version_id, status, verdict, result, source_table, source_id,
                          window_from, window_to, created_by, created_at, finished_at, trial)
                          VALUES (%s,%s,%s,%s,'DONE','INFO',%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                       (uuid4(), r['kind'], r['strategy_id'], r['strategy_version_id'], Jsonb(_j({'metrics': res} if table == 'tr_backtests' else res)),
                        table, r['id'], r['range_from'], r['range_to'], r['created_by'] or 'system', r['created_at'], r['created_at'],
                        table in ('tr_backtests', 'tr_optimisations')))
            n += 1
    return n


def jobs(db, strategy_id=None, version_id=None, limit: int = 200) -> list[dict]:
    index(db)
    rows = db.execute("""SELECT j.*, s.code, v.number FROM studio_research_jobs j LEFT JOIN cfg_strategies s ON s.id=j.strategy_id
                         LEFT JOIN cfg_strategy_versions v ON v.id=j.strategy_version_id
                         WHERE (%s::uuid IS NULL OR j.strategy_id=%s) AND (%s::uuid IS NULL OR j.strategy_version_id=%s)
                         ORDER BY j.created_at DESC LIMIT %s""",
                      (strategy_id and str(strategy_id), strategy_id and str(strategy_id), version_id and str(version_id), version_id and str(version_id),
                       max(1, min(2000, limit)))).fetchall()
    out = []
    for r in rows:
        x = store.clean(r)
        x['headline'] = (r['result'] or {}).get('headline') or _headline(r['kind'], r['result'] or {})
        out.append(x)
    return out


def trials(db, strategy_id) -> dict:
    r = db.execute("""SELECT count(*) FILTER (WHERE trial) AS trials, count(*) FILTER (WHERE status='FAILED') AS failed, count(*) AS jobs
                      FROM studio_research_jobs WHERE strategy_id=%s""", (str(strategy_id),)).fetchone()
    return {'trials': r['trials'], 'failed': r['failed'], 'jobs': r['jobs']}

