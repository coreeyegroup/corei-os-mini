"""Contract test of the strategy library (0.71.0): every registered formula, today's 100 and every one added later, is
checked the same way with no test to write: complete description, parameters inside their ranges, scores within
−100…+100, finite numbers, the same result twice (deterministic), no look-ahead (a shorter history gives the same
earlier values), None without the data it needs, and its price lines among its outputs.
"""
from __future__ import annotations

import math
import random
import re
from datetime import datetime, timedelta, timezone

import pytest

from corei_os_mini import strategy_registry
from corei_os_mini.trading import algorithms, signal_library, strategy_lib as lib

N, CUT = 1400, 1000
T0 = datetime(2026, 9, 1, tzinfo=timezone.utc)


def _walk(seed: int, start: float, vol: float, n: int = N, link: list[float] | None = None) -> list[float]:
    rnd, x, out = random.Random(seed), start, []
    for i in range(n):
        step = rnd.gauss(0, vol) + (0.6 * (link[i] / link[i - 1] - 1) * x if link and i else 0) + 0.15 * vol * math.sin(i / 40)
        x = max(start * 0.2, x * (1 + step))
        out.append(x)
    return out


def _bars(closes: list[float], seed: int) -> list[dict]:
    rnd, out = random.Random(seed), []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i else c
        h, lo = max(o, c) * (1 + abs(rnd.gauss(0, 0.0008))), min(o, c) * (1 - abs(rnd.gauss(0, 0.0008)))
        out.append({'bar_time': T0 + timedelta(minutes=15 * i), 'open': o, 'high': h, 'low': lo, 'close': c,
                    'ticks': 50 + rnd.randint(0, 150) + (300 if i % 96 == 20 else 0), 'volume': 0})
    return out


