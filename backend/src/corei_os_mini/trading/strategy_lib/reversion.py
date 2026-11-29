"""Strategy library · mean reversion and statistics (34–40): Ornstein–Uhlenbeck, Hurst exponent, variance ratio, envelope,
Connors RSI-2, Kalman fair value, distance from the moving average.

Why it exists: the statistical reversion formulas beyond the core z-score, Bollinger and VWAP reversion (31–33).
Purpose: one registered function per formula. Hurst and the variance ratio are FILTERs (+100 trending, −100 mean-
reverting); the rest are SIGNALs. Must never: look at a later bar. Dependencies: strategy_lib.series.
Consumers: the strategy_lib registry. Architectural position: Stage 3 formulas.
"""
from __future__ import annotations

import math

from . import strategy
from .series import clamp, cols, logret, ols, rsi, score_rows, sd, sma


@strategy(no=34, code='OU_REVERSION', label='Ornstein–Uhlenbeck reversion (half-life)', family='Mean reversion', role='SIGNAL',
          markets='FX Idx', params={'period': (100, 20, 2000), 'zmax': (2.0, 0.5, 5.0), 'max_half_life': (20.0, 1.0, 500.0)},
          price_lines=('ou_mean',),
          equation='fit ΔCₜ = a + b·Cₜ₋₁ over n bars; θ = −ln(1+b); half-life = ln2 ÷ θ; mean μ = −a ÷ b; z = (C − μ) ÷ σ(residuals)·√(−2b); '
                   'score = −100·z ÷ zmax when half-life ≤ max, else 0',
          range='−100…+100', reading='positive = below its fitted mean with a fast enough pull back (buy); negative = above (sell); 0 = too slow to revert')
