"""Execution intelligence (release 0.78.0): market, signal and strategy intelligence fused into one execution decision —
BUY / SELL / WAIT with entry, stop, targets, support and resistance, and the measured odds behind it.

Why it exists: COREI had each layer on its own — market state (regime, trend per timeframe), a signal library, strategies,
trade ideas per strategy — but nothing combined them into the one call a trader acts on, and nothing said how often that
combined call had worked. Leading frameworks separate the same layers (LEAN: alpha models emit insights with direction
and confidence, a portfolio-construction model combines them; meta-labeling: a second stage decides whether to act on a
direction and how much), and desks combine weak forecasts rather than trust one. This is that combining stage, as a
transparent, editable recipe a trader can read.
0.78.1: any formula of the strategy library can be an input straight away — as a signal (its score) or as a strategy
(the one-formula blend a desk would create) — for research, without adding or approving it first.
Purpose:
  - Profile: the recipe — timeframe; which inputs (market state, higher-timeframe trend, chosen signals, chosen
    strategies); how to combine them (WEIGHTED groups, MAJORITY vote, UNANIMOUS, or a FORMULA written in the safe
    calc expression language over named inputs); gates (score, agreement, measured probability, reward-to-risk); how to
    place entry, stop and targets (market or at a level; structure or ATR; levels or R multiples).
  - evaluate(): every input as a series over the stored closed bars (point-in-time: a higher timeframe counts only once
    its bar has closed), the fused score per bar, the decision on the last bar with each input's contribution, support
    and resistance (confirmed swing pivots and the previous day's floor pivots, merged into zones), the trade plan
    (exact Decimals on the tick) and a calibration: the same recipe replayed over history, one position at a time, with
    stop and target barriers — hit rate and average R for the same side and score band.
  - Profiles stored with versions and audited (save()).
Must never: send, size or approve an order (it is decision support; desks, risk and order sending stay in charge); run
user code (formulas go through calc.expr: no eval, no attributes, no look-ahead); use a bar the decision could not have
seen; carry money in float (prices are Decimals on the tick; scores, probabilities and R are statistics).
Dependencies: trading.ideas (closed-bar history, timeframe order), intel.regime, trading.signal_library,
trading.algorithms, calc.expr, trading.common. Consumers: trading_api (/api/trading/ei/*), the Execution intelligence
workspace template.
Architectural position: between strategy intelligence (Stage 4) and risk/execution (Stages 5–7), as research and
decision support.
"""
from __future__ import annotations

import hashlib
import json
from bisect import bisect_right
from datetime import datetime, timezone
from decimal import Decimal
from math import sqrt
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .. import config_store as store
from ..calc import expr as E
from ..intel import engine, regime
from . import algorithms, ideas, signal_library
from .common import D, instrument, quantize

TF = Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1']
Code = Annotated[str, StringConstraints(pattern=r'^[A-Z0-9_]{2,40}$')]
Dec = Annotated[str, StringConstraints(pattern=r'^\d+(\.\d{1,6})?$')]
BUCKETS = ((0, 50), (50, 70), (70, 101))
MIN_BARS = 60

# The names a formula may use (each −100…+100 unless noted), shown in the editor.
BASE_INPUTS = {
    'mi_trend': 'Trend strength on the chosen timeframe (−100 down … +100 up)',
    'mi_regime': 'Market state: +confidence×100 in an up-trend, −… in a down-trend, 0 in a range or transition',
    'mi_htf': 'Average trend strength of the higher timeframes (H4, D1 …), closed bars only',
    'mi_vol': 'Volatility rank 0…100 (ATR% percentile of the last 100 bars)',
    'mi_score': 'Market intelligence group: mean of mi_trend, mi_regime, mi_htf',
    'si_score': 'Signal intelligence group: mean of the chosen signals',
    'st_score': 'Strategy group: mean of the chosen strategies (+100 long, −100 short, 0 flat)',
    'oc_score': 'Option chain intelligence (0.88.0): the OC score of the underlying\'s newest chain read at or before the bar (Indian F&O)',
}


