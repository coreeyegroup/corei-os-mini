"""Strategy algorithms (Stage 4 · Strategy intelligence).

Why it exists: a strategy version names an algorithm and its parameters; the live runtime and the backtest must turn
the same closed bars into the same decisions, so both call these functions.
Purpose: parameter models (validated when a version is saved) and one pure function per algorithm that walks closed
bars and their features and returns the strategy's target position after each bar (LONG, SHORT or FLAT) with the
strength and the reasons for each change.
Responsibilities: moving-average and EMA crossovers, RSI and Bollinger mean reversion, Donchian breakout, and a rule
builder on any feature (standard or custom indicator). Direction filter (both, long only, short only). Regime filter
(allowed_regimes, blocked_volatility; empty = off): entries only in the allowed Stage 2 market states, exits always.
Must never: read the clock or the database, size or send anything (risk and execution do), or use the values it
computes for money (indicators are descriptive).
Dependencies: intel.indicators, intel.regime (filter). Consumers: trading.runtime, trading.backtest, strategy_registry (catalogue).
Architectural position: Stage 4, below the runtime and the backtest.
Convention: a decision is taken on a closed bar, from that bar and earlier ones only (point-in-time); the walk starts
FLAT at the first bar of the window, so a window long enough for the indicators is part of the contract.
"""
from __future__ import annotations

from typing import Callable, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..intel import indicators as ind

TF = Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1']
Direction = Literal['BOTH', 'LONG_ONLY', 'SHORT_ONLY']


Regime = Literal['TREND_UP', 'TREND_DOWN', 'RANGE', 'TRANSITION']
Volatility = Literal['HIGH', 'NORMAL', 'LOW']


class ConfirmRule(BaseModel):
    """1.31.0 (SI-19): a higher-timeframe condition an entry must meet (point-in-time: the higher bar is used only after it closed)."""
    model_config = ConfigDict(extra='forbid')
    timeframe: TF = Field(description='The confirming timeframe (higher than the strategy\'s)')
    field: str = Field(pattern=r'^[a-z0-9_]{1,60}$', description='A feature of that timeframe, e.g. ema20, adx14, close')
    op: Literal['>', '<', '>=', '<=']
    value: str = Field(min_length=1, max_length=60, description='A number or another feature of that timeframe')
    side: Literal['LONG', 'SHORT', 'BOTH'] = Field('BOTH', description='Which entries it confirms')


class _P(BaseModel):
    model_config = ConfigDict(extra='forbid')
    timeframe: TF = Field(description='Bar period the strategy runs on')
    direction: Direction = Field('BOTH', description='Trade both ways, long only or short only')
    allowed_regimes: list[Regime] = Field(default_factory=list, max_length=4,
                                          description='Enter only in these market states (Market intelligence regime); empty = any. Exits are never blocked')
    blocked_volatility: list[Volatility] = Field(default_factory=list, max_length=3,
                                                 description='Do not enter in these volatility states; empty = none blocked. Exits are never blocked')
    confirm: list[ConfirmRule] = Field(default_factory=list, max_length=8,
                                       description='Higher-timeframe confirmation for entries (1.31.0); empty = none. Exits are never blocked')

    @model_validator(mode='after')
    def _higher(self):
        order = ('M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1')
        for r in self.confirm:
            if order.index(r.timeframe) <= order.index(self.timeframe):
                raise ValueError(f'confirmation timeframe {r.timeframe} must be higher than the strategy timeframe {self.timeframe}')
        return self


class MaCross(_P):
    """Long when the fast simple moving average crosses above the slow one, short when it crosses below."""
    fast_window: int = Field(ge=1, le=500, description='Bars in the fast moving average')
    slow_window: int = Field(ge=2, le=1000, description='Bars in the slow moving average')

    @model_validator(mode='after')
    def _order(self) -> 'MaCross':
        if self.fast_window >= self.slow_window:
            raise ValueError('fast_window must be smaller than slow_window')
        return self


class EmaCross(_P):
    """Long when the fast EMA crosses above the slow EMA (e.g. 9/21), short when it crosses below."""
    fast: int = Field(9, ge=2, le=500, description='Fast EMA length')
    slow: int = Field(21, ge=3, le=1000, description='Slow EMA length')

    @model_validator(mode='after')
    def _order(self) -> 'EmaCross':
        if self.fast >= self.slow:
            raise ValueError('fast must be smaller than slow')
        return self


class RsiReversion(_P):
    """Long when RSI rises back above the lower level, short when it falls back below the upper level; exit at the middle."""
    period: int = Field(14, ge=2, le=200, description='RSI length')
    lower: float = Field(30, gt=0, lt=50, description='Oversold level')
    upper: float = Field(70, gt=50, lt=100, description='Overbought level')
    exit_level: float = Field(50, gt=0, lt=100, description='Exit when RSI reaches this level')


class DonchianBreakout(_P):
    """Long on a close above the highest high of the last N bars, short below the lowest low; exit on the shorter channel."""
    entry: int = Field(20, ge=2, le=500, description='Entry channel (bars)')
    exit: int = Field(10, ge=2, le=500, description='Exit channel (bars)')


