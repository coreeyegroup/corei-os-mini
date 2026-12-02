"""Trade ideas (Stage 4 · strategy intelligence, release 0.73.0): trend strength on every timeframe, what each combination
of timeframes has meant for the next move, and each strategy's decision as a full plan with its measured odds.

Why it exists: a strategy said only BUY or SELL with a self-measured strength. Stop and target were ATR multiples added
at order time, nothing said how often this strategy had worked on this instrument in this market state, and nothing
chose between strategies. An operator needs, per instrument: the trend and its strength per timeframe, the probability
the combination implies, and per strategy an entry, a stop, a target, the reward-to-risk and the hit rate behind it —
then a policy that says what to pass, which one, when and how much.
Purpose:
  - Selection: the desk's policy (off by default: decisions pass as before). Filters (strength, measured hit rate with
    a minimum sample, reward-to-risk, expected R, timeframe agreement, multi-timeframe probability), conflicts (one
    position per instrument and account), entry (market now, or a limit at a pullback), stop (the strategy's own price
    line, else the recent swing, else ATR), target (R multiple), size scaled by confidence.
  - mtf(): signed trend strength (intel.regime.trend_strength) per timeframe, the current combination of trend states,
    and from history the share of times that combination was followed by an up / down move over the horizon.
    Point-in-time: a higher timeframe counts only once its bar has closed by the base bar's close.
  - scorecard(): the strategy replayed over the stored history with the same stop/target rules: trades, hit rate and
    average R, overall and per market state (regime) at entry.
  - build(): the idea for one decision (levels in exact Decimals rounded to the tick); verdict(): the policy's reasons
    to hold it back.
Must never: send, size or approve anything (signals.process applies the verdict, risk still checks every order); block
an exit or a reduction (only entries are filtered); use a bar the decision could not have seen; present indicator floats
as money (hit rate, R and probabilities are statistics; order prices are Decimals on the tick).
Dependencies: intel.engine (bars, features), intel.regime, trading.algorithms, trading.signal_library, trading.common.
Consumers: trading.runtime (idea on each signal), trading.signals (verdict, levels, size, entry), trading.workspace_control
(desk ideas board), trading_api.
Architectural position: between the strategy's decision (Stage 4) and risk (Stage 5).
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..intel import engine, regime
from . import algorithms, signal_library
from .common import D, instrument, quantize, quote

MTF_TFS = ('M15', 'H1', 'H4', 'D1')
ORDER = {'M1': 0, 'M5': 1, 'M15': 2, 'M30': 3, 'H1': 4, 'H4': 5, 'D1': 6}
HISTORY = 3000           # bars per timeframe read for the scorecard and the multi-timeframe statistics
MIN_TF_BARS = 60
_MEMO: dict = {}

Dec = Annotated[str, StringConstraints(pattern=r'^\d+(\.\d{1,6})?$')]


class Selection(BaseModel):
    """What to pass, which one, when and how much (a desk setting; enabled=False keeps the earlier behaviour)."""
    model_config = ConfigDict(extra='forbid')
    enabled: bool = False
    min_strength: int = Field(0, ge=0, le=100, description="The strategy's signal strength")
    min_probability: int = Field(0, ge=0, le=100, description='Hit rate (%) of this strategy here, from its scorecard')
    min_samples: int = Field(20, ge=1, le=100000, description='Trades the hit rate must rest on (else held back when a minimum is set)')
    min_rr: Dec = '0'
    min_expected_r: Dec | None = None
    mtf: Literal['OFF', 'HIGHER_AGREES', 'ALL_AGREE'] = 'OFF'
    mtf_min_probability: int = Field(0, ge=0, le=100, description='How often the current timeframe combination moved the trade way (%)')
    horizon_bars: int = Field(10, ge=1, le=500, description='Bars ahead the multi-timeframe probability looks')
    conflict: Literal['SKIP', 'ALLOW'] = 'SKIP'
    entry: Literal['MARKET', 'PULLBACK'] = 'MARKET'
    pullback_atr: Dec = '0.5'
    stop: Literal['STRATEGY_LINE', 'STRUCTURE', 'ATR'] = 'ATR'
    stop_atr: Dec = '1.5'
    structure_bars: int = Field(10, ge=2, le=200)
    target_r: Dec = '2'
    max_hold_bars: int = Field(50, ge=1, le=1000)
    size_by_confidence: bool = False
    cost_ticks: int = Field(0, ge=0, le=100000, description='Round-trip spread + commission + slippage, in ticks, charged to every replayed trade')
    # 0.80.0: per strategy, the other timeframes whose trend must agree before an entry (an EA reading other timeframes).
    # Checked whether or not the policy above is enabled; exits and reductions always pass.
    confirm: list[Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1']] = Field(default_factory=list, max_length=4)
    # 0.82.0: the desk's decision settings (trading.decision.DecisionCfg: engine recipe, AI analyst, route), carried per run.
    decision: dict | None = None


def selection(dep_or_cfg: dict | None) -> Selection:
    return Selection.model_validate(dep_or_cfg or {})


# ---------- history ----------

def _bar_key(bars: list[dict]) -> int:
    return hash(tuple(tuple(bar.items()) for bar in bars))


def history(db, account_id, symbol: str, tf: str, market: str | None, *, as_of: datetime | None = None) -> tuple[list[dict], list[dict]]:
    """Closed bars of a timeframe by the bar-source policy, longer than the runtime window, with their features."""
    native = engine._load(db, str(account_id), symbol, tf, HISTORY, cutoff=as_of) if tf != 'M1' else []
    m1 = engine._load(db, str(account_id), symbol, 'M1', cutoff=as_of)
    bars, _used = engine.choose(m1, native, tf, market, window=HISTORY)
    if as_of is not None:
        bars = [bar for bar in bars if engine.bar_end(bar['bar_time'], tf, market) <= as_of]
    if not bars:
        return [], []
    key = ('h', str(account_id), symbol, tf, market, _bar_key(bars))
    if key not in _MEMO:
        _MEMO[key] = (bars, engine.features(bars, tf, None, market))
        _trim()
    return _MEMO[key]


def _trim() -> None:
    while len(_MEMO) > 400:
        _MEMO.pop(next(iter(_MEMO)))


# ---------- multi-timeframe trend ----------

def _pct(a: int, n: int) -> float | None:
    return round(100 * a / n, 1) if n else None


def mtf(db, account_id, symbol: str, base_tf: str, horizon: int = 10, market: str | None = None, extra=(),
        *, as_of: datetime | None = None) -> dict:
    """Trend strength per timeframe now, the combination of trend states, and what that combination was followed by.
    extra: confirmation timeframes of the strategy, read as well."""
    tfs = sorted(set(MTF_TFS) | {base_tf} | {t for t in extra if t in ORDER}, key=ORDER.get)
    data = {}
    for tf in tfs:
        bars, rows = history(db, account_id, symbol, tf, market, as_of=as_of)
        if len(bars) >= MIN_TF_BARS:
            data[tf] = (bars, rows)
    if base_tf not in data:
        return {'base': base_tf, 'horizon': horizon, 'timeframes': list(data), 'now': [], 'combo': None, 'samples': 0,
                'p_up': None, 'p_down': None, 'avg_move_atr': None, 'combos': [],
                'note': f'Fewer than {MIN_TF_BARS} {base_tf} bars: collect or backfill history.'}
    tfs = list(data)
    key = ('m', str(account_id), symbol, base_tf, market, horizon, tuple((tf, _bar_key(data[tf][0])) for tf in tfs))
    if key in _MEMO:
        return _MEMO[key]
    strength = {tf: [regime.trend_strength(r) for r in data[tf][1]] for tf in tfs}
    ends = {tf: [engine.bar_end(b['bar_time'], tf, market) for b in data[tf][0]] for tf in tfs}
    bars, rows = data[base_tf]
    closes = [float(b['close']) for b in bars]

    def states(t) -> tuple | None:
        out = []
        for tf in tfs:
            j = bisect_right(ends[tf], t) - 1
            s = strength[tf][j] if j >= 0 else None
            if s is None:
                return None
            out.append(regime.trend_state(s))
        return tuple(out)

    stats: dict[tuple, list] = {}
    for i in range(len(bars) - horizon):
        k = states(ends[base_tf][i])
        if k is None:
            continue
        move = closes[i + horizon] - closes[i]
        atr = rows[i].get('atr14')
        s = stats.setdefault(k, [0, 0, 0, 0.0])
        s[0] += 1
        s[1] += move > 0
        s[2] += move < 0
        s[3] += move / atr if atr else 0.0
    now_key = states(ends[base_tf][-1])
    label = (lambda k: ' · '.join(f'{tf} {st}' for tf, st in zip(tfs, k)))
    cur = stats.get(now_key, [0, 0, 0, 0.0]) if now_key else [0, 0, 0, 0.0]
    out = {'base': base_tf, 'horizon': horizon, 'timeframes': tfs,
           'now': [{'timeframe': tf, 'strength': strength[tf][-1], 'state': regime.trend_state(strength[tf][-1]),
                    'bar_time': data[tf][0][-1]['bar_time'].isoformat()} for tf in tfs],
           'combo': label(now_key) if now_key else None, 'samples': cur[0], 'p_up': _pct(cur[1], cur[0]), 'p_down': _pct(cur[2], cur[0]),
           'up': cur[1], 'down': cur[2],
           'avg_move_atr': round(cur[3] / cur[0], 2) if cur[0] else None,
           'combos': [{'combo': label(k), 'samples': v[0], 'p_up': _pct(v[1], v[0]), 'p_down': _pct(v[2], v[0]),
                       'avg_move_atr': round(v[3] / v[0], 2) if v[0] else None}
                      for k, v in sorted(stats.items(), key=lambda kv: -kv[1][0])[:12]]}
    _MEMO[key] = out
    _trim()
    return out


def agrees(m: dict, side: str, mode: str) -> tuple[bool, str]:
    """HIGHER_AGREES: no higher timeframe against the trade and the next one up with it; ALL_AGREE: every timeframe with it."""
    want = 'UP' if side == 'BUY' else 'DOWN'
    against = 'DOWN' if want == 'UP' else 'UP'
    now = m.get('now') or []
    base = next((i for i, x in enumerate(now) if x['timeframe'] == m.get('base')), None)
    if base is None:
        return False, 'no timeframe data'
    if mode == 'ALL_AGREE':
        bad = [f"{x['timeframe']} {x['state']}" for x in now if x['state'] != want]
        return not bad, ', '.join(bad)
    higher = now[base + 1:]
    bad = [f"{x['timeframe']} {x['state']}" for x in higher if x['state'] == against]
    if higher and higher[0]['state'] != want:
        bad.append(f"{higher[0]['timeframe']} {higher[0]['state']} (the next timeframe up must be {want})")
    return not bad, ', '.join(dict.fromkeys(bad))


# ---------- levels ----------

def strategy_lines(algorithm: str, parameters: dict, bars: list[dict]) -> list[dict]:
    """Per bar, the price lines the strategy's own formulas draw (Supertrend, SAR, channels, Ichimoku…); {} where none."""
    out = [{} for _ in bars]
    if algorithm != 'SIGNAL_BLEND':
        return out
    for c in parameters.get('components') or []:
        names = signal_library.LIBRARY[c['kind']].get('price_lines') or []
        if not names:
            continue
        for i, r in enumerate(signal_library.compute(c['kind'], c.get('parameters') or {}, bars)):
            if r:
                out[i].update({n: r[1][n] for n in names if r[1].get(n) is not None})
    return out