class Profile(BaseModel):
    """The execution-intelligence recipe. Defaults give a sensible weighted blend of whatever is selected."""
    model_config = ConfigDict(extra='forbid')
    timeframe: TF = 'H1'
    use_regime: bool = True
    use_htf: bool = True
    signals: list[Code] = Field(default_factory=list, max_length=30)
    strategies: list[Code] = Field(default_factory=list, max_length=30)
    # 0.78.1: any strategy-library formula, straight from the library (research needs no adding or approval)
    library_signals: list[Code] = Field(default_factory=list, max_length=100)
    library_strategies: list[Code] = Field(default_factory=list, max_length=100)
    method: Literal['WEIGHTED', 'MAJORITY', 'UNANIMOUS', 'FORMULA', 'PROGRAM'] = 'WEIGHTED'
    formula: str | None = Field(None, max_length=2000)
    # 0.83.0: a decision program — one `name = expression` per line, comments with #, each step usable by the later ones
    # (also with [t-k]); it must set `score` (−100…+100) and may set `allow_buy` / `allow_sell` (true/false) as gates.
    program: str | None = Field(None, max_length=8000)
    weight_mi: Dec = '1'
    weight_si: Dec = '1'
    weight_st: Dec = '1'
    # 0.88.0: option chain intelligence of the instrument's underlying (stored chain reads, point-in-time) as a fourth group
    use_oc: bool = False
    weight_oc: Dec = '1'
    vote_threshold: int = Field(20, ge=0, le=100, description='An input votes only when |value| reaches this')
    min_score: int = Field(30, ge=1, le=100, description='|fused score| needed for BUY or SELL')
    min_agreement: int = Field(0, ge=0, le=100, description='% of voting inputs that must agree with the side')
    min_probability: int = Field(0, ge=0, le=100, description='Measured hit rate (%) needed, from the calibration')
    min_rr: Dec = '0'
    entry: Literal['MARKET', 'LEVEL'] = 'MARKET'
    stop: Literal['STRUCTURE', 'ATR'] = 'STRUCTURE'
    stop_atr: Dec = '1.5'
    target: Literal['LEVELS', 'R'] = 'LEVELS'
    target_r: Dec = '2'
    pivot_bars: int = Field(3, ge=2, le=20, description='Bars each side that confirm a swing high or low')
    level_lookback: int = Field(300, ge=50, le=3000)
    horizon_bars: int = Field(20, ge=1, le=500, description='Bars a replayed trade may stay open')
    min_samples: int = Field(30, ge=1, le=10000)
    cost_basis: Literal['FIXED_TICKS', 'ENTRY_SPREAD_PLUS_TICKS'] = 'FIXED_TICKS'
    cost_ticks: int = Field(0, ge=0, le=100000, description='Round-trip cost in ticks, or additional commission and slippage ticks with historical entry-bar spread')

    @model_validator(mode='after')
    def _check(self):
        if self.method == 'FORMULA' and not (self.formula or '').strip():
            raise ValueError('The FORMULA method needs a formula.')
        if self.method == 'PROGRAM' and not (self.program or '').strip():
            raise ValueError('The PROGRAM method needs a program.')
        if any(len(set(x)) != len(x) for x in (self.signals, self.strategies, self.library_signals, self.library_strategies)):
            raise ValueError('Each signal and strategy may be chosen once.')
        return self


def names(p: Profile) -> dict[str, str]:
    """Every input name a formula may use for this selection (alias → 'num')."""
    out = {k: 'num' for k in BASE_INPUTS if k != 'oc_score' or p.use_oc}
    out.update({'si_' + c.lower(): 'num' for c in p.signals})
    out.update({'st_' + c.lower(): 'num' for c in p.strategies})
    out.update({'si_lib_' + c.lower(): 'num' for c in p.library_signals})
    out.update({'st_lib_' + c.lower(): 'num' for c in p.library_strategies})
    return out


class Program:
    """A checked decision program: steps in order; prepare() computes every step's series on the bars (closed bars only;
    [t-k] reads back, never forward); at() gives the score like a formula does."""
    RESERVED_PREFIX = ('mi_', 'si_', 'st_')
    MAX_LINES = 80

    def __init__(self, steps: list[tuple[int, str, E.Expression]]):
        self.steps, self.values = steps, {}
        self.lookback = max((x.lookback for _l, _n, x in steps), default=0)
        self.used = set().union(*(x.used for _l, _n, x in steps)) if steps else set()

    def prepare(self, s: dict[str, list], n: int) -> dict[str, list]:
        env = dict(s)
        for _line, name, x in self.steps:
            env[name] = x.series(env, n)
        self.values = {name: env[name] for _l, name, _x in self.steps}
        return self.values

    def at(self, _s, i: int):
        v = self.values.get('score', [None])[i] if self.values else None
        return None if v is None else float(v)

    def last(self) -> list[dict]:
        out = []
        for line, name, x in self.steps:
            v = self.values.get(name, [None])[-1] if self.values else None
            out.append({'line': line, 'name': name, 'kind': x.kind, 'value': v if isinstance(v, bool) or v is None else round(float(v), 4)})
        return out


def compile_program(p: Profile) -> Program:
    """Check a decision program line by line; errors name the line."""
    known = dict(names(p))
    steps: list[tuple[int, str, E.Expression]] = []
    lines = (p.program or '').splitlines()
    if len(lines) > Program.MAX_LINES:
        raise HTTPException(422, f'Program: at most {Program.MAX_LINES} lines.')
    for no, raw in enumerate(lines, 1):
        text = raw.split('#', 1)[0].strip()
        if not text:
            continue
        name, eq, expr = text.partition('=')
        name = name.strip()
        if not eq or not expr.strip() or expr.lstrip().startswith('='):
            raise HTTPException(422, f'Program line {no}: write  name = expression  (e.g.  trend = 0.5*mi_trend + 0.5*mi_htf).')
        if not name.isidentifier() or not name.islower() or name in E.KEYWORDS or name in E.FUNCTIONS:
            raise HTTPException(422, f'Program line {no}: "{name}" is not a usable name (lower-case letters, digits and _; not a keyword or function).')
        if name.startswith(Program.RESERVED_PREFIX) or name in known and name not in {n for _l, n, _x in steps}:
            raise HTTPException(422, f'Program line {no}: "{name}" is an input name; choose another (inputs start with mi_, si_ or st_).')
        try:
            x = E.parse(expr, known)
        except E.ExprError as e:
            raise HTTPException(422, f'Program line {no}: {e}') from e
        if name in ('allow_buy', 'allow_sell') and x.kind != 'bool':
            raise HTTPException(422, f'Program line {no}: {name} must be true/false (e.g. allow_buy = mi_regime > 0).')
        if name == 'score' and x.kind != 'num':
            raise HTTPException(422, f'Program line {no}: score must be a number (−100…+100).')
        steps = [st for st in steps if st[1] != name] + [(no, name, x)]   # a later line may refine a step
        known[name] = x.kind
    if not any(n == 'score' for _l, n, _x in steps):
        raise HTTPException(422, 'Program: set  score = …  (the fused score −100…+100); allow_buy / allow_sell are optional gates.')
    return Program(steps)