class BollingerReversion(_P):
    """Long when the close comes back inside the lower band, short when it comes back inside the upper band; exit at the middle."""
    period: int = Field(20, ge=2, le=500, description='Band length')
    deviations: float = Field(2.0, ge=0.5, le=5, description='Band width in standard deviations')


class Condition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    field: str = Field(pattern=r'^[a-z0-9_]{1,60}$', description='A feature, e.g. rsi14, ema_9, close')
    op: Literal['>', '<', '>=', '<=', 'CROSSES_ABOVE', 'CROSSES_BELOW']
    value: str = Field(min_length=1, max_length=60, description='A number, or another feature (e.g. ema_21)')


class Rules(_P):
    """Your own conditions on any feature: all entry conditions must hold to enter; any exit condition exits."""
    long_entry: list[Condition] = Field(default_factory=list, max_length=10)
    short_entry: list[Condition] = Field(default_factory=list, max_length=10)
    long_exit: list[Condition] = Field(default_factory=list, max_length=10)
    short_exit: list[Condition] = Field(default_factory=list, max_length=10)

    @model_validator(mode='after')
    def _some(self) -> 'Rules':
        if not self.long_entry and not self.short_entry:
            raise ValueError('add at least one long or short entry condition')
        return self


def _closes(bars):
    return [float(b['close']) for b in bars]


def _strength(gap: float, atr: float | None) -> int:
    if not atr:
        return 50
    return max(10, min(100, round(100 * abs(gap) / atr)))


Step = tuple[str | None, int, str]  # (new target or None, strength, reason)


def _walk(n: int, step: Callable[[int, str], Step], direction: str) -> list[dict]:
    """Run a target state machine over n bars: returns per bar {target, change, strength, reason}."""
    state, out = 'FLAT', []
    for i in range(n):
        new, strength, reason = step(i, state) if i else (None, 0, '')
        if new == 'LONG' and direction == 'SHORT_ONLY':
            new = 'FLAT' if state == 'SHORT' else None
        if new == 'SHORT' and direction == 'LONG_ONLY':
            new = 'FLAT' if state == 'LONG' else None
        changed = new is not None and new != state
        if changed:
            state = new
        out.append({'target': state, 'change': changed, 'strength': strength if changed else 0, 'reason': reason if changed else ''})
    return out


def _cross(fast, slow, rows, i, state, label):
    f0, s0, f1, s1 = fast[i - 1], slow[i - 1], fast[i], slow[i]
    if None in (f0, s0, f1, s1):
        return None, 0, ''
    atr = rows[i].get('atr14')
    if f0 <= s0 and f1 > s1:
        return 'LONG', _strength(f1 - s1, atr), f'{label}: fast {f1:.5g} crossed above slow {s1:.5g}'
    if f0 >= s0 and f1 < s1:
        return 'SHORT', _strength(f1 - s1, atr), f'{label}: fast {f1:.5g} crossed below slow {s1:.5g}'
    return None, 0, ''


def ma_cross(bars, rows, p: MaCross):
    c = _closes(bars)
    fast, slow = ind.sma(c, p.fast_window), ind.sma(c, p.slow_window)
    return _walk(len(bars), lambda i, s: _cross(fast, slow, rows, i, s, f'SMA {p.fast_window}/{p.slow_window}'), p.direction)


def ema_cross(bars, rows, p: EmaCross):
    c = _closes(bars)
    fast, slow = ind.ema(c, p.fast), ind.ema(c, p.slow)
    return _walk(len(bars), lambda i, s: _cross(fast, slow, rows, i, s, f'EMA {p.fast}/{p.slow}'), p.direction)


def rsi_reversion(bars, rows, p: RsiReversion):
    r = ind.rsi(_closes(bars), p.period)

    def step(i, state):
        a, b = r[i - 1], r[i]
        if a is None or b is None:
            return None, 0, ''
        if state == 'LONG' and b >= p.exit_level:
            return 'FLAT', 50, f'RSI {b:.1f} reached the exit level {p.exit_level:g}'
        if state == 'SHORT' and b <= p.exit_level:
            return 'FLAT', 50, f'RSI {b:.1f} reached the exit level {p.exit_level:g}'
        if a < p.lower <= b:
            return 'LONG', max(10, min(100, round(2 * (p.exit_level - min(a, b))))), f'RSI rose back above {p.lower:g} ({a:.1f} → {b:.1f})'
        if a > p.upper >= b:
            return 'SHORT', max(10, min(100, round(2 * (max(a, b) - p.exit_level)))), f'RSI fell back below {p.upper:g} ({a:.1f} → {b:.1f})'
        return None, 0, ''
    return _walk(len(bars), step, p.direction)