def levels(side: str, entry: Decimal, atr, sel: Selection, bars: list[dict], lines: dict, tick: Decimal) -> tuple[Decimal, Decimal, str]:
    """Stop (strategy line → recent swing → ATR, the first that is 0.3–4 ATR away on the right side) and target (R multiple)."""
    a = D(str(atr))
    lo_r, hi_r = a * Decimal('0.3'), a * 4
    buy = side == 'BUY'
    ok = (lambda s: lo_r <= (entry - s if buy else s - entry) <= hi_r)
    stop, source = None, 'ATR'
    if sel.stop == 'STRATEGY_LINE':
        cands = [D(str(v)) for v in lines.values() if v is not None]
        cands = [c for c in cands if ok(c)]
        if cands:
            stop, source = (max(cands) if buy else min(cands)), 'STRATEGY_LINE'
    if stop is None and sel.stop in ('STRATEGY_LINE', 'STRUCTURE'):
        recent = bars[-sel.structure_bars:]
        swing = (min(D(str(b['low'])) for b in recent) - a / 10) if buy else (max(D(str(b['high'])) for b in recent) + a / 10)
        if ok(swing):
            stop, source = swing, 'STRUCTURE'
    if stop is None:
        stop = entry - a * D(sel.stop_atr) if buy else entry + a * D(sel.stop_atr)
    stop = quantize(stop, tick)
    risk = abs(entry - stop)
    target = quantize(entry + risk * D(sel.target_r) if buy else entry - risk * D(sel.target_r), tick)
    return stop, target, source