def check_formula(p: Profile) -> 'E.Expression | Program | None':
    if p.method == 'PROGRAM':
        return compile_program(p)
    if p.method != 'FORMULA':
        return None
    try:
        x = E.parse(p.formula or '', names(p))
    except E.ExprError as e:
        raise HTTPException(422, f'Formula: {e}') from e
    if x.kind != 'num':
        raise HTTPException(422, 'Formula: the result must be a number (the fused score −100…+100), not true/false.')
    return x


def _px(d: Decimal) -> str:
    return format(d.normalize(), 'f')


def _mean(vs) -> float | None:
    vs = [v for v in vs if v is not None]
    return sum(vs) / len(vs) if vs else None


# ---------- inputs ----------

def _strategy_rows(db, codes: list[str]) -> dict[str, dict]:
    if not codes:
        return {}
    rows = db.execute("""SELECT s.code, s.applies_to, v.number, v.algorithm, v.parameters FROM cfg_strategies s LEFT JOIN LATERAL (
            SELECT number, algorithm, parameters FROM cfg_strategy_versions WHERE strategy_id=s.id AND state='APPROVED' ORDER BY number DESC LIMIT 1
        ) v ON true WHERE s.code = ANY(%s) AND s.status='ACTIVE' AND s.tenant_id = corei_ctx_tenant()""", (codes,)).fetchall()
    found = {r['code']: dict(r) for r in rows}
    missing = [c for c in codes if c not in found]
    if missing:
        raise HTTPException(422, f"Unknown or retired strategy: {', '.join(missing)}.")
    draft = [c for c in codes if not found[c]['algorithm']]
    if draft:
        raise HTTPException(422, f"No approved version yet: {', '.join(draft)} (approve a version, or leave it out).")
    return found


def _signal_defs(db, codes: list[str]) -> dict[str, dict]:
    if not codes:
        return {}
    defs = {d['code']: d for d in signal_library.definitions(db, active_only=True)}
    missing = [c for c in codes if c not in defs]
    if missing:
        raise HTTPException(422, f"Unknown or inactive signal: {', '.join(missing)}.")
    return {c: defs[c] for c in codes}


def _library(kinds: list[str]) -> dict[str, dict]:
    """Library formulas usable as a direction: SIGNAL role, on data the platform collects (else a 422 that says why)."""
    from . import strategy_lib
    out = {}
    for k in kinds:
        e = strategy_lib.get(k)
        if e['role'] != 'SIGNAL':
            raise HTTPException(422, f"{k} is a {e['role'].lower()} formula: it does not give buy/sell on its own (use it inside a strategy).")
        st, missing = strategy_lib.status(e)
        if st != 'READY':
            raise HTTPException(422, f"{k} needs data the platform does not collect yet ({', '.join(missing)}).")
        out[k] = e
    return out


def _closed_history(db, account_id, symbol, timeframe, market, as_of):
    bars, _ = engine.bars_for(db, str(account_id), symbol, timeframe, market, cutoff=as_of, window=ideas.HISTORY)
    return [bar for bar in bars if engine.bar_end(bar['bar_time'], timeframe, market) <= as_of]


def _htf(db, account_id, symbol, p: Profile, base_ends: list, market, as_of) -> list:
    """Mean trend strength of the higher timeframes at each base bar's close (point-in-time)."""
    higher = [tf for tf in ideas.MTF_TFS if ideas.ORDER[tf] > ideas.ORDER[p.timeframe]]
    series = []
    for tf in higher:
        bars = _closed_history(db, account_id, symbol, tf, market, as_of)
        if len(bars) < ideas.MIN_TF_BARS:
            continue
        rows = engine.features(bars, tf, None, market)
        ends = [engine.bar_end(b['bar_time'], tf, market) for b in bars]
        series.append((ends, [regime.trend_strength(r) for r in rows]))
    out = []
    for t in base_ends:
        vals = []
        for ends, st in series:
            j = bisect_right(ends, t) - 1
            if j >= 0 and st[j] is not None:
                vals.append(st[j])
        out.append(_mean(vals))
    return out


def inputs(db, p: Profile, account_id, symbol: str, market, as_of) -> tuple[list[dict], list[dict], dict[str, list], list[str]]:
    bars = _closed_history(db, account_id, symbol, p.timeframe, market, as_of)
    rows = engine.features(bars, p.timeframe, None, market)
    if len(bars) < MIN_BARS:
        raise HTTPException(409, f'{len(bars)} closed {p.timeframe} bars for {symbol}; at least {MIN_BARS} are needed. '
                                 'Next: collect or backfill history in Market data.')
    s, notes = series(db, p, account_id, symbol, market, bars, rows, as_of)
    return bars, rows, s, notes