def donchian_breakout(bars, rows, p: DonchianBreakout):
    h, lo, c = [float(b['high']) for b in bars], [float(b['low']) for b in bars], _closes(bars)

    def step(i, state):
        if i < p.entry:
            return None, 0, ''
        hi_e, lo_e = max(h[i - p.entry:i]), min(lo[i - p.entry:i])
        hi_x, lo_x = max(h[max(0, i - p.exit):i]), min(lo[max(0, i - p.exit):i])
        atr = rows[i].get('atr14')
        if state == 'LONG' and c[i] < lo_x:
            return 'FLAT', 50, f'Close {c[i]:.5g} below the {p.exit}-bar low {lo_x:.5g}'
        if state == 'SHORT' and c[i] > hi_x:
            return 'FLAT', 50, f'Close {c[i]:.5g} above the {p.exit}-bar high {hi_x:.5g}'
        if c[i] > hi_e and state != 'LONG':
            return 'LONG', _strength(c[i] - hi_e, atr), f'Close {c[i]:.5g} broke the {p.entry}-bar high {hi_e:.5g}'
        if c[i] < lo_e and state != 'SHORT':
            return 'SHORT', _strength(lo_e - c[i], atr), f'Close {c[i]:.5g} broke the {p.entry}-bar low {lo_e:.5g}'
        return None, 0, ''
    return _walk(len(bars), step, p.direction)


def bollinger_reversion(bars, rows, p: BollingerReversion):
    c = _closes(bars)
    mid, up, dn = ind.bollinger(c, p.period, p.deviations)

    def step(i, state):
        if None in (up[i - 1], dn[i - 1], up[i], dn[i]):
            return None, 0, ''
        if state == 'LONG' and c[i] >= mid[i]:
            return 'FLAT', 50, f'Close {c[i]:.5g} reached the middle band {mid[i]:.5g}'
        if state == 'SHORT' and c[i] <= mid[i]:
            return 'FLAT', 50, f'Close {c[i]:.5g} reached the middle band {mid[i]:.5g}'
        width = (up[i] - dn[i]) or 1
        if c[i - 1] < dn[i - 1] and c[i] >= dn[i]:
            return 'LONG', max(10, min(100, round(100 * (mid[i] - c[i]) / width * 2))), f'Close back inside the lower band {dn[i]:.5g}'
        if c[i - 1] > up[i - 1] and c[i] <= up[i]:
            return 'SHORT', max(10, min(100, round(100 * (c[i] - mid[i]) / width * 2))), f'Close back inside the upper band {up[i]:.5g}'
        return None, 0, ''
    return _walk(len(bars), step, p.direction)


class BlendComponent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: str = Field(description='A signal formula from the Stage 3 library (EMA_TREND, RSI_REVERSION, …)')
    parameters: dict = Field(default_factory=dict, description='Its parameters (blank: the library defaults)')
    weight: float = Field(1.0, ge=-10, le=10, description='Weight in the combined score (negative inverts the signal)')
    # 1.26.0 (CR-31, SI-C8): blend a tuned library definition by its code. When the version is saved, the definition's
    # formula and parameters are copied in and its version number pinned, so a later re-tune of the definition never
    # changes an approved strategy silently (create a new version to adopt it).
    definition: str | None = Field(None, pattern=r'^[A-Z0-9_]{2,40}$', description='A signal definition code (pins its formula and parameters)')
    definition_version: int | None = Field(None, ge=1, description='Set by COREI: the definition version that was pinned')


def resolve_blend_definitions(db, parameters: dict) -> dict:
    """Copy each named signal definition (code) into its blend component: kind, parameters and version (CR-31)."""
    out = dict(parameters)
    comps = []
    for c in out.get('components') or []:
        c = dict(c)
        code = c.get('definition')
        if code and c.get('definition_version') is None:
            row = db.execute("""SELECT d.kind, d.parameters, d.version, b.id AS bound FROM sig_definitions d
                                LEFT JOIN calc_bindings b ON b.kind='SIGNAL_DEFINITION' AND b.target=d.code AND b.active
                                WHERE d.code=%s""", (code,)).fetchone()
            if not row:
                raise HTTPException(422, f'Signal definition {code} does not exist (Signals › Signal library).')
            if row['bound']:
                raise HTTPException(422, f'{code} is scored by a calculation graph. Blend its graph through a GRAPH strategy, '
                                         'or blend the formula kind with its parameters.')
            c.update(kind=row['kind'], parameters=dict(row['parameters'] or {}), definition_version=row['version'])
        comps.append(c)
    out['components'] = comps
    return out


class BlendGate(BaseModel):
    """A FILTER formula of the strategy library (0.71.0): entries are allowed only while its score is inside [min, max]."""
    model_config = ConfigDict(extra='forbid')
    kind: str = Field(description='A FILTER formula of the strategy library (e.g. CHOPPINESS, HURST_REGIME, BOLLINGER_BANDWIDTH)')
    parameters: dict = Field(default_factory=dict, description='Its parameters (blank: the library defaults)')
    min_score: float = Field(-100, ge=-100, le=100, description='Allow entries when its score is at least this')
    max_score: float = Field(100, ge=-100, le=100, description='… and at most this')


def _usable(kind: str, roles: tuple[str, ...], timeframe: str | None = None, params: dict | None = None) -> None:
    """Refuse a formula that cannot do this job here: wrong role, data not collected, or no value on the timeframe."""
    from . import strategy_lib
    e = strategy_lib.get(kind)
    if e['role'] not in roles:
        raise ValueError(f"{kind} is a {e['role']} formula; here only {' or '.join(roles)} formulas fit")
    st, missing = strategy_lib.status(e)
    if st != 'READY':
        raise ValueError(f"{kind} needs data the platform does not collect yet ({', '.join(missing)}); it can be researched on the chart, not run in a strategy")
    if timeframe and strategy_lib.warmup(kind, params, timeframe) is None:
        raise ValueError(f'{kind} gives no value on {timeframe} bars (it needs intraday sessions or more history); choose another timeframe')