# ---------- scorecard ----------

def _stat(rs: list[Decimal]) -> dict:
    n = len(rs)
    wins = sum(1 for r in rs if r > 0)
    total = sum(rs, Decimal(0))
    return {'n': n, 'wins': wins, 'total_r': str(total), 'win_pct': _pct(wins, n),
            'avg_r': float(round(total / n, 2)) if n else None}


def scorecard(db, algorithm: str, parameters: dict, account_id, symbol: str, sel: Selection, market: str | None, tick: Decimal,
              *, as_of: datetime | None = None) -> dict:
    """The strategy replayed on stored history with the idea's own entry, stop, target and costs (0.74.0): hit rate and
    average net R, overall and per regime. A pullback entry fills only if price reaches its limit before the day ends
    and before the strategy turns; one that never fills is counted as unfilled, never as a trade."""
    tf = parameters.get('timeframe', 'H1')
    bars, rows = history(db, account_id, symbol, tf, market, as_of=as_of)
    model = _model(sel)
    if not bars:
        return {'timeframe': tf, 'bars': 0, 'all': _stat([]), 'by_regime': {}, 'unfilled': 0, 'model': model}
    key = ('s', algorithm, repr(sorted(parameters.items())), str(account_id), symbol, market, tick, _bar_key(bars),
           sel.stop, sel.stop_atr, sel.structure_bars, sel.target_r, sel.max_hold_bars, sel.entry, sel.pullback_atr, sel.cost_ticks)
    if key in _MEMO:
        return _MEMO[key]
    walk = algorithms.run(algorithm, parameters, bars, rows)
    lines = strategy_lines(algorithm, parameters, bars) if sel.stop == 'STRATEGY_LINE' else [{} for _ in bars]
    trades: list[tuple[Decimal, str]] = []
    unfilled = 0
    n = len(bars)
    for i, w in enumerate(walk):
        if not w['change'] or w['target'] not in ('LONG', 'SHORT') or not rows[i].get('atr14'):
            continue
        side = 'BUY' if w['target'] == 'LONG' else 'SELL'
        close = D(str(bars[i]['close']))
        if sel.entry == 'PULLBACK':
            a = D(str(rows[i]['atr14'])) * D(sel.pullback_atr)
            entry = quantize(close - a if side == 'BUY' else close + a, tick)
            filled = _fill(bars, walk, i, side, entry, w['target'])
            if filled is None:
                if i + 1 < n:
                    unfilled += 1
                continue
        else:
            entry, filled = close, i
        stop, target, _src = levels(side, entry, rows[i]['atr14'], sel, bars[:i + 1], lines[i], tick)
        r = _outcome(bars, walk, filled, i, side, entry, stop, target, w['target'], sel, tick)
        if r is not None:
            trades.append((r, regime.classify(rows[i], i + 1)['regime']))
    by: dict[str, list[Decimal]] = {}
    for r, g in trades:
        by.setdefault(g, []).append(r)
    out = {'timeframe': tf, 'bars': n, 'from': bars[0]['bar_time'].isoformat(), 'to': bars[-1]['bar_time'].isoformat(),
           'all': _stat([r for r, _ in trades]), 'by_regime': {g: _stat(rs) for g, rs in by.items()}, 'unfilled': unfilled, 'model': model}
    _MEMO[key] = out
    _trim()
    return out