def ou(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    n = p['period']

    def f(i):
        if i < n:
            return None
        x, y = c[i - n: i], [c[j] - c[j - 1] for j in range(i - n + 1, i + 1)]
        b, a = ols(x, y)
        if b >= 0 or b <= -1:
            return 0.0, {'half_life': None, 'ou_mean': None, 'z': None}
        theta = -math.log(1 + b)
        res = sd([y[k] - a - b * x[k] for k in range(n)]) or 0.0
        mu, eq = -a / b, res / math.sqrt(-2 * b) if res else 0.0
        z = (c[i] - mu) / eq if eq else 0.0
        hl = math.log(2) / theta
        return (-100 * z / p['zmax'] if hl <= p['max_half_life'] else 0.0), {'half_life': hl, 'ou_mean': mu, 'z': z}
    return score_rows(len(c), f)


def _hurst(r: list[float]) -> float | None:
    pts = []
    for size in (8, 16, 32, 64, 128):
        if size * 2 > len(r):
            break
        rs = []
        for k in range(0, len(r) - size + 1, size):
            w = r[k: k + size]
            m = sum(w) / size
            cum, lo, hi = 0.0, 0.0, 0.0
            for x in w:
                cum += x - m
                lo, hi = min(lo, cum), max(hi, cum)
            s = math.sqrt(sum((x - m) ** 2 for x in w) / size)
            if s > 0:
                rs.append((hi - lo) / s)
        if rs:
            pts.append((math.log(size), math.log(sum(rs) / len(rs))))
    if len(pts) < 2:
        return None
    b, _ = ols([x for x, _ in pts], [y for _, y in pts])
    return b


@strategy(no=35, code='HURST_REGIME', label='Hurst exponent regime', family='Mean reversion', role='FILTER', markets='FX Idx Eq F&O Cmd Crypto',
          params={'period': (128, 32, 2000)},
          equation='rescaled range: log(R/S) ∝ H·log(size) over window sizes 8…128 of log returns; score = 200·(H − 0.5)',
          range='H 0…1 → score −100…+100', reading='H < 0.5 (negative) = mean-reverting, use reversion formulas; ≈ 0.5 = random walk; H > 0.5 (positive) = trending')
def hurst(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    r, n = logret(c), p['period']

    def f(i):
        w = r[i - n + 1: i + 1] if i >= n else None
        if not w or any(x is None for x in w):
            return None
        hh = _hurst(w)
        return None if hh is None else (200 * (hh - 0.5), {'hurst': hh})
    return score_rows(len(c), f)


@strategy(no=36, code='VARIANCE_RATIO', label='Variance ratio test', family='Mean reversion', role='FILTER', markets='FX Idx',
          params={'period': (100, 20, 2000), 'q': (4, 2, 50)},
          equation='VR(q) = Var(q-bar returns) ÷ (q·Var(1-bar returns)) over n bars; score = 100·(VR − 1) ÷ 0.5',
          range='VR > 0 (1 = random walk) → score −100…+100', reading='VR < 1 (negative) = mean reversion; VR > 1 (positive) = momentum; choose the family accordingly')
def variance_ratio(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    n, q = p['period'], p['q']

    def f(i):
        if i < n + q or any(x <= 0 for x in c[i - n - q: i + 1]):
            return None
        r1 = [math.log(c[j] / c[j - 1]) for j in range(i - n + 1, i + 1)]
        rq = [math.log(c[j] / c[j - q]) for j in range(i - n + 1, i + 1)]
        v1, vq = sd(r1), sd(rq)
        if not v1:
            return None
        vr = (vq ** 2) / (q * v1 ** 2)
        return 100 * (vr - 1) / 0.5, {'variance_ratio': vr}
    return score_rows(len(c), f)


@strategy(no=37, code='ENVELOPE', label='Moving-average envelope', family='Mean reversion', role='SIGNAL', markets='Idx Eq',
          params={'period': (20, 2, 400), 'pct': (2.0, 0.05, 20.0)}, price_lines=('middle', 'upper', 'lower'),
          equation='bands = SMAₙ·(1 ± p%); score = −100·(C − SMA) ÷ (SMA·p%)',
          range='−100…+100', reading='+100 = at or below the lower band (fade back up to the SMA); −100 = at or above the upper band')
def envelope(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    m, k = sma(c, p['period']), p['pct'] / 100
    return score_rows(len(c), lambda i: None if m[i] is None else
                      (-100 * (c[i] - m[i]) / (m[i] * k), {'middle': m[i], 'upper': m[i] * (1 + k), 'lower': m[i] * (1 - k)}))


@strategy(no=38, code='CONNORS_RSI2', label='Connors RSI-2', family='Mean reversion', role='SIGNAL', markets='Idx Eq',
          params={'rsi_period': (2, 2, 10), 'trend': (200, 20, 500), 'buy': (10.0, 1.0, 40.0), 'sell': (90.0, 60.0, 99.0)},
          price_lines=('trend_sma',),
          equation='RSI2 with trend filter SMA200: above it, score = 100·(buy − RSI2) ÷ buy when RSI2 < buy (else 0); below it, '
                   '−100·(RSI2 − sell) ÷ (100 − sell) when RSI2 > sell',
          range='−100…+100', reading='positive = buy the dip in an uptrend (exit when C > SMA5); negative = sell the rip in a downtrend; 0 = no setup')
def connors(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    r, t = rsi(c, p['rsi_period']), sma(c, p['trend'])

    def f(i):
        if r[i] is None or t[i] is None:
            return None
        s = 0.0
        if c[i] > t[i] and r[i] < p['buy']:
            s = 100 * (p['buy'] - r[i]) / p['buy']
        elif c[i] < t[i] and r[i] > p['sell']:
            s = -100 * (r[i] - p['sell']) / (100 - p['sell'])
        return s, {'rsi2': r[i], 'trend_sma': t[i]}
    return score_rows(len(c), f)


@strategy(no=39, code='KALMAN_FAIR_VALUE', label='Kalman filter fair value', family='Mean reversion', role='SIGNAL', markets='FX Crypto',
          params={'responsiveness': (0.01, 0.0001, 1.0), 'period': (50, 10, 1000), 'zmax': (2.0, 0.5, 5.0)}, price_lines=('fair_value',),
          equation='x̂ₜ = x̂ₜ₋₁ + K·(C − x̂ₜ₋₁); P = P + q, K = P ÷ (P + 1), P = (1 − K)·P (q = responsiveness); '
                   'z = (C − x̂) ÷ σₙ(C − x̂); score = −100·z ÷ zmax',
          range='−100…+100', reading='positive = price below its filtered fair value (buy); negative = above (sell); adapts faster than a moving average')
def kalman_fair(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    x, pv, q, res = None, 1.0, p['responsiveness'], []
    fair = []
    for v in c:
        if x is None:
            x = v
        pv += q
        k = pv / (pv + 1)
        x, pv = x + k * (v - x), (1 - k) * pv
        fair.append(x)
        res.append(v - x)
    n = p['period']

    def f(i):
        if i < n:
            return None
        s = sd(res[i - n + 1: i + 1])
        z = res[i] / s if s else 0.0
        return -100 * z / p['zmax'], {'fair_value': fair[i], 'z': z}
    return score_rows(len(c), f)


@strategy(no=40, code='MA_DEVIATION', label='Distance from the moving average', family='Mean reversion', role='SIGNAL', markets='Idx Eq',
          params={'period': (50, 5, 500), 'lookback': (250, 50, 2000)},
          equation='d = (C − SMAₙ) ÷ SMAₙ; percentile of d among its last `lookback` values; score = −2·(percentile − 50)',
          range='percentile 0…100 → score −100…+100', reading='−100 = the most stretched above the average in the look-back (fade or take profit); +100 = most washed-out below')
def ma_deviation(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    m = sma(c, p['period'])
    d = [None if x is None else (c[i] - x) / x for i, x in enumerate(m)]
    lb = p['lookback']

    def f(i):
        w = d[i - lb + 1: i + 1] if i >= lb - 1 else None
        if not w or any(x is None for x in w):
            return None
        pct = 100 * sum(1 for x in w if x < d[i]) / (len(w) - 1 or 1)
        return -2 * (pct - 50), {'deviation': d[i], 'percentile': pct}
    return score_rows(len(c), f)


_ = clamp