class SignalBlend(_P):
    """Combine Stage 3 signals: combined = Σ wᵢ·scoreᵢ ÷ Σ|wᵢ| (−100…+100). Enter long at or above the entry level,
    short at or below −entry; exit when it falls back inside ±exit (or reverses)."""
    components: list[BlendComponent] = Field(min_length=1, max_length=12)
    gates: list[BlendGate] = Field(default_factory=list, max_length=6, description='Filters that must agree before an entry (0.71.0)')
    entry: float = Field(40, gt=0, le=100, description='Enter when |combined| ≥ this')
    exit: float = Field(10, ge=0, lt=100, description='Exit when |combined| falls below this (or the sign turns)')

    @model_validator(mode='after')
    def _check(self) -> 'SignalBlend':
        from .signal_library import params_of
        for c in self.components:
            c.parameters = params_of(c.kind, c.parameters)
            _usable(c.kind, ('SIGNAL',), self.timeframe, c.parameters)
        for g in self.gates:
            g.parameters = params_of(g.kind, g.parameters)
            _usable(g.kind, ('FILTER',), self.timeframe, g.parameters)
            if g.min_score > g.max_score:
                raise ValueError('a gate needs min_score ≤ max_score')
        if self.exit >= self.entry:
            raise ValueError('exit must be below entry')
        if not any(c.weight for c in self.components):
            raise ValueError('at least one weight must be non-zero')
        return self


def signal_blend(bars, rows, p: SignalBlend):
    from .signal_library import compute
    series = [compute(c.kind, c.parameters, bars) for c in p.components]
    gates = [(g, compute(g.kind, g.parameters, bars)) for g in p.gates]
    total_w = sum(abs(c.weight) for c in p.components)

    def gate_open(i):
        return all(s[i] is not None and g.min_score <= s[i][0] <= g.max_score for g, s in gates)

    def combined(i):
        parts = [(c, s[i]) for c, s in zip(p.components, series)]
        if any(v is None for _, v in parts):
            return None, ''
        score = sum(c.weight * v[0] for c, v in parts) / total_w
        text = ' + '.join(f'{c.kind} {v[0]:+.1f}×{c.weight:g}' for c, v in parts) + f' ÷ {total_w:g} = {score:+.1f}'
        return score, text

    def step(i, state):
        score, text = combined(i)
        if score is None:
            return None, 0, ''
        strength = max(10, min(100, round(abs(score))))
        if state == 'LONG' and (score < p.exit or score <= -p.entry):
            return ('SHORT' if score <= -p.entry else 'FLAT'), strength, f'Combined score {score:+.1f} (exit {p.exit:g}): {text}'
        if state == 'SHORT' and (score > -p.exit or score >= p.entry):
            return ('LONG' if score >= p.entry else 'FLAT'), strength, f'Combined score {score:+.1f} (exit {p.exit:g}): {text}'
        if state == 'FLAT' and abs(score) >= p.entry and not gate_open(i):
            return None, 0, ''
        if state == 'FLAT' and score >= p.entry:
            return 'LONG', strength, f'Combined score {score:+.1f} ≥ entry {p.entry:g}: {text}'
        if state == 'FLAT' and score <= -p.entry:
            return 'SHORT', strength, f'Combined score {score:+.1f} ≤ −{p.entry:g}: {text}'
        return None, 0, ''
    return _walk(len(bars), step, p.direction)


def _value(v: str, row: dict):
    try:
        return float(v)
    except ValueError:
        return row.get(v)


def _holds(cond: Condition, now: dict, prev: dict) -> bool:
    a, x = now.get(cond.field), _value(cond.value, now)
    if a is None or x is None:
        return False
    if cond.op == '>':
        return a > x
    if cond.op == '<':
        return a < x
    if cond.op == '>=':
        return a >= x
    if cond.op == '<=':
        return a <= x
    pa, px = prev.get(cond.field), _value(cond.value, prev)
    if pa is None or px is None:
        return False
    return (pa <= px and a > x) if cond.op == 'CROSSES_ABOVE' else (pa >= px and a < x)


def _text(conds: list[Condition]) -> str:
    return ' and '.join(f'{c.field} {c.op.lower().replace("_", " ")} {c.value}' for c in conds)


def rules(bars, rows, p: Rules):
    def step(i, state):
        now, prev = rows[i], rows[i - 1]
        if state == 'LONG' and p.long_exit and any(_holds(c, now, prev) for c in p.long_exit):
            return 'FLAT', 50, 'Long exit: ' + _text([c for c in p.long_exit if _holds(c, now, prev)])
        if state == 'SHORT' and p.short_exit and any(_holds(c, now, prev) for c in p.short_exit):
            return 'FLAT', 50, 'Short exit: ' + _text([c for c in p.short_exit if _holds(c, now, prev)])
        if p.long_entry and state != 'LONG' and all(_holds(c, now, prev) for c in p.long_entry):
            return 'LONG', 60, 'Long entry: ' + _text(p.long_entry)
        if p.short_entry and state != 'SHORT' and all(_holds(c, now, prev) for c in p.short_entry):
            return 'SHORT', 60, 'Short entry: ' + _text(p.short_entry)
        return None, 0, ''
    return _walk(len(bars), step, p.direction)


