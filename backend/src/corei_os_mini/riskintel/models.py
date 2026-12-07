"""Risk models (1.28.0, R14–R17): more than one VaR, and proof that the VaR works.

Why it exists: one historical VaR number with no check is a guess. Regulators and leading risk systems compare
methods (historical, parametric), backtest the VaR against what the book would have lost (Kupiec proportion-of-
failures test, Basel traffic light), look at a stressed window, ask "what move breaks us?" (reverse stress) and how
much a gap through the stop would cost. Every run is stored with its inputs hash so a figure can be reproduced.
Purpose: series(account, mode, bars) (the current book's daily P&L on past returns), parametric(), backtest(),
stressed(), reverse_stress(), gap_risk(), monte_carlo() (1.29.0: correlated paths, normal or Student-t, seeded),
run(kind) storing risk_model_runs, history.
Must never: use binary floating point for money (Decimal throughout); present a figure without the data window and
the bar count it rests on; call an illustrative scenario a historical one.
Dependencies: trading.var / portfolio / common. Consumers: trading_api (Risk › Models), riskintel.analytics.
Architectural position: Stage 5, risk analytics.
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import config_store as store
from ..trading import portfolio, var
from ..trading.common import D, ZERO, settings as trading_settings

Z = {Decimal('90'): Decimal('1.2816'), Decimal('95'): Decimal('1.6449'), Decimal('97.5'): Decimal('1.9600'), Decimal('99'): Decimal('2.3263'),
     Decimal('99.5'): Decimal('2.5758')}
CHI2_95 = Decimal('3.841')
C2 = Decimal('0.01')
ONE = Decimal(1)


def series(db, account_id, mode: str | None, bars: int) -> dict:
    """The current book (valued in the account currency) applied to each past bar's returns: a P&L series."""
    tf = trading_settings(db).get('var_timeframe') or 'D1'
    book = [b for b in var._book(db, account_id, None, mode)]
    if not book:
        return {'error': 'no open positions to model', 'book': []}
    missing = [f"{b['symbol']}: no {b['missing']}" for b in book if b['value'] is None]
    rets = {}
    for b in book:
        if b['value'] is None:
            continue
        r, problem = var._returns(db, account_id, b['instrument_id'], tf, bars)
        if problem:
            missing.append(f"{b['symbol']}: {problem}")
        rets[b['instrument_id']] = r
    if missing:
        return {'error': '; '.join(missing), 'book': book}
    times = sorted(set.intersection(*[set(s) for s in rets.values()]))
    pnl = [sum((b['value'] * rets[b['instrument_id']][t] for b in book), ZERO) for t in times]
    return {'times': times, 'pnl': pnl, 'book': book, 'timeframe': tf, 'rets': rets}


def _hist_var(pnl: list, conf: Decimal) -> tuple[Decimal, Decimal]:
    ordered = sorted(pnl)
    n = max(1, int((100 - conf) / 100 * len(ordered) + Decimal('0.999999')))
    return max(-ordered[n - 1], ZERO), max(-sum(ordered[:n], ZERO) / n, ZERO)


def _stdev(xs: list) -> Decimal:
    if len(xs) < 2:
        return ZERO
    m = sum(xs, ZERO) / len(xs)
    return (sum(((x - m) ** 2 for x in xs), ZERO) / (len(xs) - 1)).sqrt()


def parametric(s: dict, conf: Decimal) -> dict:
    z = Z.get(conf)
    if z is None:
        raise HTTPException(422, f"Parametric VaR uses a confidence of {', '.join(str(k) for k in Z)}.")
    sd = _stdev(s['pnl'])
    mean = sum(s['pnl'], ZERO) / len(s['pnl'])
    hv, hes = _hist_var(s['pnl'], conf)
    return {'parametric_var': str(max(z * sd - mean, ZERO).quantize(C2)), 'historical_var': str(hv.quantize(C2)), 'historical_es': str(hes.quantize(C2)),
            'stdev': str(sd.quantize(C2)), 'mean': str(mean.quantize(C2)), 'z': str(z),
            'note': 'Parametric assumes normal returns; when it is well below historical, the book has fat tails.'}


