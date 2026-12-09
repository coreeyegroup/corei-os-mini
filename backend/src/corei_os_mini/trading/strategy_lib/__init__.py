"""Strategy library (0.71.0): every strategy formula the platform knows, in one registry that grows by adding files.

Why it exists: the desk needs a hundred professional strategies now and room for a thousand more. Each must reach every
stage the same way (signal board, research, strategies, backtests, runtime, the workspace chart) without anyone
wiring it in, and each must be checked the same way before it can be trusted.
Purpose:
  @strategy(...)   registers one formula with its full description: number, code, label, family, role, markets, data it
                   needs, parameters with default and allowed range, equation, value range, how to read the range,
                   horizon and which outputs are prices (drawn on the price chart).
  REGISTRY         code -> entry (the 12 core formulas of trading.signal_library first, then every family module).
  compute          per bar None (warming up or data missing) or (score, inputs), using only bars up to that bar.
  params_of        defaults merged with the caller's values, each checked against its range.
  catalogue        what screens list: every entry with status READY (bars and volume are enough) or NEEDS_DATA.
Roles: SIGNAL (score −100 strong short … +100 strong long; can drive a strategy), FILTER (+100 favours trend / risk-on,
−100 favours ranges / risk-off; gates a strategy), SIZING and PORTFOLIO (how much; value in the inputs), STRUCTURE
(an options structure; score = how favourable conditions are).
Data: 'bars' (OHLC), 'volume' (tick volume in FX), 'intraday' (needs intraday bars), and context the caller passes:
'second'/'third' (other symbols, aligned bar by bar), 'universe' (symbol -> closes), 'rates', 'macro', 'funding',
'depth', 'options', 'oi'. A formula without its context returns None on every bar: it never guesses.
Adding a strategy: write one decorated function in a family module (or a new module in this package); it is found
automatically, appears in every screen, and tests/test_strategy_library.py checks it (metadata, range, determinism,
no look-ahead, behaviour without its data) with no test to write. Changing an existing formula's maths changes the
results of every strategy that uses it: add a new code instead (e.g. _V2) and deprecate the old one.
Must never: look at a later bar, use money values (scores are dimensionless analytics), or report a score it could not
compute (missing data is None, not 0).
Dependencies: trading.signal_library (the 12 core formulas). Consumers: signal_library (LIBRARY), algorithms
(SIGNAL_BLEND), trading.chart, trading_api, formulas.
Architectural position: Stage 3 formulas used by Stage 4 strategies.
"""
from __future__ import annotations

import importlib
import pkgutil
import threading
from typing import Callable

from fastapi import HTTPException

ROLES = ('SIGNAL', 'FILTER', 'SIZING', 'PORTFOLIO', 'STRUCTURE')
DATA = ('bars', 'volume', 'intraday', 'second', 'third', 'universe', 'rates', 'macro', 'funding', 'depth', 'options', 'oi')
COLLECTED = {'bars', 'volume', 'intraday'}          # what the platform collects today
MARKETS = ('FX', 'Idx', 'Eq', 'F&O', 'Cmd', 'Crypto')
REGISTRY: dict[str, dict] = {}


def strategy(*, no: int, code: str, label: str, family: str, role: str, markets: str, params: dict, equation: str,
             range: str, reading: str, horizon: str = 'next few bars', data: tuple = ('bars',), price_lines: tuple = (),
             detail: str = '') -> Callable:
    """Register fn(bars, p, ctx) -> list[None | (score, inputs)]. params: name -> (default, minimum, maximum)."""
    def wrap(fn: Callable) -> Callable:
        if code in REGISTRY:
            raise ValueError(f'Strategy code {code} is registered twice.')
        REGISTRY[code] = {'no': no, 'code': code, 'label': label, 'family': family, 'role': role, 'markets': markets.split(),
                          'data': list(data), 'params': params, 'defaults': {k: v[0] for k, v in params.items()},
                          'equation': equation, 'range': range, 'reading': reading, 'horizon': horizon, 'detail': detail or reading,
                          'price_lines': list(price_lines), 'fn': fn, 'core': False}
        return fn
    return wrap


def _load() -> None:
    from .. import signal_library as core
    from . import core_map
    for code, meta in core_map.CORE.items():   # the 12 core formulas keep their code, maths and graphs
        k = core.KINDS[code]
        REGISTRY[code] = {'no': meta['no'], 'code': code, 'label': k['label'], 'family': meta['family'], 'role': 'SIGNAL',
                          'markets': meta['markets'].split(), 'data': ['bars'] + (['volume'] if code == 'VWAP_REVERSION' else []),
                          'params': {n: (v, 1 if isinstance(v, int) else 0.01, 100000) for n, v in k['defaults'].items()},
                          'defaults': dict(k['defaults']), 'equation': k['equation'], 'range': meta['range'], 'reading': meta['reading'],
                          'horizon': k['horizon'], 'detail': k['detail'], 'price_lines': meta.get('price_lines', []),
                          'fn': lambda bars, p, ctx, _f=k['fn']: _f(bars, p), 'core': True}
    for m in pkgutil.iter_modules(__path__):
        if m.name not in ('core_map', 'series'):
            importlib.import_module(f'{__name__}.{m.name}')