class GraphRule(_P):
    """Run an approved strategy-rule calculation graph (DEC-93): the version is pinned, its definition kept with the strategy version."""
    graph_code: str = Field(pattern=r'^[A-Z][A-Z0-9_]{1,59}$', description='Calculation graph (purpose STRATEGY_RULE)')
    graph_version: int = Field(ge=1, description='Its approved version')
    graph_parameters: dict[str, float] = Field(default_factory=dict, description='Values for the graph parameters')
    graph_hash: str = Field('', description='Filled from the approved version when the strategy version is saved')
    definition: dict | None = Field(None, description='Filled from the approved version when the strategy version is saved')

    @model_validator(mode='after')
    def _pinned(self) -> 'GraphRule':
        if not self.definition or not self.graph_hash:
            raise ValueError('the graph version is filled in from the approved calculation graph when the strategy version is saved')
        from ..calc.run import definition_hash
        if definition_hash(self.definition) != self.graph_hash:
            raise ValueError('the graph definition does not match its approved version')
        return self


def resolve_graph(db, parameters: dict) -> dict:
    """Fill a GRAPH strategy's pinned definition and hash from its APPROVED calculation graph version."""
    from fastapi import HTTPException
    from ..calc import store as calc_store
    p = dict(parameters or {})
    code, n = p.get('graph_code'), p.get('graph_version')
    if not code or not n:
        raise HTTPException(422, 'A graph strategy needs the calculation graph and its approved version.')
    v = calc_store.version(db, str(code), int(n))
    if v is None:
        raise HTTPException(404, f'Calculation graph {code} has no version {n}.')
    if v['status'] != 'APPROVED':
        raise HTTPException(409, f"{code} v{n} is {v['status']}: a strategy runs only an approved graph version.")
    if v['purpose'] != 'STRATEGY_RULE':
        raise HTTPException(422, f"{code} is a {v['purpose']} graph; a strategy needs a STRATEGY_RULE graph.")
    return {**p, 'definition': v['definition'], 'graph_hash': v['hash']}


def graph_rule(bars, rows, p: GraphRule):
    from ..calc import engine as calc_engine
    from ..calc.nodes import Ctx
    from ..calc.run import execute
    res = execute(calc_engine.plan_for(p.definition, p.graph_hash, p.graph_parameters), Ctx(bars, p.timeframe))
    if not res.ok:
        node, err = next(iter(res.errors.items()), ('graph', 'failed'))
        raise ValueError(f'Graph {p.graph_code} v{p.graph_version}: node {node}: {err}')
    target, strength, reason = res.outputs['target'], res.outputs.get('strength'), res.outputs.get('reason') or 'graph rule'

    def step(i, state):
        t = target[i]
        if t in ('HOLD', state):
            return None, 0, ''
        s = strength[i] if strength and strength[i] is not None else 50
        return t, int(round(s)), f'{reason} ({p.graph_code} v{p.graph_version})'
    return _walk(len(bars), step, p.direction)


class EnsembleMember(BaseModel):
    model_config = ConfigDict(extra='forbid')
    strategy_version_id: str = Field(min_length=36, max_length=36, description='An APPROVED strategy version')
    weight: float = Field(1.0, gt=0, le=100)
    algorithm: str = Field('', description='Filled from the approved version when the ensemble is saved')
    parameters: dict = Field(default_factory=dict, description='Filled from the approved version when the ensemble is saved')
    label: str = ''


class Ensemble(_P):
    """1.31.0 (SI-23): several approved versions combined: each member's target (+1 long, −1 short, 0 flat) weighted;
    LONG when the weighted share reaches the threshold, SHORT at −threshold, FLAT in between (VOTE: weights all 1)."""
    members: list[EnsembleMember] = Field(min_length=2, max_length=10)
    mode: Literal['VOTE', 'WEIGHTED'] = 'WEIGHTED'
    threshold: float = Field(0.5, gt=0, le=1, description='Share of total weight needed to take a side')

    @model_validator(mode='after')
    def _pinned(self) -> 'Ensemble':
        if any(not m.algorithm or m.algorithm == 'ENSEMBLE' for m in self.members):
            raise ValueError('members are filled in from their approved versions when the version is saved (an ensemble cannot hold an ensemble)')
        return self


def resolve_ensemble(db, parameters: dict) -> dict:
    """Pin each member's algorithm and parameters from its APPROVED version (the run stays pure and repeatable)."""
    p = dict(parameters or {})
    out = []
    for m in p.get('members') or []:
        v = db.execute('SELECT v.algorithm, v.parameters, v.state, v.number, s.code FROM cfg_strategy_versions v JOIN cfg_strategies s ON s.id=v.strategy_id '
                       'WHERE v.id=%s', (str(m.get('strategy_version_id')),)).fetchone()
        if not v:
            raise HTTPException(404, f"Ensemble member {m.get('strategy_version_id')} not found.")
        if v['state'] != 'APPROVED':
            raise HTTPException(409, f"Ensemble member {v['code']} v{v['number']} is {v['state']}: members must be approved versions.")
        if v['algorithm'] == 'ENSEMBLE':
            raise HTTPException(422, f"{v['code']} v{v['number']} is itself an ensemble.")
        out.append({**m, 'algorithm': v['algorithm'], 'parameters': v['parameters'], 'label': f"{v['code']} v{v['number']}"})
    return {**p, 'members': out}


