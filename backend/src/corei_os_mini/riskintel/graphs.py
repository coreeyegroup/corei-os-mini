"""Custom risk checks enforced at the gate (1.29.0, G-13 / RI-08): an approved RISK_CHECK calculation graph, bound
to the firm, an account, a run, a strategy, a desk or an instrument, now refuses orders in the pre-trade gate.

Why it exists: the built-in limits cover the common risks; every desk has its own ("no new longs when the 20-bar range
is above X", "no adds after three red bars"). Since 1.25.0 such graphs could be drafted, tested and approved but were
advisory. They now run inside trading.risk.check for new risk, beside the built-in limits — they can only add a refusal.
Purpose: active(db, targets) → bindings; evaluate(db, order, deployment, ins, quote, current) → (refusals, warnings,
trace). A binding's parameters.mode is ENFORCE (refuses) or ADVISORY (a warning on the decision); bindings made
before 1.29.0 were set to ADVISORY by migration 101, so nothing started refusing without a person choosing it.
Must never: loosen anything (a graph can only refuse); pass when it cannot run (Risk settings › risk_graphs.on_error,
REFUSE by default, fails closed); run for orders that only reduce a position; read the clock or the database from
inside a graph (the graph gets bars and values only, as for sizing graphs).
Dependencies: calc.engine / run / nodes, trading.backtest (bars), riskintel.settings. Consumers: trading.risk.check.
Architectural position: Stage 5, owner-defined pre-trade checks.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from ..trading.common import D
from . import settings

TF = {'M1': timedelta(minutes=1), 'M5': timedelta(minutes=5), 'M15': timedelta(minutes=15), 'M30': timedelta(minutes=30),
      'H1': timedelta(hours=1), 'H4': timedelta(hours=4), 'D1': timedelta(days=1)}


def targets(db, order: dict, deployment: dict | None, ins: dict) -> list[str]:
    out = ['FIRM', str(order['account_id']), ins.get('symbol') or '']
    if deployment:
        out.append(str(deployment['id']))
        s = db.execute('SELECT code FROM cfg_strategies WHERE id=%s', (str(deployment.get('strategy_id')),)).fetchone() if deployment.get('strategy_id') else None
        if s:
            out.append(s['code'])
        out += [str(r['workspace_id']) for r in db.execute('SELECT workspace_id FROM ws_runs WHERE deployment_id=%s', (str(deployment['id']),)).fetchall()]
    return [t for t in out if t]


def active(db, tg: list[str]) -> list[dict]:
    return [dict(r) for r in db.execute("""SELECT b.id, b.target, b.parameters, v.definition, v.hash, v.version, g.code FROM calc_bindings b
                                          JOIN calc_graph_versions v ON v.id=b.graph_version_id JOIN calc_graphs g ON g.id=v.graph_id
                                          WHERE b.kind='RISK_CHECK' AND b.active AND v.status='APPROVED' AND b.target = ANY(%s) ORDER BY g.code""",
                                       (tg,)).fetchall()]


def evaluate(db, order: dict, deployment: dict | None, ins: dict, quote: dict | None, current: Decimal) -> tuple[list, list, list]:
    cfg = settings.get(db).get('risk_graphs') or {}
    if not cfg.get('on', True):
        return [], [], []
    rows = active(db, targets(db, order, deployment, ins))
    if not rows:
        return [], [], []
    from ..calc.engine import plan_for
    from ..calc.nodes import Ctx
    from ..calc.run import execute
    from ..trading.backtest import load_bars
    refuse, warn, trace = [], [], []
    bars_cache: dict = {}
    qty = D(order['quantity'])
    signed = qty if order['side'] == 'BUY' else -qty
    scalars = {'instrument': {k: D(ins.get(k)) for k in ('tick_size', 'contract_size', 'min_quantity', 'quantity_step') if ins.get(k) is not None},
               'position': {'quantity': current, 'after': current + signed, 'order': signed}}
    if quote and quote.get('bid') is not None and quote.get('ask') is not None:
        scalars['quote'] = {'bid': D(quote['bid']), 'ask': D(quote['ask']), 'mid': D(quote['mid']), 'spread': D(quote['ask']) - D(quote['bid'])}
    from ..trading import portfolio
    eq = portfolio.equity(db, order['account_id'], order['mode'])
    if eq.get('equity') is not None:
        scalars['account'] = {'equity': D(eq['equity']), 'balance': D(eq['equity']), 'free_margin': D(eq['equity']), 'currency': eq.get('currency')}
    for b in rows:
        p = dict(b['parameters'] or {})
        mode = str(p.pop('mode', 'ENFORCE')).upper()
        tf = str(p.pop('timeframe', cfg.get('timeframe', 'H1')))
        n = int(p.pop('bars', cfg.get('bars', 300)))
        label = f"{b['code']} v{b['version']}"
        problem, out = None, None
        try:
            if quote is None:
                raise ValueError('no price source for the bars')
            key = (tf, n)
            if key not in bars_cache:
                end = datetime.now(timezone.utc)
                bars, _ = load_bars(db, quote['account_id'], quote['broker_symbol'], tf, end - TF.get(tf, TF['H1']) * (n * 2 + 10), end)
                bars_cache[key] = bars[-n:]
            res = execute(plan_for(b['definition'], b['hash'], p), Ctx(bars_cache[key], tf, scalars))
            if not res.ok:
                first = next(iter(res.errors.items()), ('graph', 'failed'))
                raise ValueError(f'node {first[0]}: {first[1]}')
            out = res.outputs
        except Exception as exc:  # noqa: BLE001 - a graph that cannot run follows on_error (refuse by default)
            problem = str(exc)[:200]
        if problem:
            text = f'CUSTOM_RISK_CHECK_FAILED: {label}: {problem}'
            (refuse if mode == 'ENFORCE' and cfg.get('on_error', 'REFUSE') == 'REFUSE' else warn).append(text)
            trace.append({'graph': label, 'target': b['target'], 'mode': mode, 'error': problem})
            continue
        if out.get('refuse'):
            (refuse if mode == 'ENFORCE' else warn).append(f"CUSTOM_RISK_CHECK: {label}: {out.get('reason') or 'refused'}")
        trace.append({'graph': label, 'target': b['target'], 'mode': mode, 'refuse': bool(out.get('refuse'))})
    return refuse, warn, trace
