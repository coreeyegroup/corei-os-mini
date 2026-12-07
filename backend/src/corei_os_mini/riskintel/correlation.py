"""Correlation-aware risk (1.29.0, RI-06): size new risk by how much it adds to what is already held.

Why it exists: three long positions in instruments that move together are one large bet. Sizing each on its own
volatility (ATR, % risk) ignores that. Leading portfolio risk systems size the marginal position by its correlation
with the book; a hedge is not enlarged by COREI (sizing only ever shrinks), but a doubling-up is cut.
Purpose: ewma(series) (EWMA correlation, λ 0.94, RiskMetrics convention, in Decimal); book(db, account, mode)
(matrix, volatilities, diversification ratio); factor(db, account, instrument, side, mode) → (multiplier ≤ 1, info)
used by trading.risk.size when Risk settings › correlation_sizing.on is set.
Must never: enlarge an order (the multiplier is capped at 1); use binary floating point; size on fewer than 30 shared
returns (the multiplier is then 1 and the reason is stated).
Dependencies: trading.var (book, returns). Consumers: trading.risk.size, riskintel_api (Risk › Correlation).
Architectural position: Stage 5, sizing input; Stage 2 intelligence used by risk.
"""
from __future__ import annotations

from decimal import Decimal

from ..trading.common import D, ZERO
from . import settings

LAMBDA = Decimal('0.94')
ONE = Decimal(1)


def ewma(series: dict[str, list[Decimal]]) -> tuple[dict, dict]:
    names = list(series)
    n = min((len(v) for v in series.values()), default=0)
    if n < 2:
        return {}, {}
    s = {k: v[-n:] for k, v in series.items()}
    w = [(1 - LAMBDA) * LAMBDA ** (n - 1 - i) for i in range(n)]
    tw = sum(w, ZERO)
    mean = {k: sum((wi * x for wi, x in zip(w, v)), ZERO) / tw for k, v in s.items()}

    def cov(a, b):
        return sum((wi * (x - mean[a]) * (y - mean[b]) for wi, x, y in zip(w, s[a], s[b])), ZERO) / tw
    var = {k: cov(k, k) for k in names}
    corr = {a: {b: (ONE if a == b else (cov(a, b) / (var[a] * var[b]).sqrt() if var[a] > 0 and var[b] > 0 else None)) for b in names} for a in names}
    return corr, {k: v.sqrt() for k, v in var.items()}


def _aligned(db, account_id, ids: list[str], n: int = 250) -> tuple[dict, int, list]:
    from ..trading.common import settings as ts
    from ..trading.var import _returns
    tf = ts(db).get('var_timeframe') or 'D1'
    rets, missing = {}, []
    for i in ids:
        r, problem = _returns(db, account_id, i, tf, n)
        if problem or not r:
            missing.append(i)
        else:
            rets[i] = r
    common = sorted(set.intersection(*(set(v) for v in rets.values()))) if rets else []
    return {k: [v[t] for t in common] for k, v in rets.items()}, len(common), missing


def book(db, account_id, mode: str | None = None) -> dict:
    from ..trading import var
    b = [x for x in var._book(db, account_id, None, mode) if x['value']]
    if not b:
        return {'positions': 0, 'matrix': None, 'note': 'no open positions'}
    series, n, missing = _aligned(db, account_id, [x['instrument_id'] for x in b])
    if n < 30:
        return {'positions': len(b), 'matrix': None, 'observations': n, 'note': f'{n} shared returns: at least 30 are needed', 'missing': missing}
    corr, vol = ewma(series)
    sym = {x['instrument_id']: x['symbol'] for x in b}
    vals = {x['instrument_id']: x['value'] for x in b if x['instrument_id'] in series}
    ids = list(vals)
    port = sum((vals[a] * vals[c] * vol[a] * vol[c] * (corr[a][c] or ZERO) for a in ids for c in ids), ZERO)
    port_vol = port.sqrt() if port > 0 else ZERO
    undiv = sum((abs(vals[a]) * vol[a] for a in ids), ZERO)
    return {'positions': len(b), 'observations': n, 'lambda': str(LAMBDA),
            'matrix': {sym[a]: {sym[c]: (str(corr[a][c].quantize(Decimal('0.001'))) if corr[a][c] is not None else None) for c in ids} for a in ids},
            'diversification_ratio': str((undiv / port_vol).quantize(Decimal('0.01'))) if port_vol else None,
            'portfolio_vol': str(port_vol.quantize(Decimal('0.01'))), 'undiversified_vol': str(undiv.quantize(Decimal('0.01'))), 'missing': missing,
            'note': 'Diversification ratio = sum of stand-alone risks / book risk (1 = no diversification).'}


def factor(db, account_id, instrument_id, side: str, mode: str | None = None) -> tuple[Decimal, dict]:
    """Multiplier for a new position: 1 − strength × (value-weighted, direction-signed correlation with the book),
    floored, never above 1. Off, no book, or too little data → 1 with the reason."""
    cfg = settings.get(db).get('correlation_sizing') or {}
    if not cfg.get('on'):
        return ONE, {'note': 'correlation sizing is off'}
    from ..trading import var
    held = [x for x in var._book(db, account_id, None, mode) if x['value'] and x['instrument_id'] != str(instrument_id)]
    if not held:
        return ONE, {'note': 'nothing else held'}
    series, n, missing = _aligned(db, account_id, [str(instrument_id)] + [x['instrument_id'] for x in held])
    if n < 30 or str(instrument_id) not in series:
        return ONE, {'note': f'{n} shared returns (30 needed)', 'missing': missing}
    corr, _ = ewma(series)
    sign = ONE if side == 'BUY' else -ONE
    gross = sum((abs(x['value']) for x in held if x['instrument_id'] in series), ZERO)
    if not gross:
        return ONE, {'note': 'held positions have no returns'}
    rho = sum(((abs(x['value']) / gross) * (ONE if x['value'] > 0 else -ONE) * sign * (corr[str(instrument_id)][x['instrument_id']] or ZERO)
               for x in held if x['instrument_id'] in series), ZERO)
    if rho < D(cfg.get('min_corr', '0.3')):
        return ONE, {'weighted_correlation': str(rho.quantize(Decimal('0.001'))), 'note': 'adds diversification or little overlap: no cut'}
    f = max(D(cfg.get('floor', '0.25')), min(ONE, ONE - D(cfg.get('strength', '0.5')) * rho)).quantize(Decimal('0.0001'))
    return f, {'weighted_correlation': str(rho.quantize(Decimal('0.001'))), 'factor': str(f), 'observations': n}