def ensemble(bars, rows, p: Ensemble):
    sign = {'LONG': 1.0, 'SHORT': -1.0, 'FLAT': 0.0}
    walks = []
    for m in p.members:
        mp = {**m.parameters, 'timeframe': p.timeframe}
        walks.append((1.0 if p.mode == 'VOTE' else m.weight, m.label, run(m.algorithm, mp, bars, rows)))
    total = sum(w for w, _, _ in walks)

    def step(i, state):
        score = sum(w * sign[wk[i]['target']] for w, _, wk in walks) / total
        want = 'LONG' if score >= p.threshold else 'SHORT' if score <= -p.threshold else 'FLAT'
        if want == state:
            return None, 0, ''
        parts = ', '.join(f"{lab} {wk[i]['target'].lower()}" for _, lab, wk in walks)
        return want, int(min(100, max(10, round(abs(score) * 100)))), f'ensemble {score:+.2f} ({parts})'
    return _walk(len(bars), step, p.direction)


ALGORITHMS: dict[str, dict] = {
    'MA_CROSSOVER': {'label': 'Moving-average crossover (SMA)', 'model': MaCross, 'run': ma_cross},
    'EMA_CROSSOVER': {'label': 'EMA crossover', 'model': EmaCross, 'run': ema_cross},
    'RSI_REVERSION': {'label': 'RSI mean reversion', 'model': RsiReversion, 'run': rsi_reversion},
    'DONCHIAN_BREAKOUT': {'label': 'Donchian channel breakout', 'model': DonchianBreakout, 'run': donchian_breakout},
    'BOLLINGER_REVERSION': {'label': 'Bollinger band reversion', 'model': BollingerReversion, 'run': bollinger_reversion},
    'RULES': {'label': 'Rule builder (any feature)', 'model': Rules, 'run': rules},
    'SIGNAL_BLEND': {'label': 'Signal blend (Stage 3 signals combined)', 'model': SignalBlend, 'run': signal_blend},
    'GRAPH': {'label': 'Calculation graph (an approved strategy-rule graph)', 'model': GraphRule, 'run': graph_rule},
    'ENSEMBLE': {'label': 'Ensemble (approved versions combined)', 'model': Ensemble, 'run': ensemble},
}

# The decision rule of each algorithm, in words and symbols (shown on the Strategies workspace).
EQUATIONS = {
    'MA_CROSSOVER': ('LONG when SMA(fast)ₜ₋₁ ≤ SMA(slow)ₜ₋₁ and SMA(fast)ₜ > SMA(slow)ₜ; SHORT on the opposite cross',
                     'strength = clamp(100 × |SMA(fast) − SMA(slow)| ÷ ATR14, 10, 100)'),
    'EMA_CROSSOVER': ('LONG when EMA(fast)ₜ₋₁ ≤ EMA(slow)ₜ₋₁ and EMA(fast)ₜ > EMA(slow)ₜ; SHORT on the opposite cross. EMA(n)ₜ = EMA(n)ₜ₋₁ + 2÷(n+1)·(closeₜ − EMA(n)ₜ₋₁)',
                      'strength = clamp(100 × |EMA(fast) − EMA(slow)| ÷ ATR14, 10, 100)'),
    'RSI_REVERSION': ('LONG when RSIₜ₋₁ < lower ≤ RSIₜ; SHORT when RSIₜ₋₁ > upper ≥ RSIₜ; FLAT when RSI reaches exit_level. RSI = 100 − 100 ÷ (1 + avg gain ÷ avg loss), Wilder',
                      'strength = clamp(2 × (exit_level − min(RSIₜ₋₁, RSIₜ)), 10, 100) for longs'),
    'DONCHIAN_BREAKOUT': ('LONG when closeₜ > max(high of the previous entry bars); SHORT when closeₜ < min(low of the previous entry bars); '
                          'FLAT when the close crosses the exit channel the other way', 'strength = clamp(100 × (close − channel) ÷ ATR14, 10, 100)'),
    'BOLLINGER_REVERSION': ('LONG when closeₜ₋₁ < lowerₜ₋₁ and closeₜ ≥ lowerₜ; SHORT at the upper band; FLAT at the middle. Bands = SMA(n) ± k·σ(n)',
                            'strength = clamp(200 × |close − middle| ÷ (upper − lower), 10, 100)'),
    'RULES': ('LONG when every long-entry condition holds; FLAT when any long-exit condition holds (shorts the same)', 'strength = 60 on entry, 50 on exit'),
    'GRAPH': ('target = the graph\'s output on each bar (LONG, SHORT, FLAT, or HOLD = keep), changed when it differs from the target held; '
              'the graph is the approved version pinned in the strategy version', 'strength = the graph\'s strength output (50 when it has none)'),
    'ENSEMBLE': ('score = Σ wᵢ · sideᵢ ÷ Σ wᵢ with side +1 long, −1 short, 0 flat for each approved member; LONG when score ≥ threshold, '
                 'SHORT when ≤ −threshold, FLAT otherwise', 'strength = clamp(100 × |score|, 10, 100)'),
    'SIGNAL_BLEND': ('combined = Σ wᵢ · scoreᵢ ÷ Σ |wᵢ| (scores from the Stage 3 library); LONG when combined ≥ entry, SHORT when ≤ −entry; '
                     'FLAT when it falls back inside ±exit; reverse when it crosses the opposite entry', 'strength = clamp(|combined|, 10, 100)'),
}
for _k, (_rule, _strength_eq) in EQUATIONS.items():
    ALGORITHMS[_k]['equation'], ALGORITHMS[_k]['strength_equation'] = _rule, _strength_eq