def _model(sel: Selection) -> str:
    entry = f'pullback limit {sel.pullback_atr} ATR, for the day' if sel.entry == 'PULLBACK' else 'signal-bar close'
    return f"entry at {entry}; {'net of ' + str(sel.cost_ticks) + ' tick(s) a trade' if sel.cost_ticks else 'gross of costs'}"


def _fill(bars: list[dict], walk: list[dict], i: int, side: str, limit: Decimal, target: str) -> int | None:
    """The bar a pullback limit fills on: price reaches it after the signal bar, the same UTC day, while the strategy holds."""
    day = bars[i]['bar_time'].date()   # shortcut: the UTC day stands in for the trading day of a DAY order; the market calendar if it matters
    for j in range(i + 1, len(bars)):
        if bars[j]['bar_time'].date() != day or walk[j - 1]['target'] != target:
            return None
        if (D(str(bars[j]['low'])) <= limit) if side == 'BUY' else (D(str(bars[j]['high'])) >= limit):
            return j
    return None


def _outcome(bars, walk, filled: int, i: int, side: str, entry: Decimal, stop: Decimal, target: Decimal, held: str,
             sel: Selection, tick: Decimal) -> Decimal | None:
    """Net R of one trade from its fill: stop first when both are inside one bar (and on the fill bar only the stop
    counts); else the strategy's exit or the holding limit at the close. None while still open at the end of the data."""
    risk = abs(entry - stop)
    if not risk:
        return None
    cost = Decimal(sel.cost_ticks) * tick / risk
    target_r = abs(target - entry) / risk
    buy = side == 'BUY'
    if filled > i:   # a limit fill: the rest of that bar may already have hit the stop
        if (D(str(bars[filled]['low'])) <= stop) if buy else (D(str(bars[filled]['high'])) >= stop):
            return -1 - cost
    n = len(bars)
    for j in range(filled + 1, min(n, i + 1 + sel.max_hold_bars)):
        hi, lo = D(str(bars[j]['high'])), D(str(bars[j]['low']))
        if (lo <= stop) if buy else (hi >= stop):
            return -1 - cost
        if (hi >= target) if buy else (lo <= target):
            return target_r - cost
        if walk[j]['target'] != held or j == i + sel.max_hold_bars:
            move = D(str(bars[j]['close'])) - entry
            return (move if buy else -move) / risk - cost
    return None