def series(db, p: Profile, account_id, symbol: str, market, bars: list[dict], rows: list[dict],
           as_of: datetime) -> tuple[dict[str, list], list[str]]:
    """Every input as a series over the given bars (0.87.0: split from inputs() so a forming bar can be evaluated provisionally)."""
    defs, strats = _signal_defs(db, p.signals), _strategy_rows(db, p.strategies)
    lib_sig, lib_st = _library(p.library_signals), _library(p.library_strategies)
    n, notes = len(bars), []
    s: dict[str, list] = {'mi_trend': [regime.trend_strength(r) for r in rows]}
    if p.use_regime:
        reg = []
        for i, r in enumerate(rows):
            c = regime.classify(r, i + 1)
            reg.append(None if c['regime'] == 'WARMING_UP' else 100 * c['confidence'] if c['regime'] == 'TREND_UP'
                       else -100 * c['confidence'] if c['regime'] == 'TREND_DOWN' else 0.0)
        s['mi_regime'] = reg
    else:
        s['mi_regime'] = [None] * n
    if p.use_htf:
        s['mi_htf'] = _htf(db, account_id, symbol, p, [engine.bar_end(b['bar_time'], p.timeframe, market) for b in bars], market, as_of)
        if all(v is None for v in s['mi_htf']):
            notes.append('No higher-timeframe history yet: mi_htf is empty.')
    else:
        s['mi_htf'] = [None] * n
    s['mi_vol'] = [r.get('atr_pct_rank100') for r in rows]
    for code, d in defs.items():
        ser = signal_library.score_series(d, bars, p.timeframe)
        s['si_' + code.lower()] = [x[0] if x else None for x in ser]
    for code, st in strats.items():
        if st.get('applies_to') and symbol.upper() not in st['applies_to']:
            notes.append(f'{code} is set to run only on {", ".join(st["applies_to"])}; shown here for research.')
        walk = algorithms.run(st['algorithm'], st['parameters'], bars, rows)
        s['st_' + code.lower()] = [100.0 if w['target'] == 'LONG' else -100.0 if w['target'] == 'SHORT' else 0.0 for w in walk]
    for code in lib_sig:   # the formula's own score, default parameters
        ser = signal_library.compute(code, None, bars)
        s['si_lib_' + code.lower()] = [x[0] if x else None for x in ser]
    if lib_st:
        from ..strategy_registry import validate_parameters
    for code in lib_st:    # the library formula as a strategy: the same one-formula blend a desk creates (entry 40, exit 10)
        params = validate_parameters('SIGNAL_BLEND', {'timeframe': p.timeframe, 'components': [{'kind': code, 'weight': 1}], 'entry': 40, 'exit': 10})
        walk = algorithms.run('SIGNAL_BLEND', params, bars, rows)
        s['st_lib_' + code.lower()] = [100.0 if w['target'] == 'LONG' else -100.0 if w['target'] == 'SHORT' else 0.0 for w in walk]
    s['mi_score'] = [_mean([s['mi_trend'][i], s['mi_regime'][i], s['mi_htf'][i]]) for i in range(n)]
    si = [k for k in s if k.startswith('si_') and k != 'si_score']
    st_ = [k for k in s if k.startswith('st_') and k != 'st_score']
    s['si_score'] = [_mean([s[k][i] for k in si]) for i in range(n)]
    s['st_score'] = [_mean([s[k][i] for k in st_]) for i in range(n)]
    if p.use_oc:
        s['oc_score'] = _oc_series(db, symbol, market, bars, p.timeframe, notes, as_of=as_of)
    return s, notes


def _oc_series(db, symbol: str, market, bars: list[dict], tf: str, notes: list[str], *, as_of: datetime | None = None) -> list:
    """The OC score of the newest chain read taken at or before each bar's end (never a later one)."""
    from ..fno import chain, rules
    ul = rules.underlying_of(db, symbol)
    if not ul:
        notes.append(f'{symbol} is not an option-chain underlying: oc_score is empty.')
        return [None] * len(bars)
    snaps = [h for h in chain.history(db, ul, None, 5000) if (h.get('intel') or {}).get('score') is not None]
    if not snaps:
        notes.append(f'No {ul} option chain has been read yet: oc_score is empty (Option chain › read).')
        return [None] * len(bars)
    times = [h['taken_at'] for h in snaps]
    out = []
    for b in bars:
        end = engine.bar_end(b['bar_time'], tf, market)
        j = bisect_right(times, min(end, as_of) if as_of is not None else end) - 1
        out.append(float(snaps[j]['intel']['score']) if j >= 0 else None)
    return out


def components(s: dict[str, list]) -> list[str]:
    """The individual voting inputs (groups and mi_vol are not votes)."""
    return [k for k in s if k not in ('mi_vol', 'mi_score', 'si_score', 'st_score')]


# ---------- fusion ----------