for _k, _v in ALGORITHMS.items():
    _v['description'] = _v['model'].__doc__


_TF_ORDER = ('M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1')


def run(algorithm: str, parameters: dict, bars: list[dict], rows: list[dict]) -> list[dict]:
    spec = ALGORITHMS[algorithm]
    params = dict(parameters or {})
    tf = params.get('timeframe', 'H1')
    # 1.32.0: a run moved to a timeframe at or above a confirmation timeframe holds its entries (fails closed, visibly)
    # instead of stopping; exits still pass. New runs like this are refused by the registry.
    bad = [r for r in params.get('confirm') or [] if r.get('timeframe') in _TF_ORDER and tf in _TF_ORDER
           and _TF_ORDER.index(r['timeframe']) <= _TF_ORDER.index(tf)]
    if bad:
        params['confirm'] = [r for r in params['confirm'] if r not in bad]
    p = spec['model'].model_validate(params)
    walk = regime_filter(spec['run'](bars, rows, p), rows, p.allowed_regimes, p.blocked_volatility)
    walk = confirm_filter(walk, bars, p.timeframe, p.confirm) if p.confirm else walk
    return _hold_entries(walk, f"entries held: confirmation on {', '.join(r['timeframe'] for r in bad)} is not higher than the run timeframe {tf}") if bad else walk


def _hold_entries(walk: list[dict], why: str) -> list[dict]:
    state, out = 'FLAT', []
    for w in walk:
        new = None
        if w['target'] != state and (w['target'] == 'FLAT' or state != 'FLAT'):
            new = 'FLAT'   # exits (and reversals, as exits) pass; no new entry
        changed = new is not None and new != state
        if changed:
            state = new
        held = not changed and state == 'FLAT' and w['target'] in ('LONG', 'SHORT') and w.get('change')
        out.append({'target': state, 'change': changed, 'strength': w['strength'] if changed else 0,
                    'reason': (w['reason'] if w['target'] == 'FLAT' else f'exit; {why}') if changed else (why if held else '')})
    return out


