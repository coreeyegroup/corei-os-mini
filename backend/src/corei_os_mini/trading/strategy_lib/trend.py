"""Strategy library · trend following (4–10): triple MA, Supertrend, Parabolic SAR, Ichimoku, Hull MA, KAMA, regression trend.

Why it exists: the professional trend formulas beyond the core EMA/SMA/MACD (1–3), each scored −100…+100.
Purpose: one registered function per formula. Must never: look at a later bar. Dependencies: strategy_lib.series.
Consumers: the strategy_lib registry. Architectural position: Stage 3 formulas.
"""
from __future__ import annotations

import math

from . import strategy
from .series import atr, clamp, cols, ema, highest, linreg, lowest, score_rows, sign, wma

FX_IDX = 'FX Idx Eq Cmd Crypto'


@strategy(no=4, code='TRIPLE_MA', label='Triple moving average', family='Trend', role='SIGNAL', markets='FX Idx',
          params={'fast': (5, 2, 200), 'mid': (20, 3, 400), 'slow': (50, 4, 1000)}, price_lines=('ma_fast', 'ma_mid', 'ma_slow'),
          equation='score = 50·sign(EMA_fast − EMA_mid) + 50·sign(EMA_mid − EMA_slow)', range='−100, −50, 0, +50, +100',
          reading='+100 = fast > mid > slow (strong uptrend, long only); −100 = fully bearish order; 0 or ±50 = mixed, no trade')