def fuse(p: Profile, s: dict[str, list], i: int, x: E.Expression | None) -> tuple[float | None, int]:
    """The fused score −100…+100 on bar i, and the agreement % of the voting inputs with its side."""
    comps = [(k, s[k][i]) for k in components(s) if s[k][i] is not None]
    votes = [(1 if v >= p.vote_threshold else -1 if v <= -p.vote_threshold else 0) for _k, v in comps]
    if p.method == 'WEIGHTED':
        parts = [(float(p.weight_mi), s['mi_score'][i]), (float(p.weight_si), s['si_score'][i]), (float(p.weight_st), s['st_score'][i])]
        if 'oc_score' in s:
            parts.append((float(p.weight_oc), s['oc_score'][i]))
        parts = [(w, v) for w, v in parts if w > 0 and v is not None]
        score = sum(w * v for w, v in parts) / sum(w for w, _ in parts) if parts else None
    elif p.method == 'MAJORITY':
        score = 100.0 * (votes.count(1) - votes.count(-1)) / len(votes) if votes else None
    elif p.method == 'UNANIMOUS':
        score = None if not votes else (_mean([abs(v) for _k, v in comps]) * votes[0] if votes[0] and all(v == votes[0] for v in votes) else 0.0)
    else:
        v = x.at(s, i) if x else None
        score = None if v is None else float(v)
    if score is None:
        return None, 0
    score = max(-100.0, min(100.0, score))
    side = 1 if score > 0 else -1 if score < 0 else 0
    agree = round(100 * sum(1 for v in votes if v == side and side) / len(votes)) if votes else 0
    return score, agree


# ---------- levels ----------

def levels(bars: list[dict], rows: list[dict], p: Profile, daily: list[dict], tick: Decimal) -> dict:
    """Support and resistance zones from confirmed swing pivots (pivot_bars each side) and the previous day's floor pivots."""
    n, L = len(bars), p.pivot_bars
    atr = rows[-1].get('atr14') or 0.0
    close = D(str(bars[-1]['close']))
    raw: list[tuple[Decimal, str]] = []
    hi = [D(str(b['high'])) for b in bars]
    lo = [D(str(b['low'])) for b in bars]
    for j in range(max(L, n - p.level_lookback), n - L):
        if hi[j] == max(hi[j - L:j + L + 1]):
            raw.append((hi[j], 'swing high'))
        if lo[j] == min(lo[j - L:j + L + 1]):
            raw.append((lo[j], 'swing low'))
    pivots = {}
    if daily:
        d = daily[-1]
        H, Lw, C = D(str(d['high'])), D(str(d['low'])), D(str(d['close']))
        P = (H + Lw + C) / 3
        pivots = {'P': P, 'R1': 2 * P - Lw, 'S1': 2 * P - H, 'R2': P + (H - Lw), 'S2': P - (H - Lw), 'PDH': H, 'PDL': Lw}
        raw += [(v, f'daily {k}') for k, v in pivots.items()]
    zone = D(str(atr)) * Decimal('0.25') if atr else close * Decimal('0.0005')
    zones: list[dict] = []
    for price, kind in sorted(raw):
        if zones and price - zones[-1]['hi'] <= zone:
            z = zones[-1]
            z['prices'].append(price)
            z['hi'] = price
            z['kinds'].add(kind)
        else:
            zones.append({'prices': [price], 'hi': price, 'kinds': {kind}})
    out = [{'price': quantize(sum(z['prices']) / len(z['prices']), tick), 'touches': len(z['prices']), 'from': sorted(z['kinds'])} for z in zones]
    return {'supports': sorted([z for z in out if z['price'] < close], key=lambda z: -z['price'])[:5],
            'resistances': sorted([z for z in out if z['price'] > close], key=lambda z: z['price'])[:5],
            'pivots': {k: quantize(v, tick) for k, v in pivots.items()}}


def plan(side: str, close: Decimal, atr: float, lv: dict, p: Profile, tick: Decimal) -> dict:
    """Entry, stop and two targets for a side, each with where it came from."""
    buy, a = side == 'BUY', D(str(atr))
    near, far = (lv['supports'], lv['resistances']) if buy else (lv['resistances'], lv['supports'])
    entry, entry_src = close, 'market (last close)'
    if p.entry == 'LEVEL' and near and abs(close - near[0]['price']) <= a:
        entry, entry_src = near[0]['price'], f"level {_px(near[0]['price'])} ({', '.join(near[0]['from'])})"
    entry = quantize(entry, tick)
    stop, stop_src = None, 'ATR'
    if p.stop == 'STRUCTURE':
        for z in near:
            dist = (entry - z['price']) if buy else (z['price'] - entry)
            if a * Decimal('0.3') <= dist + a / 10 <= a * 4:
                stop, stop_src = (z['price'] - a / 10) if buy else (z['price'] + a / 10), f"beyond {', '.join(z['from'])} at {_px(z['price'])}"
                break
    if stop is None:
        stop = entry - a * D(p.stop_atr) if buy else entry + a * D(p.stop_atr)
        stop_src = f'{p.stop_atr} × ATR'
    stop = quantize(stop, tick)
    risk = abs(entry - stop)
    direction = 1 if buy else -1
    if min(entry, stop) <= 0 or (entry - stop) * direction <= 0:
        return {}
    targets: list[tuple[Decimal, str]] = []
    if p.target == 'LEVELS':
        for z in far:
            if abs(z['price'] - entry) >= risk / 2 and ((z['price'] > entry) == buy):
                targets.append((z['price'], ', '.join(z['from'])))
            if len(targets) == 2:
                break
    k = len(targets)
    for m in (1, 2)[k:]:
        r = D(p.target_r) * m
        targets.append((entry + risk * r if buy else entry - risk * r, f'{r.normalize()} R'))
    targets.sort(key=lambda t: abs(t[0] - entry))
    t1, t2 = (quantize(t[0], tick) for t in targets[:2])
    if min(t1, t2) <= 0 or (t1 - entry) * direction <= 0:
        return {}
    return {'side': side, 'entry': entry, 'entry_from': entry_src, 'stop': stop, 'stop_from': stop_src,
            'target1': t1, 'target1_from': targets[0][1], 'target2': t2, 'target2_from': targets[1][1],
            'risk': risk, 'risk_atr': round(float(risk / a), 2) if a else None, 'rr': round(float(abs(t1 - entry) / risk), 2)}