def _htf_rows(bars: list[dict], base: str, tf: str) -> tuple[list, list[dict]]:
    """Higher-timeframe bars built from the strategy's own bars on a UTC grid, kept only once complete, with their features.
    Returns (close time of each higher bar, feature rows)."""
    from datetime import timedelta
    from ..intel import engine
    bm, hm = engine.MINUTES[base], engine.MINUTES[tf]
    out, ends = [], []
    for b in bars:
        t = b['bar_time']
        start = t - timedelta(minutes=(int(t.timestamp() // 60) % hm))
        if out and out[-1]['bar_time'] == start:
            o = out[-1]
            o['high'], o['low'], o['close'] = max(o['high'], b['high']), min(o['low'], b['low']), b['close']
            o['volume'] = (o.get('volume') or 0) + (b.get('volume') or 0)
            o['_last'] = t
        else:
            out.append({'bar_time': start, 'open': b['open'], 'high': b['high'], 'low': b['low'], 'close': b['close'],
                        'volume': b.get('volume') or 0, 'ticks': b.get('ticks') or 0, '_last': t})
    done = [o for o in out if o['_last'] + timedelta(minutes=bm) >= o['bar_time'] + timedelta(minutes=hm)]
    ends = [o['bar_time'] + timedelta(minutes=hm) for o in done]
    return ends, engine.features([{k: v for k, v in o.items() if k != '_last'} for o in done], tf) if done else []


def confirm_filter(walk: list[dict], bars: list[dict], base: str, rules: list) -> list[dict]:
    """1.31.0 (SI-19): entries only when every higher-timeframe rule for that side holds on the last CLOSED higher bar
    (closed by the close of the strategy's bar: no look-ahead). Exits always pass; a held-back entry is taken later if
    the algorithm still wants it and the rules now hold — the same contract as the regime filter."""
    from datetime import timedelta
    from bisect import bisect_right
    from ..intel import engine
    bm = engine.MINUTES[base]
    frames = {}
    for r in rules:
        if engine.MINUTES[r.timeframe] <= bm:
            raise ValueError(f'confirmation timeframe {r.timeframe} must be higher than {base}')
        if r.timeframe not in frames:
            frames[r.timeframe] = _htf_rows(bars, base, r.timeframe)

    def holds(i: int, side: str) -> tuple[bool, str]:
        close = bars[i]['bar_time'] + timedelta(minutes=bm)
        for r in rules:
            if r.side not in (side, 'BOTH'):
                continue
            ends, rows = frames[r.timeframe]
            k = bisect_right(ends, close) - 1
            if k < 0:
                return False, f'{r.timeframe} not enough closed bars'
            row = rows[k]
            a, x = row.get(r.field), _value(r.value, row)
            if a is None or x is None or not {'>': a > x, '<': a < x, '>=': a >= x, '<=': a <= x}[r.op]:
                return False, f'{r.timeframe} {r.field} {r.op} {r.value} does not hold'
        return True, ''
    state, out = 'FLAT', []
    for i, w in enumerate(walk):
        want, reason, strength = w['target'], w['reason'], w['strength']
        new = None
        if want != state:
            if want == 'FLAT':
                new = 'FLAT'
            else:
                ok, why = holds(i, want)
                if ok:
                    new = want
                    if not w['change']:
                        reason, strength = 'entry now confirmed on the higher timeframe', 50
                elif state != 'FLAT':
                    new, reason, strength = 'FLAT', f'exit: reversal not confirmed ({why})', 50
        changed = new is not None and new != state
        if changed:
            state = new
        out.append({'target': state, 'change': changed, 'strength': strength if changed else 0, 'reason': reason if changed else ''})
    return out


def regime_filter(walk: list[dict], rows: list[dict], allowed: list[str], blocked: list[str]) -> list[dict]:
    """Entries only in the allowed market states (Stage 2 regime and volatility of the bar, the same classification
    the screener shows). An exit (to FLAT) always passes; a reversal into a blocked state exits instead; an entry
    the filter held back is taken on a later bar if the algorithm still wants it and the state now allows it.
    No filter set: the walk is returned unchanged (the behaviour before filters existed)."""
    if not allowed and not blocked:
        return walk
    from ..intel import regime
    state, out = 'FLAT', []
    for i, (w, row) in enumerate(zip(walk, rows)):
        want, reason, strength = w['target'], w['reason'], w['strength']
        new = None
        if want != state:
            if want == 'FLAT':
                new = 'FLAT'
            else:
                cls = regime.classify(row, i + 1)
                ok = (not allowed or cls['regime'] in allowed) and (not blocked or cls['volatility'] not in blocked)
                if ok:
                    new = want
                    if not w['change']:
                        reason, strength = f"entry now allowed ({cls['regime'].lower().replace('_', ' ')})", 50
                elif state != 'FLAT':
                    new, reason, strength = 'FLAT', f"exit: reversal held back by the regime filter ({cls['regime'].lower().replace('_', ' ')}, volatility {str(cls['volatility']).lower()})", 50
        changed = new is not None and new != state
        if changed:
            state = new
        out.append({'target': state, 'change': changed, 'strength': strength if changed else 0, 'reason': reason if changed else ''})
    return out


def warmup(algorithm: str, parameters: dict) -> int:
    """Bars a decision needs before it means anything (the window must be longer)."""
    p = parameters
    extra = 0
    if p.get('confirm'):   # 1.31.0: 60 closed higher bars for each confirming timeframe
        from ..intel import engine
        base = engine.MINUTES.get(p.get('timeframe', 'H1'), 60)
        extra = max(engine.MINUTES.get(r.get('timeframe'), base) // base * 60 for r in p['confirm'])
    return max(extra, _warmup(algorithm, p))


def _warmup(algorithm: str, p: dict) -> int:
    if algorithm == 'ENSEMBLE':
        return max([_warmup(m.get('algorithm', ''), m.get('parameters') or {}) for m in p.get('members') or []] or [210])
    if algorithm == 'GRAPH' and p.get('definition'):
        from ..calc import engine as calc_engine
        try:   # the graph's own warm-up (its longest chain of look-backs), and 3 × its longest moving average for convergence
            plan = calc_engine.plan_for(p['definition'], p.get('graph_hash') or '', p.get('graph_parameters') or {})
            emas = [int(pn.params.get('n') or 0) for pn in plan.order if pn.nt.type == 'ind.ema']
            return max(plan.warmup + 2, 3 * max(emas or [0]))
        except Exception:  # noqa: BLE001 - an invalid graph is refused when it runs, with its reason
            return 250
    if algorithm == 'SIGNAL_BLEND':
        # 0.71.2: measured per formula on the version's timeframe (library defaults included), never guessed from typed numbers;
        # the old rule stays as a floor so the core formulas keep their convergence margin.
        from . import strategy_lib
        tf, parts = p.get('timeframe', 'H1'), (p.get('components') or []) + (p.get('gates') or [])
        old = 3 * max([max([v for v in (c.get('parameters') or {}).values() if isinstance(v, (int, float))] or [26]) for c in p.get('components') or [{}]] or [26])
        measured = [strategy_lib.warmup(c['kind'], c.get('parameters'), tf) for c in parts if c.get('kind')]
        return max([old] + [m + 2 for m in measured if m is not None])
    return {'MA_CROSSOVER': p.get('slow_window', 50), 'EMA_CROSSOVER': 3 * p.get('slow', 21), 'RSI_REVERSION': 3 * p.get('period', 14),
            'DONCHIAN_BREAKOUT': p.get('entry', 20) + 1, 'BOLLINGER_REVERSION': p.get('period', 20) + 1}.get(algorithm, 210)