def _chain(spot: float, i: int) -> dict:
    strikes = []
    for k in range(-20, 21):
        K = round(spot * (1 + k * 0.005), 4)
        d = 1 / (1 + math.exp(-(spot - K) / (spot * 0.01)))
        tv = spot * 0.01 * math.exp(-(k / 8) ** 2)
        strikes.append({'k': K, 'call_oi': 1000 + 400 * max(0, k) + (i % 7) * 10, 'put_oi': 1100 + 400 * max(0, -k) + (i % 5) * 10,
                        'call_iv': 14 + 0.1 * abs(k) - 0.05 * k, 'put_iv': 14 + 0.1 * abs(k) + 0.08 * k + 1,
                        'call_price': max(spot - K, 0) + tv, 'put_price': max(K - spot, 0) + tv, 'call_delta': d, 'put_delta': d - 1})
    return {'spot': spot, 'atm_iv': 12 + 4 * math.sin(i / 50), 'days': (i // 4) % 7, 'strikes': strikes}


CLOSE = _walk(1, 1.10, 0.0012)
BARS = _bars(CLOSE, 2)
SECOND = _bars(_walk(3, 1.30, 0.0010, link=CLOSE), 4)
THIRD = _bars(_walk(5, 150.0, 0.0009), 6)
CTX = {
    'second': SECOND, 'third': THIRD,
    'universe': {'A': [b['close'] for b in _bars(_walk(7, 50, 0.002), 8)], 'B': [b['close'] for b in _bars(_walk(9, 80, 0.0015), 10)],
                 'C': [b['close'] for b in _bars(_walk(11, 20, 0.003), 12)]},
    'rates': [{'base': 5.25, 'quote': 0.5 + 0.001 * i} for i in range(N)],
    'macro': [{'reer': 100 + 5 * math.sin(i / 90)} for i in range(N)],
    'funding': [0.01 * math.sin(i / 30) for i in range(N)],
    'depth': [{'bid': 100 + 50 * math.sin(i / 7), 'ask': 100 + 50 * math.cos(i / 9)} for i in range(N)],
    'options': [_chain(c, i) for i, c in enumerate(CLOSE)],
    'oi': [10000 + 500 * math.sin(i / 13) + i for i in range(N)],
}


def _cut(ctx: dict, n: int) -> dict:
    return {k: ({u: s[:n] for u, s in v.items()} if isinstance(v, dict) else v[:n]) for k, v in ctx.items()}


ENTRIES = sorted(lib._ensure().values(), key=lambda e: e['no'])
# Formulas whose defaults need more history than the test series (about 15 days of 15-minute bars) get a shorter look-back.
SHORT = {'RELATIVE_VOLUME': {'days': 10}}


def test_the_library_holds_the_hundred_numbered_formulas():
    nos = [e['no'] for e in ENTRIES]
    assert len(ENTRIES) >= 100 and len(set(nos)) == len(nos) and set(range(1, 101)) <= set(nos)
    assert all(e['code'] in signal_library.LIBRARY for e in ENTRIES)
    assert len(signal_library.catalogue()) == len(ENTRIES)
    assert sorted(signal_library.KINDS) == sorted(e['code'] for e in ENTRIES if e['core']), 'KINDS stays the 12 core formulas'


@pytest.mark.parametrize('e', ENTRIES, ids=[e['code'] for e in ENTRIES])
def test_every_formula_meets_the_contract(e):
    code = e['code']
    assert re.fullmatch(r'[A-Z][A-Z0-9_]{1,39}', code)
    assert e['role'] in lib.ROLES and set(e['markets']) <= set(lib.MARKETS) and e['markets'], code
    assert set(e['data']) <= set(lib.DATA) and 'bars' in e['data'], code
    assert all(e[k] for k in ('label', 'family', 'equation', 'range', 'reading')), code
    for name, (d, lo, hi) in e['params'].items():
        assert lo <= d <= hi, (code, name)
    assert lib.params_of(code, {}) == e['defaults']

    p = SHORT.get(code, {})
    full = lib.compute(code, p, BARS, CTX)
    assert len(full) == N, code
    scored = [x for x in full if x is not None]
    assert any(x is not None for x in full[-300:]), f'{code} never scores on {N} bars'
    for s, inputs in scored:
        assert math.isfinite(s) and -100 <= s <= 100, (code, s)
        assert all(v is None or (isinstance(v, (int, float)) and math.isfinite(v)) for v in inputs.values()), (code, inputs)
    if e['role'] in ('SIZING', 'PORTFOLIO'):
        assert all(s == 0 for s, _ in scored), f'{code}: sizing and portfolio outputs live in the inputs, not the score'
    named = set().union(*(i.keys() for _, i in scored))
    assert set(e['price_lines']) <= named, (code, set(e['price_lines']) - named)

    assert lib.compute(code, p, BARS, CTX) == full, f'{code} is not deterministic'
    cut = lib.compute(code, p, BARS[:CUT], _cut(CTX, CUT))
    assert [None if x is None else round(x[0], 6) for x in cut] == [None if x is None else round(x[0], 6) for x in full[:CUT]], f'{code} looks ahead'

    missing = [d for d in e['data'] if d not in lib.COLLECTED]
    if missing:
        assert lib.compute(code, p, BARS, {}) == [None] * N, f'{code} must not score without {missing}'
        assert lib.status(e) == ('NEEDS_DATA', missing)
    else:
        assert lib.compute(code, p, BARS, {}) == full, f'{code} must not depend on context it does not declare'


def test_parameters_are_checked_against_their_ranges():
    with pytest.raises(Exception, match='between'):
        lib.params_of('SUPERTREND', {'multiplier': 50})
    with pytest.raises(Exception, match='smaller than'):
        lib.params_of('TRIPLE_MA', {'fast': 30, 'mid': 20})
    with pytest.raises(Exception, match='no parameter'):
        lib.params_of('CCI', {'nope': 1})
    assert lib.params_of('EMA_TREND', {'fast': 5}) == {'fast': 5, 'slow': 21, 'scale': 1.0}, 'core formulas keep their own rules'


def test_any_signal_drives_a_strategy_and_filters_gate_it():
    params = {'timeframe': 'M15', 'components': [{'kind': 'SUPERTREND', 'weight': 1}, {'kind': 'TSI', 'weight': 1}], 'entry': 30, 'exit': 5}
    run = algorithms.run('SIGNAL_BLEND', params, BARS, [{} for _ in BARS])
    assert any(x['change'] for x in run), 'a library signal can drive a strategy'
    gated = algorithms.run('SIGNAL_BLEND', {**params, 'gates': [{'kind': 'CHOPPINESS', 'min_score': 100, 'max_score': 100}]}, BARS, [{} for _ in BARS])
    assert sum(1 for x in gated if x['change']) < sum(1 for x in run if x['change']), 'a filter keeps the strategy out when its score is outside the band'
    with pytest.raises(Exception, match='SIGNAL'):
        strategy_registry.validate_parameters('SIGNAL_BLEND', {**params, 'components': [{'kind': 'VOL_TARGET', 'weight': 1}]})
    with pytest.raises(Exception, match='data'):
        strategy_registry.validate_parameters('SIGNAL_BLEND', {**params, 'components': [{'kind': 'PUT_CALL_RATIO', 'weight': 1}]})


def test_worked_example_for_a_library_formula():
    s, inputs = lib.compute('CCI', {}, BARS)[-1]
    text = signal_library.worked('CCI', lib.params_of('CCI', {}), s, inputs)
    assert f'{s:+.1f}' in text and 'cci =' in text


READY_SIGNALS = [e for e in ENTRIES if e['role'] == 'SIGNAL' and lib.status(e)[0] == 'READY' and lib.warmup(e['code'], {}, 'M15') is not None]


@pytest.mark.parametrize('e', READY_SIGNALS, ids=[e['code'] for e in READY_SIGNALS])
def test_a_strategy_scores_on_the_warm_up_it_asks_for(e):
    """0.71.2 regression: runtime, backtests and scans load algorithms.warmup() bars; with library defaults that window
    must be enough for the formula to give a value (it was a guessed 78 bars, so long look-backs never scored)."""
    p = {'timeframe': 'M15', 'components': [{'kind': e['code'], 'weight': 1}], 'entry': 30, 'exit': 5}
    need = algorithms.warmup('SIGNAL_BLEND', p)
    window = BARS[-(need + 2):] if need + 2 <= N else None
    if window is None:
        pytest.skip(f"{e['code']} needs {need} bars, more than the {N}-bar test series")
    assert signal_library.compute(e['code'], {}, window)[-1] is not None, f"{e['code']}: no value on the deciding bar after the {need}-bar warm-up"


def test_a_formula_without_values_on_the_timeframe_is_refused():
    with pytest.raises(Exception, match='no value on D1'):
        strategy_registry.validate_parameters('SIGNAL_BLEND', {'timeframe': 'D1', 'components': [{'kind': 'OPENING_RANGE_BREAKOUT', 'weight': 1}]})
    assert lib.warmup('OPENING_RANGE_BREAKOUT', {}, 'M15') is not None and lib.warmup('TSMOM', {}, 'D1') > 252