# ---------- calibration ----------

def _replay(bars, start, last, proposed, p: Profile, tick: Decimal):
    """Conservative OHLC fill. A pending limit and its position share the signal's horizon."""
    reference, stop, target = (proposed[k] for k in ('entry', 'stop', 'target1'))
    direction = 1 if proposed['side'] == 'BUY' else -1
    resting = p.entry == 'LEVEL' and proposed['entry_from'].startswith('level ')
    entry, entry_index = None, None
    for j in range(start, last + 1):
        bar = bars[j]
        op, hi, low = (D(str(bar[k])) for k in ('open', 'high', 'low'))
        adverse, favorable = (low, hi) if direction == 1 else (hi, low)
        opened_with_position = entry is not None
        if entry is None:
            if resting and (adverse - reference) * direction > 0:
                continue
            entry = reference if resting else op
            if (entry - stop) * direction <= 0 or (target - entry) * direction <= 0:
                return j, 'NO_FILL', None
            entry_index = j
        if (adverse - stop) * direction <= 0:
            exit_price = op if (op - stop) * direction < 0 else stop
            outcome = 'STOP'
        elif ((favorable - target) * direction >= 0
              and (opened_with_position or not resting or (op - reference) * direction <= 0)):
            exit_price, outcome = target, 'TARGET1'
        elif j == last:
            exit_price, outcome = D(str(bar['close'])), 'TIMEOUT'
        else:
            continue
        cost = p.cost_ticks * tick
        if p.cost_basis == 'ENTRY_SPREAD_PLUS_TICKS':
            spread = D(bars[entry_index].get('spread_avg'))
            if spread is None or not spread.is_finite() or spread < 0:
                return j, 'UNPRICED', None
            cost += spread
        return j, outcome, ((exit_price - entry) * direction - cost) / proposed['risk']
    return last, 'NO_FILL', None


def _confidence(hits, trades):
    if not trades:
        return None
    rate, z2 = hits / trades, 1.96 ** 2
    center = rate + z2 / (2 * trades)
    radius = sqrt(z2 * (rate * (1 - rate) / trades + z2 / (4 * trades ** 2)))
    return [round(100 * (center + sign * radius) / (1 + z2 / trades), 1) for sign in (-1, 1)]


def _summary(count, hits, total_r, unfilled, unpriced):
    return {
        'trades': count, 'target_hits': hits, 'no_fill': unfilled, 'unpriced': unpriced,
        'attempts': count + unfilled + unpriced,
        'probability': round(100 * hits / count, 1) if count else None,
        'expected_r': round(float(total_r / count), 2) if count else None,
        'interval_95': _confidence(hits, count),
    }


def calibrate(bars, rows, fused, p: Profile, tick: Decimal, daily: list, market, program=None) -> dict:
    """Rebuild each candidate with the same planner and a daily pivot available at that bar."""
    daily_ends = [engine.bar_end(bar['bar_time'], 'D1', market) for bar in daily]
    # Leave the final 30% of eligible history for a chronological validation slice.
    # Finish older observations before the split and include only fully observable horizons.
    split = MIN_BARS + (len(bars) - MIN_BARS) * 7 // 10
    stats = {}
    for period, start, boundary in (('earlier', MIN_BARS, split), ('validation', split, len(bars))):
        i, buckets = start, {}
        while i + p.horizon_bars < boundary:
            sc, agreement = fused[i]
            atr = rows[i].get('atr14')
            if sc is None or abs(sc) < p.min_score or agreement < p.min_agreement or not atr:
                i += 1
                continue
            side = 'BUY' if sc > 0 else 'SELL'
            gate = program.values.get('allow_buy' if side == 'BUY' else 'allow_sell') if program else None
            if gate is not None and gate[i] is not True:
                i += 1
                continue
            bar = bars[i]
            daily_index = (i - 1 if p.timeframe == 'D1'
                           else bisect_right(daily_ends, engine.bar_end(bar['bar_time'], p.timeframe, market)) - 1)
            pivot = daily[daily_index:daily_index + 1] if daily_index >= 0 else []
            history_start = max(0, i + 1 - p.level_lookback - p.pivot_bars)
            lv = levels(bars[history_start:i + 1], rows[history_start:i + 1], p, pivot, tick)
            proposed = plan(side, quantize(D(str(bar['close'])), tick), atr, lv, p, tick)
            if not proposed or abs(proposed['target1'] - proposed['entry']) < proposed['risk'] * D(p.min_rr):
                i += 1
                continue
            end, outcome, r = _replay(bars, i + 1, i + p.horizon_bars, proposed, p, tick)
            band = next(b for b in BUCKETS if b[0] <= abs(sc) < b[1])
            st = buckets.setdefault((side, band), [0, 0, Decimal(0), 0, 0])
            if r is None:
                st[3 if outcome == 'NO_FILL' else 4] += 1
            else:
                st[0] += 1
                st[1] += outcome == 'TARGET1'
                st[2] += r
            i = end + 1
        stats[period] = buckets
    def bands(values):
        results = []
        for (side, b), counts in sorted(values.items()):
            summary = _summary(*counts)
            results.append({'side': side, 'band': f'{b[0]}–{min(b[1], 100)}',
                            'hit_rate': summary['probability'], 'avg_r': summary['expected_r'], **summary})
        return results

    return {
        'horizon_bars': p.horizon_bars, 'bands': bands(stats['validation']), 'earlier_bands': bands(stats['earlier']),
        'validation_start': bars[split]['bar_time'] if split < len(bars) else None,
        'validation_end': bars[-1]['bar_time'],
        'cost_basis': p.cost_basis, 'cost_ticks': p.cost_ticks,
        'fill_model': 'NEXT_OPEN_OR_LIMIT_OHLC', 'target': 'TARGET1', '_stats': stats['validation'],
        'paper_evidence': 'UNAVAILABLE',
    }


