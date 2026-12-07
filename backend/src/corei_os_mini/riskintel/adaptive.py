"""Adaptive limits (1.28.0, R18): a limit tightens when volatility rises, never loosens.

Why it exists: a fixed limit allows the same size in a calm and a violent market. With `adaptive` on, a limit's
value is multiplied by min(1, normal volatility ÷ current volatility), never below its floor (default 0.5). The
volatility ratio comes from the instrument's own D1 returns: short look-back (20) vs long (250), both configurable.
Purpose: multiplier(db, account_id, instrument_id, floor) → (Decimal factor, info); effective(row, …) threshold.
Must never: return a factor above 1 (a limit can only tighten); guess when history is short (factor 1, noted);
use floating point for the threshold itself (the factor is converted to Decimal and rounded to 4 places).
Dependencies: trading.var (_returns), riskintel.settings. Consumers: trading.risk.check, riskintel.monitor.
Architectural position: Stage 5, input to limits.
"""
from __future__ import annotations

import time
from decimal import Decimal

_cache: dict = {}


def _pstdev(xs: list) -> Decimal:
    m = sum(xs, Decimal(0)) / len(xs)
    return (sum(((x - m) ** 2 for x in xs), Decimal(0)) / len(xs)).sqrt()


def ratio(db, account_id, instrument_id) -> tuple[Decimal | None, str]:
    from . import settings
    lb = settings.get(db)['adaptive_lookback']
    key = (str(account_id), str(instrument_id), int(time.time() // 300))
    if key in _cache:
        return _cache[key]
    from ..trading.var import _returns
    rets, problem = _returns(db, account_id, instrument_id, 'D1', int(lb['long']))
    vals = [Decimal(v) for _, v in sorted(rets.items())]   # Decimal throughout (no binary floating point in risk)
    if problem or len(vals) < int(lb['short']) + 10:
        out = (None, problem or f'only {len(vals)} daily returns')
    else:
        short, long_ = _pstdev(vals[-int(lb['short']):]), _pstdev(vals)
        out = (short / long_ if long_ > 0 else None, 'ok' if long_ > 0 else 'no movement')
    _cache[key] = out
    if len(_cache) > 2000:
        _cache.clear()
    return out


def multiplier(db, account_id, instrument_id, floor) -> tuple[Decimal, dict]:
    r, note = ratio(db, account_id, instrument_id)
    if r is None or r <= 1:
        return Decimal(1), {'vol_ratio': str(r) if r is not None else None, 'note': note, 'factor': '1'}
    f = max(Decimal(str(floor)), min(Decimal(1), (1 / r).quantize(Decimal('0.0001'))))
    return f, {'vol_ratio': str(r.quantize(Decimal('0.001'))), 'note': note, 'factor': str(f)}