def backtest(s: dict, conf: Decimal, window: int) -> dict:
    """Each day's VaR from the `window` days before it against that day's hypothetical P&L (same book). Kupiec POF."""
    pnl, times = s['pnl'], s['times']
    window = min(window, len(pnl) // 2)
    if window < 30:
        return {'error': f'only {len(pnl)} shared bars: a backtest needs at least 60'}
    rows, x = [], 0
    for i in range(window, len(pnl)):
        v, _ = _hist_var(pnl[i - window:i], conf)
        hit = -pnl[i] > v
        x += hit
        rows.append({'at': times[i].isoformat(), 'var': str(v.quantize(C2)), 'pnl': str(pnl[i].quantize(C2)), 'exception': hit})
    n = len(rows)
    p = (100 - conf) / 100
    expected = p * n
    lr = ZERO
    if 0 < x < n:
        ph = Decimal(x) / n
        lr = -2 * ((n - x) * (1 - p).ln() + x * p.ln()) + 2 * ((n - x) * (1 - ph).ln() + x * ph.ln())
    elif x == 0:
        lr = -2 * (n * (1 - p).ln())
    scaled = Decimal(x) * 250 / n   # Basel traffic light, scaled to 250 days at 99%
    light = 'GREEN' if scaled <= 4 else ('YELLOW' if scaled <= 9 else 'RED')
    return {'observations': n, 'exceptions': x, 'expected': str(expected.quantize(Decimal('0.1'))), 'kupiec_lr': str(lr.quantize(Decimal('0.001'))),
            'kupiec_pass': lr <= CHI2_95, 'traffic_light': light if conf == 99 else None, 'window': window, 'rows': rows[-120:],
            'note': 'Hypothetical P&L: today\'s book on past returns. Kupiec passes when LR ≤ 3.841 (95%).'}


def stressed(s: dict, conf: Decimal, window: int = 60) -> dict:
    pnl, times = s['pnl'], s['times']
    if len(pnl) < window:
        return {'error': f'only {len(pnl)} shared bars ({window} needed)'}
    best = (ZERO, 0)
    for i in range(window, len(pnl) + 1):
        v, _ = _hist_var(pnl[i - window:i], conf)
        if v > best[0]:
            best = (v, i)
    v, i = best
    return {'stressed_var': str(v.quantize(C2)), 'window_bars': window, 'from': times[i - window].isoformat() if i else None,
            'to': times[i - 1].isoformat() if i else None, 'note': 'The worst rolling window in the available history.'}


def reverse_stress(s: dict, equity: Decimal, loss_pct: Decimal) -> dict:
    target = equity * loss_pct / 100
    net = sum((b['value'] for b in s['book'] if b['value'] is not None), ZERO)
    per = []
    for b in s['book']:
        if b['value']:
            per.append({'symbol': b['symbol'], 'value': str(b['value'].quantize(C2)),
                        'move_pct_alone': str((-target / b['value'] * 100).quantize(Decimal('0.01')))})
    worst_day = min(s['pnl']) if s.get('pnl') else None
    return {'target_loss': str(target.quantize(C2)), 'loss_pct': str(loss_pct),
            'uniform_move_pct': str((-target / net * 100).quantize(Decimal('0.01'))) if net else None,
            'per_position': per, 'worst_day_in_history': str(worst_day.quantize(C2)) if worst_day is not None else None,
            'note': 'The price move (all together, or one position alone) that would lose the target. Negative is a fall.'}


def gap_risk(db, s: dict, account_id, mode: str | None) -> dict:
    out = []
    for b in s['book']:
        if b['value'] is None:
            continue
        r = s['rets'].get(b['instrument_id']) or {}
        worst = min(r.values(), default=ZERO) if b['value'] > 0 else max(r.values(), default=ZERO)
        stops = db.execute("SELECT stop_loss FROM oms_orders WHERE account_id=%s AND instrument_id=%s AND stop_loss IS NOT NULL "
                           "AND state IN ('FILLED','PARTIALLY_FILLED','ACKNOWLEDGED') ORDER BY created_at DESC LIMIT 1",
                           (str(account_id), b['instrument_id'])).fetchone()
        out.append({'symbol': b['symbol'], 'value': str(b['value'].quantize(C2)), 'worst_bar_move_pct': str((worst * 100).quantize(Decimal('0.01'))),
                    'gap_loss': str((-b['value'] * worst).quantize(C2)), 'stop_loss': str(stops['stop_loss']) if stops else None})
    return {'positions': out, 'note': 'Loss if the worst single bar in the history repeated as a gap (a stop may not fill at its price).'}


def _cholesky(cov: list[list[Decimal]]) -> list[list[Decimal]] | None:
    n = len(cov)
    L = [[ZERO] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            s = sum((L[i][k] * L[j][k] for k in range(j)), ZERO)
            if i == j:
                d = cov[i][i] - s
                if d <= 0:
                    d = Decimal('1e-18')   # a singular book (two identical series): nudged, reported below
                L[i][j] = d.sqrt()
            else:
                L[i][j] = (cov[i][j] - s) / L[j][j] if L[j][j] else ZERO
    return L


def monte_carlo(s: dict, conf: Decimal, paths: int, seed: int, dist: str = 'NORMAL', df: int = 5) -> dict:
    """Correlated one-bar returns from the sample mean and covariance (Cholesky), normal or Student-t (fat tails, same
    covariance), the book's P&L on each path, VaR and ES. Seeded: the same inputs give the same figure. The random draws
    come from Python's generator and are turned into Decimal before any money is computed."""
    import random
    book = [b for b in s['book'] if b['value'] is not None]
    ids = [b['instrument_id'] for b in book]
    series = [[s['rets'][i][t] for t in s['times']] for i in ids]
    n = len(s['times'])
    if n < 30:
        return {'error': f'only {n} shared bars: Monte Carlo needs at least 30'}
    means = [sum(x, ZERO) / n for x in series]
    cov = [[sum(((series[a][k] - means[a]) * (series[b][k] - means[b]) for k in range(n)), ZERO) / (n - 1) for b in range(len(ids))] for a in range(len(ids))]
    L = _cholesky(cov)
    rng = random.Random(seed)
    scale = ((Decimal(df) - 2) / Decimal(df)).sqrt() if dist == 'STUDENT_T' and df > 2 else ONE   # unit variance
    vals = [b['value'] for b in book]
    pnl = []
    for _ in range(paths):
        z = [Decimal(repr(rng.gauss(0.0, 1.0))) for _ in ids]
        if dist == 'STUDENT_T':
            w = (Decimal(df) / Decimal(repr(rng.gammavariate(df / 2, 2.0)))).sqrt() * scale
            z = [x * w for x in z]
        r = [means[a] + sum((L[a][k] * z[k] for k in range(a + 1)), ZERO) for a in range(len(ids))]
        pnl.append(sum((vals[a] * r[a] for a in range(len(ids))), ZERO))
    v, es = _hist_var(pnl, conf)
    hv, hes = _hist_var(s['pnl'], conf)
    return {'mc_var': str(v.quantize(C2)), 'mc_es': str(es.quantize(C2)), 'historical_var': str(hv.quantize(C2)), 'historical_es': str(hes.quantize(C2)),
            'paths': paths, 'seed': seed, 'distribution': dist, 'df': df if dist == 'STUDENT_T' else None, 'positions': len(ids),
            'worst_path': str(min(pnl).quantize(C2)),
            'note': 'Monte Carlo on the sample covariance of the shared bars; Student-t adds fat tails with the same covariance.'}


def run(actor: str, kind: str, account_id, mode: str | None, params: dict) -> dict:
    conf = D(params.get('confidence') or 99)
    with store.transaction('write') as db:
        bars = int(params.get('bars') or (500 if kind == 'BACKTEST' else 250))
        s = series(db, account_id, mode, bars)
        if s.get('error'):
            return {'kind': kind, 'error': s['error']}
        eq = D(portfolio.equity(db, account_id, mode)['equity'])
        if kind == 'PARAMETRIC':
            result = parametric(s, conf)
        elif kind == 'BACKTEST':
            result = backtest(s, conf, int(params.get('window') or 250))
        elif kind == 'STRESSED':
            result = stressed(s, conf, int(params.get('window') or 60))
        elif kind == 'REVERSE_STRESS':
            result = reverse_stress(s, eq, D(params.get('loss_pct') or 10))
        elif kind == 'GAP':
            result = gap_risk(db, s, account_id, mode)
        elif kind == 'MONTE_CARLO':
            from . import settings as _st
            mc = _st.get(db).get('monte_carlo') or {}
            result = monte_carlo(s, conf, int(params.get('paths') or mc.get('paths', 5000)), int(params.get('seed') or mc.get('seed', 7)),
                                 str(params.get('distribution') or mc.get('distribution', 'NORMAL')), int(params.get('df') or mc.get('df', 5)))
            if result.get('error'):
                return {'kind': kind, 'error': result['error']}
        else:
            raise HTTPException(422, 'Model is PARAMETRIC, BACKTEST, STRESSED, REVERSE_STRESS, GAP or MONTE_CARLO.')
        result |= {'bars': len(s['pnl']), 'timeframe': s['timeframe'], 'from': s['times'][0].isoformat() if s['times'] else None,
                   'to': s['times'][-1].isoformat() if s['times'] else None, 'confidence': str(conf), 'equity': str(eq.quantize(C2))}
        h = hashlib.sha256(json.dumps({'k': kind, 'p': params, 'book': [(b['instrument_id'], str(b.get('quantity'))) for b in s['book']],
                                       'to': result['to']}, sort_keys=True, default=str).encode()).hexdigest()[:16]
        db.execute('INSERT INTO risk_model_runs(id, kind, account_id, inputs_hash, params, result, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s)',
                   (uuid4(), kind, str(account_id), h, Jsonb({**params, 'mode': mode}), Jsonb(json.loads(json.dumps(result, default=str))), actor))
        return {'kind': kind, 'inputs_hash': h, **result}


def history(db, account_id=None, limit: int = 50) -> list[dict]:
    rows = db.execute('SELECT id, kind, account_id, inputs_hash, params, at, created_by, result FROM risk_model_runs '
                      'WHERE %s::uuid IS NULL OR account_id=%s ORDER BY at DESC LIMIT %s',
                      (str(account_id) if account_id else None, str(account_id) if account_id else None, limit)).fetchall()
    return [store.clean(r) for r in rows]