def odds(cal: dict, side: str, score: float, p: Profile) -> dict:
    stats = cal['_stats']
    band = next(b for b in BUCKETS if b[0] <= abs(score) < b[1])
    v = stats.get((side, band), [0, 0, Decimal(0), 0, 0])
    basis = f'{side} with score {band[0]}–{min(band[1], 100)}'
    if v[0] < p.min_samples:
        allv = [x for (s, _b), x in stats.items() if s == side]
        v = [sum(x[i] for x in allv) for i in range(5)]
        basis = f'every {side} at |score| ≥ {p.min_score} (the band alone has too few)'
    return {**_summary(*v), 'basis': basis, 'thin': v[0] < p.min_samples}


# ---------- the decision ----------

def evaluate(db, p: Profile, account_id: UUID, symbol: str, instrument_id: UUID | None,
             *, as_of: datetime | None = None) -> dict:
    x = check_formula(p)
    market = engine.market_of(db, str(account_id), symbol)
    as_of = as_of or datetime.now(timezone.utc)
    bars, rows, s, notes = inputs(db, p, account_id, symbol, market, as_of)
    ins = instrument(db, instrument_id) if instrument_id else {}
    tick = D(ins.get('tick_size')) if ins.get('tick_size') else Decimal('0.00001')
    n = len(bars)
    if isinstance(x, Program):
        x.prepare(s, n)
    fused = [fuse(p, s, i, x) for i in range(n)]
    scores = [f[0] for f in fused]
    score, agree = fused[-1]
    close = quantize(D(str(bars[-1]['close'])), tick)
    atr = rows[-1].get('atr14')
    daily = bars if p.timeframe == 'D1' else _closed_history(db, account_id, symbol, 'D1', market, as_of)
    if p.timeframe != 'D1':
        last_close = engine.bar_end(bars[-1]['bar_time'], p.timeframe, market)
        daily = [bar for bar in daily if engine.bar_end(bar['bar_time'], 'D1', market) <= last_close]
    lv = levels(bars, rows, p, daily[:-1] if p.timeframe == 'D1' else daily, tick)
    side = 'BUY' if score is not None and score >= p.min_score else 'SELL' if score is not None and score <= -p.min_score else None
    look_side = side or ('BUY' if (score or 0) >= 0 else 'SELL')
    pl = plan(look_side, close, atr, lv, p, tick) if atr else {}
    cal = calibrate(bars, rows, fused, p, tick, daily, market, x if isinstance(x, Program) else None)
    od = odds(cal, look_side, score or 0.0, p)
    holds = []
    if score is None:
        holds.append('No score yet: the chosen inputs are still warming up.')
    elif side is None:
        holds.append(f'|score| {abs(score):.0f} is below {p.min_score}.')
    if side and agree < p.min_agreement:
        holds.append(f'Only {agree}% of the voting inputs agree (needs {p.min_agreement}%).')
    if side and p.min_probability and (od['thin'] or 100 * od['target_hits'] < p.min_probability * od['trades']):
        holds.append(f"Measured hit rate {od['probability']}% on {od['trades']} trades (needs {p.min_probability}% on at least {p.min_samples}).")
    if side and pl and abs(pl['target1'] - pl['entry']) < pl['risk'] * D(p.min_rr):
        holds.append(f"Reward-to-risk {pl['rr']} is below {p.min_rr}.")
    if side and not pl:
        holds.append('A plan requires ATR and valid entry, stop and targets on the instrument tick grid.')
    if side and isinstance(x, Program):   # the program's own gates
        gate = x.values.get('allow_buy' if side == 'BUY' else 'allow_sell')
        if gate is not None and gate[-1] is not True:
            holds.append(f"The program's {'allow_buy' if side == 'BUY' else 'allow_sell'} is {gate[-1]} on this bar.")
    decision = side if side and not holds else 'WAIT'
    weights = {'mi': p.weight_mi, 'si': p.weight_si, 'st': p.weight_st, 'oc': p.weight_oc}
    comps = [{'name': k, 'group': k[:2], 'value': None if s[k][-1] is None else round(s[k][-1], 1),
              'vote': None if s[k][-1] is None else ('BUY' if s[k][-1] >= p.vote_threshold else 'SELL' if s[k][-1] <= -p.vote_threshold else '—'),
              'weight': weights.get(k[:2])} for k in components(s)]
    snap = regime.classify(rows[-1], n)
    fp = hashlib.sha256(repr((bars, daily, s, p.model_dump(mode='json'), tick, market)).encode()).hexdigest()[:16]
    return {
        'symbol': symbol, 'account_id': str(account_id), 'instrument_id': str(instrument_id) if instrument_id else None,
        'timeframe': p.timeframe, 'bar_time': bars[-1]['bar_time'], 'bars': n, 'input_fingerprint': fp, 'close': close, 'atr': atr,
        'decision': decision, 'side_considered': look_side, 'score': None if score is None else round(score, 1), 'agreement': agree,
        'holds': holds, 'method': p.method,
        'groups': {g: (None if s[g + '_score'][-1] is None else round(s[g + '_score'][-1], 1)) for g in ('mi', 'si', 'st', 'oc') if g + '_score' in s},
        'components': comps,
        'market': {'regime': snap['regime'], 'volatility': snap['volatility'], 'confidence': snap['confidence'], 'reasons': snap['reasons']},
        'plan': pl if pl else None, 'levels': lv,
        'calibration': {**{k: v for k, v in cal.items() if k != '_stats'}, 'now': od,
                        'rr': pl.get('rr'), 'stop_atr': float(p.stop_atr)},
        'score_history': [{'bar_time': bars[i]['bar_time'], 'score': None if scores[i] is None else round(scores[i], 1)} for i in range(max(0, n - 200), n)],
        'notes': notes,
        'program': x.last() if isinstance(x, Program) else None,
    }


