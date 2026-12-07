"""Strategy research beyond the backtest (1.30.0, SI-3/SI-9/SI-11/SI-12/SI-13/SI-21): robustness, regime fitness,
capacity, one research log and one leaderboard.

Why it exists: a backtest says what happened once. Leading desks ask how much of it survives — other parameter values,
noisier prices, higher costs, a reshuffled sequence of trades, unseen data (walk-forward), the number of trials behind
it (probability of backtest overfitting, deflated Sharpe) — in which market conditions it works, and how big it can
run before costs eat the edge. Every run is stored with its inputs hash; every trial counts.
Purpose: robustness(actor, backtest_id) → score 0–100 with its parts; regime(actor, backtest_id) → results by regime
cell and an allowed-regimes proposal; regime_now(db, deployment) (the live regime check); capacity(actor, strategy_id);
log(db, …) (every research run: backtests, optimisations, campaigns, scans, validations, robustness, regime, capacity);
leaderboard(db) (same metrics for every candidate, correlation to live strategies, admission tests).
Must never: place an order; write a backtest row for a variant (variants are replayed in memory and are not trials of
the user's search); use binary floating point for money (trade P&L and costs are Decimal; bar prices arrive as the
collector stored them).
Dependencies: trading.backtest / algorithms / overfit, intel.engine, stratintel.settings. Consumers: stratintel_api,
stratintel.gates, trading.signals (regime_now).
Architectural position: Stage 4, research engine.
"""
from __future__ import annotations

import hashlib
import json
import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import config_store as store
from ..intel import engine
from ..trading import algorithms, backtest
from ..trading.common import D, ZERO, instrument
from . import settings

C2 = Decimal('0.01')


def _bt(db, backtest_id) -> dict:
    r = db.execute('SELECT b.*, v.strategy_id FROM tr_backtests b LEFT JOIN cfg_strategy_versions v ON v.id=b.strategy_version_id WHERE b.id=%s',
                   (str(backtest_id),)).fetchone()
    if not r:
        raise HTTPException(404, 'Backtest not found.')
    return dict(r)


def _prepare(db, bt: dict) -> dict:
    bars, _ = backtest.load_bars(db, bt['account_id'], bt['broker_symbol'], bt['timeframe'], bt['range_from'], bt['range_to'])
    ins = instrument(db, bt['instrument_id']) if bt.get('instrument_id') else {}
    market = engine.market_of(db, bt['account_id'], bt['broker_symbol'])
    return {'bars': bars, 'ins': ins, 'market': market}


def _replay(prep: dict, bt: dict, params: dict | None = None, cost_mult: Decimal = Decimal(1), bars: list | None = None) -> dict:
    s = bt['settings'] or {}
    p = params or dict(bt['parameters'])
    b = bars or prep['bars']
    tf = bt['timeframe']
    custom = [d for d in engine.custom_definitions() if tf in (d.get('timeframes') or engine.TIMEFRAMES)]
    rows = engine.features(b, tf, custom, prep['market'])
    walk = algorithms.run(bt['algorithm'], p, b, rows)
    return backtest.simulate(b, walk, prep['ins'], D(s.get('quantity', 1)), int(int(s.get('spread_ticks', 0)) * cost_mult),
                             D(s.get('commission_per_lot', 0)) * cost_mult, D(s.get('starting_capital', 100000)), tf,
                             slippage_bps=D(s.get('slippage_bps', 0)) * cost_mult, fill_model=s.get('fill_model', 'NEXT_OPEN'),
                             latency_bars=int(s.get('latency_bars', 0)), lot_step=D(prep['ins'].get('quantity_step')) or None)


def _sharpe(m: dict) -> Decimal | None:
    return D(m.get('sharpe')) if m.get('sharpe') is not None else None


def _max_dd(pnls: list[Decimal]) -> Decimal:
    peak = eq = dd = ZERO
    for x in pnls:
        eq += x
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return dd