# ---------- the idea and its verdict ----------

def build(db, dep: dict, src: tuple, side: str, strength: int, bars: list[dict] | None = None, rows: list[dict] | None = None) -> dict:
    """The full plan for one BUY/SELL decision of a deployment on its latest closed bar."""
    sel = selection(dep.get('selection'))
    params = dep['parameters'] or {}
    tf = params.get('timeframe', 'H1')
    account_id, symbol = src
    market = engine.market_of(db, account_id, symbol)
    if bars is None or rows is None:
        bars, rows = history(db, account_id, symbol, tf, market)
    if not bars or not rows[-1].get('atr14'):
        return {'error': f'no {tf} bars or ATR yet for {symbol}'}
    ins = instrument(db, dep['instrument_id'])
    tick = D(ins.get('tick_size')) or Decimal('0.00001')
    f = rows[-1]
    atr = D(str(f['atr14']))
    q = quote(db, dep['account_id'], dep['instrument_id'], src)
    close = D(str(bars[-1]['close']))
    if sel.entry == 'PULLBACK':
        entry = quantize(close - atr * D(sel.pullback_atr) if side == 'BUY' else close + atr * D(sel.pullback_atr), tick)
    else:
        entry = (q['ask'] if side == 'BUY' else q['bid']) if q else close
    lines = strategy_lines(dep['algorithm'], params, bars)[-1] if sel.stop == 'STRATEGY_LINE' else {}
    stop, target, source = levels(side, entry, f['atr14'], sel, bars, lines, tick)
    risk = abs(entry - stop)
    rr = abs(target - entry) / risk if risk else Decimal(0)
    as_of = engine.bar_end(bars[-1]['bar_time'], tf, market)
    now_regime = regime.classify(f, len(bars))['regime']
    sc = scorecard(db, dep['algorithm'], params, account_id, symbol, sel, market, tick, as_of=as_of)
    here = sc['by_regime'].get(now_regime)
    basis, st = ('regime', here) if here and here['n'] >= sel.min_samples else ('all', sc['all'])
    m = mtf(db, account_id, symbol, tf, sel.horizon_bars, market, sel.confirm, as_of=as_of)
    p_dir = m['p_up'] if side == 'BUY' else m['p_down']
    prob = st['win_pct']
    confidence = int(round(0.5 * strength + 0.5 * (prob if prob is not None else strength)))
    return {'side': side, 'timeframe': tf, 'symbol': symbol, 'bar_time': bars[-1]['bar_time'].isoformat(), 'strength': strength,
            'trend_strength': regime.trend_strength(f), 'regime': now_regime,
            'entry_type': sel.entry, 'entry': str(entry), 'stop': str(stop), 'stop_source': source, 'target': str(target),
            'risk': str(risk), 'rr': str(rr.quantize(Decimal('0.01'))), 'atr': str(quantize(atr, tick)),
            'reward': str(abs(target - entry)), 'wins': st['wins'], 'total_r': st['total_r'],
            'probability': prob, 'expected_r': st['avg_r'], 'samples': st['n'], 'basis': basis, 'scorecard': sc,
            'score_model': sc['model'], 'unfilled': sc['unfilled'],
            'mtf': {k: m[k] for k in ('base', 'horizon', 'now', 'combo', 'samples', 'p_up', 'p_down', 'avg_move_atr')},
            'mtf_probability': p_dir, 'mtf_hits': m.get('up' if side == 'BUY' else 'down'), 'confidence': confidence}