def record_evaluation(db, operator: str, profile: Profile, account_id: UUID, symbol: str, instrument_id: UUID | None) -> dict:
    source = db.execute(
        "SELECT instrument_id FROM md_collection_plans WHERE account_id=%s AND broker_symbol=%s AND status<>'ARCHIVED'",
        (account_id, symbol),
    ).fetchone()
    mapped = source['instrument_id'] if source else None
    if instrument_id is not None and instrument_id != mapped:
        raise HTTPException(422, 'The broker source does not belong to the selected instrument.')
    evaluation = evaluate(db, profile, account_id, symbol, mapped)
    identity = uuid4()
    # Preserve inputs and the decision shown to the operator, including the unedited plan.
    db.execute('INSERT INTO ei_evaluations (id, operator, profile, evidence) VALUES (%s,%s,%s,%s)',
               (identity, operator, Jsonb(profile.model_dump(mode='json')),
                Jsonb(evaluation, dumps=lambda value: json.dumps(value, default=str))))
    return {**evaluation, 'evaluation_id': identity}


# ---------- stored profiles ----------

class ProfileIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(min_length=2, max_length=40, pattern=r'^[A-Z][A-Z0-9_]+$')
    name: str = Field(min_length=1, max_length=120)
    profile: Profile
    reason: str = Field(min_length=5, max_length=500)
    version: int | None = Field(None, ge=1, description='The version being replaced (required when updating)')


def list_profiles(db) -> list[dict]:
    return [store.clean(r) for r in db.execute("SELECT * FROM ei_profiles WHERE status='ACTIVE' ORDER BY code").fetchall()]


def save(db, actor: str, data: ProfileIn, profile_id: UUID | None = None) -> dict:
    """Create or replace a profile (a new version); the formula is checked first; audited in the same transaction."""
    check_formula(data.profile)
    body = Jsonb(data.profile.model_dump())
    if profile_id is None:
        if db.execute('SELECT 1 FROM ei_profiles WHERE code=%s AND tenant_id=corei_ctx_tenant()', (data.code,)).fetchone():
            raise HTTPException(409, f'A profile named {data.code} exists already: open it to change it.')
        row = db.execute('INSERT INTO ei_profiles(id, code, name, profile, created_by, updated_by) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *',
                         (uuid4(), data.code, data.name, body, actor, actor)).fetchone()
        store.audit(db, actor, 'CREATE_EI_PROFILE', 'ei_profile', row['id'], None, store.clean(row), data.reason)
        return store.clean(row)
    before = db.execute('SELECT * FROM ei_profiles WHERE id=%s FOR UPDATE', (str(profile_id),)).fetchone()
    if not before or before['status'] != 'ACTIVE':
        raise HTTPException(404, 'Profile not found.')
    if data.version != before['version']:
        raise HTTPException(409, f"Someone saved this profile meanwhile (version {before['version']}): reload it, then save again.")
    row = db.execute('UPDATE ei_profiles SET name=%s, profile=%s, version=version+1, updated_by=%s, updated_at=now() WHERE id=%s RETURNING *',
                     (data.name, body, actor, str(profile_id))).fetchone()
    store.audit(db, actor, 'UPDATE_EI_PROFILE', 'ei_profile', row['id'], store.clean(before), store.clean(row), data.reason)
    return store.clean(row)


def archive(db, actor: str, profile_id: UUID, reason: str) -> None:
    before = db.execute("SELECT * FROM ei_profiles WHERE id=%s AND status='ACTIVE' FOR UPDATE", (str(profile_id),)).fetchone()
    if not before:
        raise HTTPException(404, 'Profile not found.')
    db.execute("UPDATE ei_profiles SET status='ARCHIVED', updated_by=%s, updated_at=now() WHERE id=%s", (actor, str(profile_id)))
    store.audit(db, actor, 'ARCHIVE_EI_PROFILE', 'ei_profile', profile_id, store.clean(before), None, reason)