def _store(db, kind: str, actor: str, bt: dict | None, strategy_id, params: dict, result: dict) -> dict:
    h = hashlib.sha256(json.dumps({'k': kind, 'bt': str(bt['id']) if bt else None, 'p': params}, sort_keys=True, default=str).encode()).hexdigest()[:16]
    rid = uuid4()
    db.execute('INSERT INTO si_runs(id, kind, strategy_id, strategy_version_id, backtest_id, inputs_hash, params, result, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)',
               (rid, kind, str(strategy_id) if strategy_id else None, str(bt['strategy_version_id']) if bt and bt.get('strategy_version_id') else None,
                str(bt['id']) if bt else None, h, Jsonb(params), Jsonb(json.loads(json.dumps(result, default=str))), actor))
    if strategy_id:
        from . import cases
        cases.event(db, strategy_id, 'RESEARCH', actor, f'{kind.lower()} run', data={'run_id': str(rid), 'score': result.get('score')})
    return {'id': str(rid), 'inputs_hash': h, **result}


# ---------- robustness ----------

def robustness(actor: str, backtest_id: UUID) -> dict:
    with store.transaction('read') as db:
        bt = _bt(db, backtest_id)
        cfg = settings.get(db)['robustness']
        prep = _prepare(db, bt)
        opt = db.execute('SELECT robustness, overfit FROM tr_optimisations WHERE algorithm=%s AND account_id=%s AND broker_symbol=%s AND timeframe=%s '
                         'ORDER BY created_at DESC LIMIT 1', (bt['algorithm'], str(bt['account_id']), bt['broker_symbol'], bt['timeframe'])).fetchone()
    if len(prep['bars']) < 50:
        raise HTTPException(422, f"Only {len(prep['bars'])} bars of history for this backtest's period: robustness needs at least 50.")
    rng = random.Random(int(cfg['seed']))
    base = _replay(prep, bt)
    bm = base['metrics']
    base_sh = _sharpe(bm)
    base_net = D(bm['net_pnl'])
    parts: dict = {}
    # 1. Monte Carlo of trades (bootstrap): how often the same trades, drawn again, still make money; drawdown spread.
    pnls = [D(t['pnl']) for t in base['trades']]
    if len(pnls) >= 5:
        finals, dds = [], []
        for _ in range(int(cfg['mc_runs'])):
            draw = [pnls[rng.randrange(len(pnls))] for _ in pnls]
            finals.append(sum(draw, ZERO))
            dds.append(_max_dd(draw))
        finals.sort()
        dds.sort()
        p_profit = Decimal(sum(1 for f in finals if f > 0)) / len(finals)
        parts['mc'] = {'score': int(p_profit * 100), 'p_profit': str(p_profit.quantize(Decimal('0.001'))),
                       'p5_final': str(finals[len(finals) // 20].quantize(C2)), 'p95_drawdown': str(dds[len(dds) * 19 // 20].quantize(C2)),
                       'base_drawdown': str(_max_dd(pnls).quantize(C2)), 'runs': len(finals)}
    # 2. Noise: prices disturbed by a fraction of the spread (or a basis point), the strategy re-run.
    tick = D(prep['ins'].get('tick_size')) or Decimal('0.00001')
    spread = max(D((bt['settings'] or {}).get('spread_ticks', 0)), Decimal(1)) * tick * D(cfg['noise_spread_mult'])
    noisy = []
    for _ in range(int(cfg['noise_runs'])):
        bars = []
        for b in prep['bars']:
            e = Decimal(repr(rng.gauss(0.0, 1.0))) * spread
            bars.append({**b, **{k: float(D(b[k]) + e) for k in ('open', 'high', 'low', 'close')}})
        s = _sharpe(_replay(prep, bt, bars=bars)['metrics'])
        if s is not None:
            noisy.append(s)
    if noisy and base_sh and base_sh > 0:
        noisy.sort()
        keep = noisy[len(noisy) // 2] / base_sh
        parts['noise'] = {'score': max(0, min(100, int(keep * 100))), 'median_sharpe': str(noisy[len(noisy) // 2]), 'base_sharpe': str(base_sh),
                          'runs': len(noisy), 'noise_price': str(spread)}
    # 3. Cost stress: every cost multiplied.
    stressed = D(_replay(prep, bt, cost_mult=D(cfg['cost_mult']))['metrics']['net_pnl'])
    parts['cost'] = {'score': 100 if base_net > 0 and stressed > 0 and stressed >= base_net / 2 else (60 if stressed > 0 else 0),
                     'net_base': str(base_net), 'net_stressed': str(stressed), 'cost_mult': str(cfg['cost_mult'])}
    # 4. Parameter sensitivity: each numeric parameter ± pct; a plateau keeps its Sharpe.
    pct = Decimal(int(cfg['sensitivity_pct'])) / 100
    model = algorithms.ALGORITHMS[bt['algorithm']]['model']
    variants = []
    for k, v in (bt['parameters'] or {}).items():
        if isinstance(v, bool) or not isinstance(v, (int, float, str)) or k in ('timeframe',):
            continue
        try:
            x = Decimal(str(v))
        except ArithmeticError:
            continue
        for f in (1 - pct, 1 + pct):
            nv = x * f
            p = dict(bt['parameters'])
            p[k] = int(nv.to_integral_value()) if isinstance(v, int) else str(nv)
            try:
                p = model.model_validate(p).model_dump(mode='json')
            except Exception:  # noqa: BLE001 - an invalid variant is skipped (for example fast >= slow)
                continue
            s = _sharpe(_replay(prep, bt, params=p)['metrics'])
            variants.append({'parameter': k, 'value': p[k], 'sharpe': str(s) if s is not None else None})
    vs = [D(x['sharpe']) for x in variants if x['sharpe'] is not None]
    if vs and base_sh and base_sh > 0:
        vs.sort()
        keep = vs[len(vs) // 2] / base_sh
        parts['sensitivity'] = {'score': max(0, min(100, int(keep * 100))), 'variants': variants, 'worst_sharpe': str(vs[0])}
    # 5–7. Walk-forward efficiency, PBO (latest optimisation of this rule on this source), deflated Sharpe (this backtest).
    if opt and opt['robustness'] and opt['robustness'].get('efficiency_pct') is not None:
        parts['wfe'] = {'score': max(0, min(100, int(D(opt['robustness']['efficiency_pct'])))), 'efficiency_pct': opt['robustness']['efficiency_pct'],
                        'verdict': opt['robustness'].get('verdict')}
    if opt and opt['overfit'] and opt['overfit'].get('pbo') is not None:
        parts['pbo'] = {'score': int((1 - D(opt['overfit']['pbo'])) * 100), 'pbo': opt['overfit']['pbo']}
    ov = (bt['metrics'] or {}).get('overfit') or {}
    if ov.get('dsr') is not None:
        parts['dsr'] = {'score': int(D(ov['dsr']) * 100), 'dsr': ov['dsr'], 'trials': ov.get('trials')}
    # Minimum backtest length (Bailey et al.): ≈ 2·ln(N) / SR² years for N trials at an annual Sharpe SR.
    trials = int(ov.get('trials') or 1)
    min_btl = None
    if bm.get('sharpe') and D(bm['sharpe']) > 0:
        min_btl = (2 * Decimal(max(trials, 2)).ln() / (D(bm['sharpe']) ** 2)).quantize(Decimal('0.01'))
    years = Decimal((bt['range_to'] - bt['range_from']).days) / Decimal(365)
    weights = cfg['weights']
    have = {k: v for k, v in parts.items() if k in weights}
    total_w = sum(int(weights[k]) for k in have)
    score = int(sum(Decimal(have[k]['score']) * int(weights[k]) for k in have) / total_w) if total_w else 0
    result = {'score': score, 'parts': parts, 'missing': [k for k in weights if k not in have], 'base': {'sharpe': bm.get('sharpe'), 'net_pnl': bm['net_pnl'],
              'trades': bm['trades']}, 'min_backtest_years': str(min_btl) if min_btl is not None else None, 'data_years': str(years.quantize(C2)),
              'enough_history': (years >= min_btl) if min_btl is not None else None,
              'note': 'Score = weighted parts that could be measured; missing parts (no optimisation run yet) are listed, not guessed.'}
    with store.transaction('write') as db:
        return _store(db, 'ROBUSTNESS', actor, bt, bt.get('strategy_id'), {'seed': cfg['seed'], 'mc_runs': cfg['mc_runs']}, result)


# ---------- regime ----------

def _atr(bars: list[dict], n: int = 14) -> list[Decimal | None]:
    out, trs = [], []
    for i, b in enumerate(bars):
        h, lo, c0 = D(b['high']), D(b['low']), D(bars[i - 1]['close']) if i else D(b['close'])
        trs.append(max(h - lo, abs(h - c0), abs(lo - c0)))
        out.append(sum(trs[-n:], ZERO) / n if len(trs) >= n else None)
    return out


def _ema(vals: list[Decimal], n: int) -> list[Decimal]:
    k = Decimal(2) / (n + 1)
    out, e = [], None
    for v in vals:
        e = v if e is None else e + k * (v - e)
        out.append(e)
    return out


def classify(bars: list[dict], trend_threshold: Decimal = Decimal(1)) -> list[dict]:
    """Per bar: trend (TREND_UP / TREND_DOWN / RANGE by |EMA20 − EMA50| against ATR14), volatility tercile (ATR %),
    session (UTC hour). Deterministic from the bars alone."""
    closes = [D(b['close']) for b in bars]
    e20, e50, atr = _ema(closes, 20), _ema(closes, 50), _atr(bars)
    pct = [(a / c * 100) if a is not None and c else None for a, c in zip(atr, closes)]
    known = sorted(p for p in pct if p is not None)
    lo_cut = known[len(known) // 3] if known else None
    hi_cut = known[2 * len(known) // 3] if known else None
    out = []
    for i, b in enumerate(bars):
        a = atr[i]
        if a is None or not a:
            trend = 'UNKNOWN'
        else:
            gap = (e20[i] - e50[i]) / a
            trend = 'TREND_UP' if gap > trend_threshold else ('TREND_DOWN' if gap < -trend_threshold else 'RANGE')
        p = pct[i]
        vol = 'UNKNOWN' if p is None else ('LOW' if p <= lo_cut else ('HIGH' if p > hi_cut else 'NORMAL'))
        hour = b['bar_time'].astimezone(timezone.utc).hour
        session = 'ASIA' if hour < 7 else ('EUROPE' if hour < 13 else ('US' if hour < 21 else 'LATE'))
        out.append({'t': b['bar_time'], 'trend': trend, 'vol': vol, 'session': session, 'cell': f'{trend}|{vol}'})
    return out


def regime(actor: str, backtest_id: UUID) -> dict:
    with store.transaction('read') as db:
        bt = _bt(db, backtest_id)
        cfg = settings.get(db)['regime']
        prep = _prepare(db, bt)
        events = [e['at'] for e in db.execute("SELECT at FROM intel_events WHERE at BETWEEN %s AND %s AND upper(coalesce(impact,'')) = 'HIGH'",
                                              (bt['range_from'], bt['range_to'])).fetchall()]
    if len(prep['bars']) < 60:
        raise HTTPException(422, 'Regime fitness needs at least 60 bars.')
    cls = classify(prep['bars'], D(cfg['trend_threshold']))
    by_time = {c['t']: c for c in cls}
    times = [c['t'] for c in cls]
    import bisect
    win = timedelta(minutes=int(cfg['event_minutes']))
    cells: dict = {}
    for t in (bt['trades'] or []):
        et = datetime.fromisoformat(t['entry_time'])
        i = max(0, bisect.bisect_right(times, et) - 1)
        c = by_time[times[i]]
        ev = 'EVENT' if any(abs((et - e).total_seconds()) <= win.total_seconds() for e in events) else 'NO_EVENT'
        for key in (c['cell'], f"session:{c['session']}", f'event:{ev}'):
            x = cells.setdefault(key, {'cell': key, 'trades': 0, 'wins': 0, 'pnl': ZERO})
            x['trades'] += 1
            x['wins'] += 1 if D(t['pnl']) > 0 else 0
            x['pnl'] += D(t['pnl'])
    coverage: dict = {}
    for c in cls:
        coverage[c['cell']] = coverage.get(c['cell'], 0) + 1
    rows, allowed, thin = [], [], []
    for x in sorted(cells.values(), key=lambda r: r['cell']):
        avg = x['pnl'] / x['trades']
        rows.append({**x, 'pnl': str(x['pnl'].quantize(C2)), 'avg': str(avg.quantize(C2)), 'win_rate': round(100 * x['wins'] / x['trades'], 1),
                     'bars_share_pct': round(100 * coverage.get(x['cell'], 0) / len(cls), 1) if '|' in x['cell'] else None})
        if '|' in x['cell']:
            if x['trades'] < int(cfg['min_trades_cell']):
                thin.append(x['cell'])
            elif avg > 0:
                allowed.append(x['cell'])
    result = {'cells': rows, 'proposed_allowed': allowed, 'too_few_trades': thin,
              'coverage': {k: round(100 * v / len(cls), 1) for k, v in sorted(coverage.items())},
              'note': 'Trend from EMA20 − EMA50 against ATR14; volatility by tercile of ATR % in this period; sessions in UTC; events = high-impact calendar items.'}
    with store.transaction('write') as db:
        return _store(db, 'REGIME', actor, bt, bt.get('strategy_id'), {'trend_threshold': cfg['trend_threshold']}, result)


def regime_now(db, dep: dict) -> dict | None:
    """The current regime cell of a deployment's instrument (closed bars of its timeframe), or None when unknown."""
    from ..trading.common import data_source
    src = data_source(db, dep)
    if not src:
        return None
    tf = dep.get('timeframe') or (dep.get('parameters') or {}).get('timeframe') or 'H1'
    end = datetime.now(timezone.utc)
    bars, _ = backtest.load_bars(db, src[0], src[1], tf, end - timedelta(minutes=int(engine.MINUTES.get(tf, 60)) * 300), end)
    if len(bars) < 60:
        return None
    cfg = settings.get(db)['regime']
    return classify(bars[-200:], D(cfg['trend_threshold']))[-1]


def live_check(db, dep: dict, case: dict | None) -> tuple[str, str] | None:
    """('REFUSE' | 'WARN', reason) when the case lists allowed regimes and the current cell is not one; None = pass."""
    if not case or not case.get('allowed_regimes'):
        return None
    mode = settings.mode_of(db, case)
    action = settings.get(db)['regime']['check'].get(mode, 'WARN')
    if action == 'OFF':
        return None
    now = regime_now(db, dep)
    if now is None:
        return (action, 'REGIME_UNKNOWN: not enough closed bars to tell the current regime') if action == 'REFUSE' else None
    allowed = set(case['allowed_regimes'])
    if now['cell'] in allowed or f"{now['trend']}|*" in allowed or f"*|{now['vol']}" in allowed:
        return None
    return action, f"REGIME_NOT_ALLOWED: the market is {now['trend'].lower().replace('_', ' ')} with {now['vol'].lower()} volatility; " \
                   f"this strategy is allowed in {', '.join(sorted(allowed))[:200]}"


# ---------- capacity ----------

def capacity(actor: str, strategy_id: UUID) -> dict:
    """Slippage paid against order size (own fills), the book's slippage for larger sizes (depth), and the cost at which
    the average trade of the latest backtest breaks even."""
    from ..riskintel import depth
    with store.transaction('read') as db:
        deps = db.execute("SELECT d.id, d.account_id, d.instrument_id, i.symbol, i.contract_size FROM cfg_deployments d JOIN cfg_instruments i ON i.id=d.instrument_id "
                          'WHERE d.strategy_id=%s', (str(strategy_id),)).fetchall()
        bt = db.execute('SELECT b.* FROM tr_backtests b JOIN cfg_strategy_versions v ON v.id=b.strategy_version_id WHERE v.strategy_id=%s '
                        'ORDER BY b.created_at DESC LIMIT 1', (str(strategy_id),)).fetchone()
        per = []
        for d in deps:
            fills = db.execute('SELECT quantity, slippage FROM oms_fills WHERE deployment_id=%s AND slippage IS NOT NULL ORDER BY at DESC LIMIT 500',
                               (str(d['id']),)).fetchall()
            buckets: dict = {}
            for f in fills:
                q = D(f['quantity'])
                key = 'small' if q <= Decimal('0.1') else ('medium' if q <= 1 else 'large')
                b = buckets.setdefault(key, [ZERO, 0])
                b[0] += abs(D(f['slippage']))
                b[1] += 1
            book = depth.latest(db, d['account_id'], d['instrument_id'])
            cs = D(d['contract_size']) or Decimal(1)
            walk = []
            if book:
                base_q = D((bt['settings'] or {}).get('quantity', 1)) if bt else Decimal(1)
                for mult in (1, 2, 5, 10, 25):
                    w = depth.walk(book, 'BUY', base_q * mult * cs)
                    walk.append({'size_x': mult, 'slippage_bps': w['slippage_bps'], 'unfilled': w['unfilled']})
            per.append({'symbol': d['symbol'], 'fills': len(fills),
                        'slippage_by_size': {k: str((v[0] / v[1]).quantize(Decimal('0.000001'))) for k, v in buckets.items()},
                        'depth_walk': walk or None})
    breakeven = None
    if bt and bt['trades']:
        tr = bt['trades']
        notional = sum((D(t['entry']) * D(t['quantity']) for t in tr), ZERO) / len(tr)
        avg = sum((D(t['pnl']) for t in tr), ZERO) / len(tr)
        if notional > 0:
            breakeven = {'avg_trade': str(avg.quantize(C2)), 'avg_notional_per_unit': str(notional.quantize(C2)),
                         'extra_cost_bps_to_break_even': str((avg / notional * 10000).quantize(C2))}
    result = {'per_instrument': per, 'break_even': breakeven,
              'note': 'Capacity ends where the slippage of a larger size (depth walk) reaches the break-even cost; no depth = only own fills.'}
    for p in per:
        if breakeven and p['depth_walk']:
            lim = D(breakeven['extra_cost_bps_to_break_even']) / 2
            ok = [w['size_x'] for w in p['depth_walk'] if w['slippage_bps'] is not None and D(w['slippage_bps']) <= lim and D(w['unfilled']) == 0]
            p['capacity_x'] = max(ok) if ok else 0
    with store.transaction('write') as db:
        return _store(db, 'CAPACITY', actor, None, strategy_id, {}, result)


# ---------- the research log and the leaderboard ----------

def log(db, strategy_id=None, limit: int = 300) -> list[dict]:
    """Every research run, newest first, one shape: kind, what, when, who, headline result."""
    sid = str(strategy_id) if strategy_id else None
    rows = []
    for r in db.execute("""SELECT b.id, b.created_at, b.created_by, b.algorithm, b.broker_symbol, b.timeframe, b.metrics, v.strategy_id, s.code
                           FROM tr_backtests b LEFT JOIN cfg_strategy_versions v ON v.id=b.strategy_version_id LEFT JOIN cfg_strategies s ON s.id=v.strategy_id
                           WHERE %s::uuid IS NULL OR v.strategy_id=%s ORDER BY b.created_at DESC LIMIT %s""", (sid, sid, limit)).fetchall():
        m = r['metrics'] or {}
        rows.append({'kind': 'BACKTEST', 'id': str(r['id']), 'at': r['created_at'], 'by': r['created_by'], 'strategy': r['code'] or r['algorithm'],
                     'what': f"{r['broker_symbol']} {r['timeframe']}", 'headline': f"{m.get('trades')} trades · net {m.get('net_pnl')} · Sharpe {m.get('sharpe')}",
                     'trial': ((m.get('overfit') or {}).get('trials'))})
    if not sid:
        for r in db.execute('SELECT id, created_at, created_by, algorithm, broker_symbol, timeframe, robustness, overfit, jsonb_array_length(results) AS n '
                            'FROM tr_optimisations ORDER BY created_at DESC LIMIT %s', (limit,)).fetchall():
            rows.append({'kind': 'OPTIMISE', 'id': str(r['id']), 'at': r['created_at'], 'by': r['created_by'], 'strategy': r['algorithm'],
                         'what': f"{r['broker_symbol']} {r['timeframe']}", 'headline': f"{r['n']} combinations · PBO {(r['overfit'] or {}).get('pbo')} · "
                         f"walk-forward {(r['robustness'] or {}).get('verdict', '–')}", 'trial': r['n']})
        for r in db.execute("SELECT id, created_at, created_by, status FROM research_campaigns ORDER BY created_at DESC LIMIT %s", (limit,)).fetchall():
            rows.append({'kind': 'CAMPAIGN', 'id': str(r['id']), 'at': r['created_at'], 'by': r['created_by'], 'strategy': 'campaign', 'what': '',
                         'headline': r['status'].lower(), 'trial': None})
        for r in db.execute("SELECT id, created_at, operator, mode, status FROM studio_scan_runs ORDER BY created_at DESC LIMIT %s", (limit,)).fetchall():
            rows.append({'kind': 'SCAN', 'id': str(r['id']), 'at': r['created_at'], 'by': r['operator'], 'strategy': f"{r['mode']} scan", 'what': '',
                         'headline': r['status'].lower(), 'trial': None})
        for r in db.execute('SELECT id, created_at, created_by, intelligence, subject FROM intel_validations ORDER BY created_at DESC LIMIT %s', (limit,)).fetchall():
            rows.append({'kind': 'VALIDATION', 'id': str(r['id']), 'at': r['created_at'], 'by': r['created_by'], 'strategy': r['subject'],
                         'what': r['intelligence'].lower(), 'headline': 'validation', 'trial': None})
    for r in db.execute('SELECT r.id, r.kind, r.created_at, r.created_by, r.result, s.code FROM si_runs r LEFT JOIN cfg_strategies s ON s.id=r.strategy_id '
                        'WHERE %s::uuid IS NULL OR r.strategy_id=%s ORDER BY r.created_at DESC LIMIT %s', (sid, sid, limit)).fetchall():
        res = r['result'] or {}
        head = f"score {res.get('score')}" if r['kind'] == 'ROBUSTNESS' else (
            f"allowed {', '.join(res.get('proposed_allowed') or []) or 'none yet'}" if r['kind'] == 'REGIME' else r['kind'].lower())
        rows.append({'kind': r['kind'], 'id': str(r['id']), 'at': r['created_at'], 'by': r['created_by'], 'strategy': r['code'] or '', 'what': '',
                     'headline': head, 'trial': None})
    rows.sort(key=lambda x: x['at'], reverse=True)
    return [{**x, 'at': x['at'].isoformat()} for x in rows[:limit]]


def _daily(equity: list[dict]) -> dict[str, Decimal]:
    by: dict = {}
    for p in equity or []:
        by[p['t'][:10]] = D(p['equity'])
    days = sorted(by)
    return {d: (by[d] / by[p] - 1) for p, d in zip(days, days[1:]) if by[p]}


def _corr(a: dict, b: dict) -> Decimal | None:
    keys = sorted(set(a) & set(b))
    if len(keys) < 20:
        return None
    xa, xb = [a[k] for k in keys], [b[k] for k in keys]
    ma, mb = sum(xa, ZERO) / len(xa), sum(xb, ZERO) / len(xb)
    cov = sum(((x - ma) * (y - mb) for x, y in zip(xa, xb)), ZERO)
    va, vb = sum(((x - ma) ** 2 for x in xa), ZERO), sum(((y - mb) ** 2 for y in xb), ZERO)
    return (cov / (va * vb).sqrt()).quantize(Decimal('0.001')) if va > 0 and vb > 0 else None


def leaderboard(db) -> dict:
    """The latest backtest of every strategy version, the same metrics side by side, the latest robustness score, the
    correlation with LIVE strategies' backtests, and the admission tests of the effective mode."""
    mode = settings.get(db)['mode']
    t = settings.thresholds(db, mode)
    rows = db.execute("""SELECT DISTINCT ON (b.strategy_version_id) b.id, b.strategy_version_id, b.metrics, b.equity, b.broker_symbol, b.timeframe,
                                b.range_from, b.range_to, b.settings, v.number, v.state, s.id AS strategy_id, s.code, c.stage
                         FROM tr_backtests b JOIN cfg_strategy_versions v ON v.id=b.strategy_version_id JOIN cfg_strategies s ON s.id=v.strategy_id
                         LEFT JOIN si_cases c ON c.strategy_id=s.id ORDER BY b.strategy_version_id, b.created_at DESC""").fetchall()
    live = {str(r['strategy_version_id']): _daily(r['equity']) for r in rows if r['stage'] == 'LIVE'}
    out = []
    for r in rows:
        m = r['metrics'] or {}
        rob = db.execute("SELECT result->>'score' AS s FROM si_runs WHERE kind='ROBUSTNESS' AND backtest_id=%s ORDER BY created_at DESC LIMIT 1",
                         (r['id'],)).fetchone()
        mine = _daily(r['equity'])
        corrs = [c for k, v in live.items() if k != str(r['strategy_version_id']) for c in [_corr(mine, v)] if c is not None]
        worst = max(corrs, default=None)
        costs = (r['settings'] or {}).get('cost_model') == 'SCHEDULE' or D((r['settings'] or {}).get('commission_per_lot', 0)) > 0 \
            or int((r['settings'] or {}).get('spread_ticks', 0)) > 0 or (r['settings'] or {}).get('slippage_model') not in (None, 'NONE')
        tests = {'trades': (m.get('trades') or 0) >= int(t['min_trades']), 'after_costs': costs and D(m.get('net_pnl')) > 0,
                 'robustness': rob is not None and int(rob['s']) >= int(t['robustness_min']),
                 'correlation': worst is None or worst < D(t['corr_warn'])}
        out.append({'backtest_id': str(r['id']), 'strategy_id': str(r['strategy_id']), 'strategy': r['code'], 'version': r['number'], 'state': r['state'],
                    'stage': r['stage'], 'symbol': r['broker_symbol'], 'timeframe': r['timeframe'], 'trades': m.get('trades'), 'net_pnl': m.get('net_pnl'),
                    'sharpe': m.get('sharpe'), 'max_drawdown_pct': m.get('max_drawdown_pct'), 'profit_factor': m.get('profit_factor'),
                    'dsr': (m.get('overfit') or {}).get('dsr'), 'robustness': int(rob['s']) if rob else None,
                    'max_corr_to_live': str(worst) if worst is not None else None, 'tests': tests, 'admitted': all(tests.values())})
    out.sort(key=lambda x: (x['admitted'], D(x['sharpe'] or 0)), reverse=True)
    return {'mode': mode, 'thresholds': t, 'items': out}