_LOCK = threading.RLock()
_STATE = {'loaded': False, 'loading': False}


def loaded() -> bool:
    """True once every family module has registered its formulas (1.35.2)."""
    return _STATE['loaded']


def _ensure() -> dict[str, dict]:
    """The whole registry. The first caller loads it under a lock; other threads wait until loading has finished instead
    of reading a half-filled registry (1.35.2). A module that reads the registry while it is itself being imported by
    the loading thread gets what is registered so far, as before."""
    if _STATE['loaded']:
        return REGISTRY
    with _LOCK:
        if not _STATE['loaded'] and not _STATE['loading']:
            _STATE['loading'] = True
            try:
                _load()
                _STATE['loaded'] = True
            finally:
                _STATE['loading'] = False
    return REGISTRY


def get(code: str) -> dict:
    reg = _ensure()
    if code not in reg:
        raise HTTPException(422, f'Unknown strategy formula {code}.')
    return reg[code]


def params_of(code: str, params: dict | None) -> dict:
    e = get(code)
    if e['core']:
        from .. import signal_library
        return signal_library.core_params_of(code, params)
    out = dict(e['defaults'])
    for k, v in (params or {}).items():
        if k not in out:
            raise HTTPException(422, f'{code} has no parameter {k}; it has {", ".join(out)}.')
        try:
            v = type(out[k])(v)
        except (TypeError, ValueError):
            raise HTTPException(422, f'{code}: {k} must be a number.') from None
        lo, hi = e['params'][k][1], e['params'][k][2]
        if not lo <= v <= hi:
            raise HTTPException(422, f'{code}: {k} must be between {lo} and {hi}.')
        out[k] = v
    for a, b in (('fast', 'slow'), ('fast', 'mid'), ('mid', 'slow'), ('exit', 'entry'), ('short', 'long')):
        if a in out and b in out and out[a] >= out[b]:
            raise HTTPException(422, f'{code}: {a} must be smaller than {b}.')
    return out


def compute(code: str, params: dict | None, bars: list[dict], ctx: dict | None = None) -> list:
    e = get(code)
    p = params_of(code, params)
    needs = [d for d in e['data'] if d not in COLLECTED]
    if any(not (ctx or {}).get(d) for d in needs):
        return [None] * len(bars)
    return e['fn'](bars, p, ctx or {})


TF_MIN = {'M1': 1, 'M5': 5, 'M15': 15, 'M30': 30, 'H1': 60, 'H4': 240, 'D1': 1440}


def _probe(tf: str, n: int) -> list[dict]:
    """Deterministic probe bars of a timeframe: a seeded random walk with volume, starting on a Monday 00:00 UTC."""
    import math
    import random
    from datetime import datetime, timedelta, timezone
    rnd, x, out, t0 = random.Random(7), 100.0, [], datetime(2024, 1, 1, tzinfo=timezone.utc)
    for i in range(n):
        o = x
        x = max(1.0, x * (1 + rnd.gauss(0, 0.004) + 0.001 * math.sin(i / 30)))
        out.append({'bar_time': t0 + timedelta(minutes=TF_MIN[tf] * i), 'open': o, 'high': max(o, x) * 1.001, 'low': min(o, x) * 0.999,
                    'close': x, 'ticks': 100 + (i * 37) % 90, 'volume': 0})
    return out


_WARM: dict = {}


def warmup(code: str, params: dict | None, timeframe: str = 'H1') -> int | None:
    """Bars a formula needs before its first value on this timeframe, measured by running it on probe bars (not guessed
    from its parameter names, so a new formula needs nothing declared). None: it never gives a value on this timeframe
    within 6,000 bars (e.g. an intraday-session formula on D1 bars) or it needs data that is not collected."""
    p = params_of(code, params)
    key = (code, tuple(sorted(p.items())), timeframe)
    if key not in _WARM:
        e, found = get(code), None
        if status(e)[0] == 'READY':
            for n in (600, 2500, 6000):
                rows = e['fn'](_probe(timeframe if timeframe in TF_MIN else 'H1', n), p, {})
                found = next((i + 1 for i, r in enumerate(rows) if r is not None), None)
                if found is not None:
                    break
        _WARM[key] = found
    return _WARM[key]


def status(e: dict) -> tuple[str, list[str]]:
    missing = [d for d in e['data'] if d not in COLLECTED]
    return ('NEEDS_DATA' if missing else 'READY'), missing


def catalogue() -> list[dict]:
    out = []
    for e in sorted(_ensure().values(), key=lambda x: x['no']):
        st, missing = status(e)
        out.append({'kind': e['code'], **{k: e[k] for k in ('no', 'label', 'family', 'role', 'markets', 'data', 'defaults', 'equation', 'range',
                                                          'reading', 'horizon', 'detail', 'price_lines', 'core')},
                    'ranges': {k: [v[1], v[2]] for k, v in e['params'].items()}, 'status': st, 'needs': missing})
    return out