def confirmed(idea: dict | None, sel: Selection) -> list[str]:
    """Why the strategy's confirmation timeframes hold this entry back (empty: every one agrees, or none is set).
    A timeframe without enough bars holds it back: no confirmation is not a yes."""
    if not sel.confirm:
        return []
    if not idea or idea.get('error'):
        return [f"CONFIRM_NO_IDEA: {(idea or {}).get('error') or 'no trade plan for this decision'}"]
    want = 'UP' if idea['side'] == 'BUY' else 'DOWN'
    state = {x['timeframe']: x['state'] for x in (idea.get('mtf') or {}).get('now') or []}
    bad = [f"{tf} {state.get(tf, 'no data')}" for tf in sel.confirm if state.get(tf) != want]
    return [f"CONFIRM_TIMEFRAMES: {', '.join(bad)} (each must be {want})"] if bad else []


def verdict(idea: dict | None, sel: Selection) -> list[str]:
    """Why the selection policy holds this entry back (empty: it passes). Conflicts are checked by the caller."""
    if not idea or idea.get('error'):
        return [f"SELECT_NO_IDEA: {(idea or {}).get('error') or 'no trade plan for this decision'}"]
    why = []
    if idea['strength'] < sel.min_strength:
        why.append(f"SELECT_STRENGTH: strength {idea['strength']} below {sel.min_strength}")
    if sel.min_probability:
        if idea['samples'] < sel.min_samples:
            why.append(f"SELECT_FEW_TRADES: hit rate rests on {idea['samples']} trade(s), {sel.min_samples} needed")
        elif (100 * idea['wins'] < sel.min_probability * idea['samples'] if 'wins' in idea
              else (idea['probability'] or 0) < sel.min_probability):
            why.append(f"SELECT_PROBABILITY: hit rate {idea['probability']}% below {sel.min_probability}% ({idea['basis']}, {idea['samples']} trades)")
    if (D(idea['reward']) < D(idea['risk']) * D(sel.min_rr) if D(idea.get('risk')) and 'reward' in idea
            else D(idea['rr']) < D(sel.min_rr)):
        why.append(f"SELECT_RR: reward-to-risk {idea['rr']} below {sel.min_rr}")
    if sel.min_expected_r is not None and (idea['expected_r'] is None or
            (D(idea['total_r']) < D(sel.min_expected_r) * idea['samples'] if 'total_r' in idea
             else D(idea['expected_r']) < D(sel.min_expected_r))):
        why.append(f"SELECT_EXPECTED_R: expected {idea['expected_r']} R below {sel.min_expected_r} R")
    if sel.mtf != 'OFF':
        ok, bad = agrees(idea['mtf'], idea['side'], sel.mtf)
        if not ok:
            why.append(f"SELECT_TIMEFRAMES: {bad}")
    if sel.mtf_min_probability:
        p = idea.get('mtf_probability')
        if p is None or (100 * idea['mtf_hits'] < sel.mtf_min_probability * idea['mtf']['samples']
                         if idea.get('mtf_hits') is not None else p < sel.mtf_min_probability):
            why.append(f"SELECT_MTF_PROBABILITY: {idea['mtf'].get('combo') or 'this combination'} moved the trade way {p if p is not None else '—'}% "
                       f"of {idea['mtf'].get('samples', 0)} times, below {sel.mtf_min_probability}%")
    return why + confirmed(idea, sel)


def conflict(db, dep: dict, side: str) -> str | None:
    """SELECT_CONFLICT: another run already holds a position in this instrument on this account."""
    r = db.execute("""SELECT p.quantity, s.code FROM pf_positions p JOIN cfg_deployments d ON d.id=p.deployment_id JOIN cfg_strategies s ON s.id=d.strategy_id
                      WHERE p.account_id=%s AND p.instrument_id=%s AND p.deployment_id <> %s AND p.mode=%s AND p.quantity <> 0 LIMIT 1""",
                   (str(dep['account_id']), str(dep['instrument_id']), str(dep['id']), dep.get('mode') or 'PAPER')).fetchone()
    if not r:
        return None
    held = 'long' if r['quantity'] > 0 else 'short'
    return f"SELECT_CONFLICT: {r['code']} already holds a {held} position in this instrument on this account ({'same' if (r['quantity'] > 0) == (side == 'BUY') else 'opposite'} side)"
