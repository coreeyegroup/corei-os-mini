"""Decision indicator (release 0.87.0): the desk's decision recipe replayed bar by bar, so the chart draws every plan itself.

Why it exists: the Decision board answers "what now" for one bar; a trader also needs to see, on the chart, every place the
same recipe would have entered, where its stop and targets were, and how each one ended — drawn automatically, never by
hand. Comparable tools draw a position box only when the user places it (TradingView long/short tool, MT5 SL/TP lines);
here the recipe itself places them, so the picture is the decision logic, not a drawing.
Purpose:
  - trace(): on closed bars, one position at a time — when |score| reaches the gate (and agreement, reward-to-risk and the
    program's own allow_buy / allow_sell hold) an entry opens with the same plan() the board uses (entry, stop, two targets,
    from levels at that bar only); it ends at target 2, the stop, or after horizon_bars. A bar that touches the stop and a
    target counts as the stop (conservative). A LEVEL entry waits for price to reach it within the horizon, else NOT_FILLED.
    Returns the trades, their statistics, the score series for the chart window and the decision on the last closed bar.
  - provisional: the same recipe on the forming bar (built from the M1 bars after the last closed bar) — shown on the chart
    and in Processing as provisional; it is never recorded and never reaches an order.
Must never: send, size or approve an order; record anything; use a bar the decision could not have seen (levels and pivots are
computed from the bars up to the entry bar; the previous day is the last completed day); carry prices in float (plan prices
are Decimals on the tick; R and rates are statistics).
Dependencies: trading.execution_intel (Profile, inputs, series, fuse, levels, plan), trading.ideas, intel.engine.
Consumers: trading_api POST /api/trading/decision/trace, desk_flow (live engine), the chart's Decision indicator.
Architectural position: read model over Stage 5 (decision), drawn on the Stage 1 chart.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from ..intel import engine
from . import execution_intel as ei
from .common import D, instrument, quantize

MAX_TRADES = 400


def _forming(db, account_id, symbol: str, tf: str, last_closed: dict, market, as_of: datetime) -> dict | None:
    """The bar now forming on tf: the M1 bars after the last closed bar's end, aggregated (open first, high/low extremes, close last)."""
    end = engine.bar_end(last_closed['bar_time'], tf, market)
    m1 = db.execute("""SELECT bar_time, open, high, low, close, volume FROM md_bars WHERE account_id=%s AND broker_symbol=%s AND timeframe='M1'
                       AND bar_time >= %s AND bar_time < %s ORDER BY bar_time LIMIT 1500""",
                    (str(account_id), symbol, end, min(as_of, engine.bar_end(end, tf, market)))).fetchall()
    if not m1:
        return None
    return {'bar_time': end, 'open': m1[0]['open'], 'high': max(r['high'] for r in m1), 'low': min(r['low'] for r in m1),
            'close': m1[-1]['close'], 'volume': sum((r['volume'] or 0) for r in m1), 'm1_bars': len(m1)}


def _gate(p: ei.Profile, x, side: str, i: int) -> bool:
    if isinstance(x, ei.Program):
        g = x.values.get('allow_buy' if side == 'BUY' else 'allow_sell')
        return g is None or g[i] is True
    return True


def _plan_at(bars, rows, i: int, side: str, p: ei.Profile, daily: list[dict], tick: Decimal, market, as_of: datetime) -> dict:
    atr = rows[i].get('atr14')
    if not atr:
        return {}
    end = min(as_of, engine.bar_end(bars[i]['bar_time'], p.timeframe, market))
    prev = bars[:i] if p.timeframe == 'D1' else [d for d in daily if engine.bar_end(d['bar_time'], 'D1', market) <= end]
    lv = ei.levels(bars[:i + 1], rows[:i + 1], p, prev, tick)
    return ei.plan(side, quantize(D(str(bars[i]['close'])), tick), atr, lv, p, tick)


def _s(v) -> str | None:
    return None if v is None else str(v)