def triple_ma(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    f, m, s = ema(c, p['fast']), ema(c, p['mid']), ema(c, p['slow'])
    return score_rows(len(c), lambda i: None if s[i] is None else
                      (50 * sign(f[i] - m[i]) + 50 * sign(m[i] - s[i]), {'ma_fast': f[i], 'ma_mid': m[i], 'ma_slow': s[i]}))


@strategy(no=5, code='SUPERTREND', label='Supertrend', family='Trend', role='SIGNAL', markets='Idx F&O FX Crypto',
          params={'period': (10, 2, 200), 'multiplier': (3.0, 0.5, 10.0)}, price_lines=('supertrend',),
          equation='bands = (H+L)/2 ± m·ATRₙ (final bands only tighten); trend flips when C closes through the line; '
                   'score = trend × min(100, 50 + 50·|C − line| ÷ (m·ATR))',
          range='−100…−50 (down), +50…+100 (up)', reading='positive = price above the line (long, the line is the trailing stop); negative = below (short); sign flip = entry/exit')
def supertrend(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    a, m = atr(h, lo, c, p['period']), p['multiplier']
    up = dn = None
    trend, out = 1, []
    for i in range(len(c)):
        if a[i] is None:
            out.append(None); continue
        mid = (h[i] + lo[i]) / 2
        bu, bd = mid - m * a[i], mid + m * a[i]
        up = bu if up is None or c[i - 1] < up else max(bu, up)
        dn = bd if dn is None or c[i - 1] > dn else min(bd, dn)
        if trend == 1 and c[i] < up:
            trend = -1
        elif trend == -1 and c[i] > dn:
            trend = 1
        line = up if trend == 1 else dn
        out.append((trend * min(100, 50 + 50 * abs(c[i] - line) / (m * a[i])), {'supertrend': line, 'atr': a[i]}))
    return score_rows(len(c), lambda i: out[i])


@strategy(no=6, code='PARABOLIC_SAR', label='Parabolic SAR', family='Trend', role='SIGNAL', markets='FX Idx Cmd',
          params={'step': (0.02, 0.001, 0.2), 'max_af': (0.2, 0.01, 1.0)}, price_lines=('sar',),
          equation='SARₜ₊₁ = SARₜ + AF·(EP − SARₜ); AF starts at step, +step at each new extreme EP, capped at max; '
                   'score = side × min(100, 100·|C − SAR| ÷ (2·ATR14))',
          range='−100…+100', reading='positive = dots below price (uptrend), negative = above (downtrend); a flip reverses the side')
def parabolic_sar(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    a = atr(h, lo, c, 14)
    out = [None]
    if len(c) < 2:
        return [None] * len(c)
    long, af, ep, sar = c[1] >= c[0], p['step'], h[0], lo[0]
    for i in range(1, len(c)):
        sar = sar + af * (ep - sar)
        if long:
            sar = min(sar, lo[i - 1], lo[i - 2] if i > 1 else lo[i - 1])
            if lo[i] < sar:
                long, sar, ep, af = False, ep, lo[i], p['step']
            elif h[i] > ep:
                ep, af = h[i], min(p['max_af'], af + p['step'])
        else:
            sar = max(sar, h[i - 1], h[i - 2] if i > 1 else h[i - 1])
            if h[i] > sar:
                long, sar, ep, af = True, ep, h[i], p['step']
            elif lo[i] < ep:
                ep, af = lo[i], min(p['max_af'], af + p['step'])
        out.append(None if a[i] is None else ((1 if long else -1) * min(100, 100 * abs(c[i] - sar) / (2 * a[i])), {'sar': sar}))
    return score_rows(len(c), lambda i: out[i])


@strategy(no=7, code='ICHIMOKU', label='Ichimoku Kinko Hyo', family='Trend', role='SIGNAL', markets='FX Idx Crypto',
          params={'tenkan': (9, 2, 100), 'kijun': (26, 3, 200), 'senkou': (52, 4, 400)},
          price_lines=('tenkan', 'kijun', 'senkou_a', 'senkou_b'),
          equation='Tenkan = (HH9+LL9)/2; Kijun = (HH26+LL26)/2; cloud now = Senkou A (Tenkan+Kijun)/2 and Senkou B (HH52+LL52)/2 '
                   'computed 26 bars ago; score = 40·cloud side + 30·sign(Tenkan − Kijun) + 30·sign(C − C₋₂₆)',
          range='−100…+100', reading='+100 = above the cloud, Tenkan > Kijun, Chikou above price (strong long); −100 = all bearish; inside the cloud = weak')
def ichimoku(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    t, k, s, d = p['tenkan'], p['kijun'], p['senkou'], p['kijun']
    mid = lambda n, i: None if i - n + 1 < 0 else (highest(h, n, i) + lowest(lo, n, i)) / 2  # noqa: E731

    def f(i):
        j = i - d
        if j - s + 1 < 0:
            return None
        ten, kij = mid(t, i), mid(k, i)
        sa, sb = (mid(t, j) + mid(k, j)) / 2, mid(s, j)
        side = 1 if c[i] > max(sa, sb) else -1 if c[i] < min(sa, sb) else 0
        return 40 * side + 30 * sign(ten - kij) + 30 * sign(c[i] - c[i - d]), {'tenkan': ten, 'kijun': kij, 'senkou_a': sa, 'senkou_b': sb}
    return score_rows(len(c), f)


@strategy(no=8, code='HULL_MA', label='Hull moving average', family='Trend', role='SIGNAL', markets='FX Crypto',
          params={'period': (21, 4, 400), 'scale': (1.0, 0.1, 10.0)}, price_lines=('hma',),
          equation='HMAₙ = WMA√n(2·WMAₙ/₂ − WMAₙ); score = 100·(HMAₜ − HMAₜ₋₁) ÷ (scale·0.25·ATR14)',
          range='−100…+100', reading='positive = HMA rising (long), negative = falling (short); reacts faster than an EMA, so more whipsaw')
def hull_ma(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    n = p['period']
    a, b = wma(c, max(1, n // 2)), wma(c, n)
    raw = [None if x is None or y is None else 2 * x - y for x, y in zip(a, b)]
    hma = wma(raw, max(1, int(math.sqrt(n))))
    at = atr(h, lo, c, 14)
    return score_rows(len(c), lambda i: None if i < 1 or hma[i] is None or hma[i - 1] is None or not at[i] else
                      (100 * (hma[i] - hma[i - 1]) / (p['scale'] * 0.25 * at[i]), {'hma': hma[i]}))


@strategy(no=9, code='KAMA', label='Kaufman adaptive moving average', family='Trend', role='SIGNAL', markets='FX Idx',
          params={'period': (10, 2, 200), 'fast': (2, 1, 50), 'slow': (30, 3, 200)}, price_lines=('kama',),
          equation='ER = |C − C₋ₙ| ÷ Σ|ΔC|; SC = [ER·(2/(fast+1) − 2/(slow+1)) + 2/(slow+1)]²; KAMAₜ = KAMAₜ₋₁ + SC·(C − KAMAₜ₋₁); '
                   'score = 100·ER·sign(KAMAₜ − KAMAₜ₋₁)',
          range='−100…+100 (ER 0…1)', reading='large |score| = clean trend in the KAMA slope direction; near 0 = noise (stand aside)')
def kama(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    n, fa, sl = p['period'], 2 / (p['fast'] + 1), 2 / (p['slow'] + 1)
    k, out = None, []
    for i in range(len(c)):
        if i < n:
            out.append(None); continue
        noise = sum(abs(c[j] - c[j - 1]) for j in range(i - n + 1, i + 1))
        er = abs(c[i] - c[i - n]) / noise if noise else 0.0
        sc = (er * (fa - sl) + sl) ** 2
        prev = c[i - 1] if k is None else k
        k = prev + sc * (c[i] - prev)
        out.append((100 * er * sign(k - prev), {'kama': k, 'efficiency_ratio': er}))
    return score_rows(len(c), lambda i: out[i])


@strategy(no=10, code='LINREG_TREND', label='Linear regression trend', family='Trend', role='SIGNAL', markets='FX Idx Eq',
          params={'period': (50, 5, 500)}, price_lines=('regression',),
          equation='fit C = a + b·t over n bars; score = 100·R²·sign(b)', range='−100…+100 (R² 0…1)',
          reading='> +70 = steady uptrend (R² > 0.7); < −70 = steady downtrend; |score| < 30 = no reliable trend')
def linreg_trend(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    n = p['period']

    def f(i):
        if i < n - 1:
            return None
        b, a, r2 = linreg(c[i - n + 1: i + 1])
        return 100 * r2 * sign(b), {'slope': b, 'r2': r2, 'regression': a + b * (n - 1)}
    return score_rows(len(c), f)


_ = clamp