def trace(db, p: ei.Profile, account_id: UUID, symbol: str, instrument_id: UUID | None = None, *, since: datetime | None = None,
          provisional: bool = False, replay: bool = True) -> dict:
    """replay=False: only the decision on the last closed bar (and the provisional one) — what live Processing needs."""
    x = ei.check_formula(p)
    market = engine.market_of(db, str(account_id), symbol)
    as_of = datetime.now(timezone.utc)
    bars, rows, s, notes = ei.inputs(db, p, account_id, symbol, market, as_of)
    ins = instrument(db, instrument_id) if instrument_id else {}
    tick = D(ins.get('tick_size')) if ins.get('tick_size') else Decimal('0.00001')
    n = len(bars)
    if isinstance(x, ei.Program):
        x.prepare(s, n)
    fused = [ei.fuse(p, s, i, x) for i in range(n)]
    daily = ei._closed_history(db, account_id, symbol, 'D1', market, as_of) if p.timeframe != 'D1' else bars
    trades: list[dict] = []
    t: dict | None = None

    def close(j: int, outcome: str, price: Decimal):
        buy = t['side'] == 'BUY'
        r = (price - t['entry']) / t['risk'] * (1 if buy else -1) if t['filled'] else Decimal(0)
        t.update(exit_at=bars[j]['bar_time'], exit_price=price, outcome=outcome, r=round(float(r), 2), bars_held=j - t['i'])
        trades.append(t)

    for i in range(ei.MIN_BARS if replay else n, n):
        b = bars[i]
        if t:
            buy, hi, lo = t['side'] == 'BUY', D(str(b['high'])), D(str(b['low']))
            if not t['filled']:
                if (lo <= t['entry']) if buy else (hi >= t['entry']):
                    t['filled'], t['filled_at'] = True, b['bar_time']
                elif i - t['i'] >= p.horizon_bars:
                    close(i, 'NOT_FILLED', t['entry'])
                    t = None
                    continue
            if t and t['filled']:
                stop_hit = (lo <= t['stop']) if buy else (hi >= t['stop'])
                t2_hit = (hi >= t['target2']) if buy else (lo <= t['target2'])
                t1_hit = (hi >= t['target1']) if buy else (lo <= t['target1'])
                if stop_hit:
                    close(i, 'STOP', t['stop'])
                    t = None
                elif t2_hit:
                    t['t1_at'] = t['t1_at'] or b['bar_time']
                    close(i, 'TARGET2', t['target2'])
                    t = None
                else:
                    if t1_hit and not t['t1_at']:
                        t['t1_at'] = b['bar_time']
                    if i - t['i'] >= p.horizon_bars:
                        close(i, 'EXPIRED', quantize(D(str(b['close'])), tick))
                        t = None
            continue
        sc, agree = fused[i]
        side = 'BUY' if sc is not None and sc >= p.min_score else 'SELL' if sc is not None and sc <= -p.min_score else None
        if not side or agree < p.min_agreement or not _gate(p, x, side, i):
            continue
        pl = _plan_at(bars, rows, i, side, p, daily, tick, market, as_of)
        if not pl or Decimal(str(pl['rr'])) < D(p.min_rr):
            continue
        t = {'i': i, 'at': b['bar_time'], 'side': side, 'score': round(sc, 1), 'agreement': agree, 'entry': pl['entry'], 'entry_from': pl['entry_from'],
             'stop': pl['stop'], 'stop_from': pl['stop_from'], 'target1': pl['target1'], 'target1_from': pl['target1_from'],
             'target2': pl['target2'], 'target2_from': pl['target2_from'], 'risk': pl['risk'], 'rr': pl['rr'],
             'filled': pl['entry'] == quantize(D(str(b['close'])), tick), 'filled_at': None, 't1_at': None}
        if t['filled']:
            t['filled_at'] = b['bar_time']
    if t:   # still open on the last closed bar
        last = quantize(D(str(bars[-1]['close'])), tick)
        buy = t['side'] == 'BUY'
        t.update(exit_at=None, exit_price=None, outcome='OPEN' if t['filled'] else 'WAITING',
                 r=round(float((last - t['entry']) / t['risk'] * (1 if buy else -1)), 2) if t['filled'] else 0.0, bars_held=n - 1 - t['i'])
        trades.append(t)
    done = [x_ for x_ in trades if x_['outcome'] in ('STOP', 'TARGET2', 'EXPIRED')]
    stats = {'trades': len(done), 'target1_rate': round(100 * sum(1 for x_ in done if x_['t1_at']) / len(done), 1) if done else None,
             'win_rate': round(100 * sum(1 for x_ in done if x_['r'] > 0) / len(done), 1) if done else None,
             'avg_r': round(sum(x_['r'] for x_ in done) / len(done), 2) if done else None,
             'stops': sum(1 for x_ in done if x_['outcome'] == 'STOP'), 'targets': sum(1 for x_ in done if x_['outcome'] == 'TARGET2'),
             'expired': sum(1 for x_ in done if x_['outcome'] == 'EXPIRED'), 'not_filled': sum(1 for x_ in trades if x_['outcome'] == 'NOT_FILLED')}
    shown = [x_ for x_ in trades if since is None or x_['outcome'] in ('OPEN', 'WAITING') or (x_['exit_at'] or x_['at']) >= since][-MAX_TRADES:]
    sc, agree = fused[-1]
    now_side = 'BUY' if sc is not None and sc >= p.min_score else 'SELL' if sc is not None and sc <= -p.min_score else None
    look = now_side or ('BUY' if (sc or 0) >= 0 else 'SELL')
    out = {
        'symbol': symbol, 'timeframe': p.timeframe, 'bars': n, 'method': p.method, 'min_score': p.min_score, 'notes': notes,
        'trades': [_row(x_) for x_ in shown], 'stats': stats,
        'scores': [{'t': bars[i]['bar_time'].isoformat(), 'score': None if fused[i][0] is None else round(fused[i][0], 1)}
                   for i in range(n) if since is None or bars[i]['bar_time'] >= since],
        'confirmed': {'bar_time': bars[-1]['bar_time'].isoformat(), 'score': None if sc is None else round(sc, 1), 'agreement': agree,
                      'decision': now_side or 'WAIT', 'plan': _plan(_plan_at(bars, rows, n - 1, look, p, daily, tick, market, as_of)), 'side_considered': look},
        'provisional': None,
        'gates': 'score, agreement, reward-to-risk and program gates are replayed; the measured-odds gate and the AI apply live only',
    }
    if provisional:
        f = _forming(db, account_id, symbol, p.timeframe, bars[-1], market, as_of)
        if f:
            b2 = bars + [f]
            r2 = engine.features(b2, p.timeframe, None, market)
            s2, _ = ei.series(db, p, account_id, symbol, market, b2, r2, as_of)
            if isinstance(x, ei.Program):
                x.prepare(s2, len(b2))
            sc2, ag2 = ei.fuse(p, s2, len(b2) - 1, x)
            side2 = 'BUY' if sc2 is not None and sc2 >= p.min_score else 'SELL' if sc2 is not None and sc2 <= -p.min_score else None
            look2 = side2 or ('BUY' if (sc2 or 0) >= 0 else 'SELL')
            out['provisional'] = {'bar_time': f['bar_time'].isoformat(), 'm1_bars': f['m1_bars'], 'close': _s(f['close']),
                                  'score': None if sc2 is None else round(sc2, 1), 'agreement': ag2, 'decision': side2 or 'WAIT',
                                  'plan': _plan(_plan_at(b2, r2, len(b2) - 1, look2, p, daily, tick, market, as_of)), 'side_considered': look2}
    return out


def _plan(pl: dict) -> dict | None:
    if not pl:
        return None
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in pl.items()}


def _row(t: dict) -> dict:
    iso = lambda v: v.isoformat() if v else None
    return {'at': iso(t['at']), 'side': t['side'], 'score': t['score'], 'agreement': t['agreement'],
            'entry': _s(t['entry']), 'entry_from': t['entry_from'], 'stop': _s(t['stop']), 'stop_from': t['stop_from'],
            'target1': _s(t['target1']), 'target1_from': t['target1_from'], 'target2': _s(t['target2']), 'target2_from': t['target2_from'],
            'rr': t['rr'], 'filled_at': iso(t['filled_at']), 't1_at': iso(t['t1_at']), 'exit_at': iso(t['exit_at']), 'exit_price': _s(t['exit_price']),
            'outcome': t['outcome'], 'r': t['r'], 'bars_held': t['bars_held']}
