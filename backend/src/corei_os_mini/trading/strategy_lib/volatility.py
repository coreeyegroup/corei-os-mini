"""Strategy library · volatility and regime (42–50): ATR sizing, TTM squeeze, Bollinger bandwidth, implied vs historical
volatility, GARCH(1,1), India VIX regime, volatility term structure, choppiness, two-state volatility regime (HMM).

Why it exists: these decide which strategies may run and how big to trade. Purpose: FILTERs score +100 for trend /
expansion / risk-on and −100 for range / compression / risk-off; ATR sizing is SIZING (its size is in the inputs); the
squeeze is a SIGNAL. Must never: look at a later bar, or score without the context it needs (IV, the VIX series).
Dependencies: strategy_lib.series. Consumers: the strategy_lib registry. Architectural position: Stage 3 formulas.
"""
from __future__ import annotations

import math

from . import strategy
from .series import align, atr, clamp, cols, ema, highest, linreg, logret, lowest, score_rows, sd, sma, stdev, tr


@strategy(no=42, code='ATR_SIZING', label='ATR volatility sizing', family='Volatility & regime', role='SIZING', markets='FX Idx Eq F&O Cmd Crypto',
          params={'period': (14, 2, 200), 'risk_pct': (1.0, 0.05, 10.0), 'stop_atr': (2.0, 0.5, 10.0)},
          equation='ATRₙ = Wilder average of true range; stop distance = k·ATR; units per 100,000 of equity = (risk% × 100,000) ÷ stop distance '
                   '(one unit = one point of price; convert by the contract size)',
          range='size ≥ 0 (score 0)', reading='higher ATR = wider stop and a smaller position; the base of every volatility-scaled stop and size')
def atr_sizing(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    a = atr(h, lo, c, p['period'])
    return score_rows(len(c), lambda i: None if not a[i] else
                      (0.0, {'atr': a[i], 'stop_distance': p['stop_atr'] * a[i], 'units_per_100k': p['risk_pct'] * 1000 / (p['stop_atr'] * a[i])}))


@strategy(no=43, code='TTM_SQUEEZE', label='Bollinger / Keltner squeeze (TTM)', family='Volatility & regime', role='SIGNAL', markets='Idx FX Crypto',
          params={'period': (20, 5, 200), 'deviations': (2.0, 0.5, 5.0), 'keltner': (1.5, 0.5, 5.0), 'scale': (1.0, 0.1, 10.0)},
          equation='squeeze on when SMA±2σ sits inside EMA±1.5·ATR; momentum = regression value now of C − ((HHₙ+LLₙ)/2 + SMAₙ)/2; '
                   'score = 0 while the squeeze is on, else 100·momentum ÷ (scale·ATR)',
          range='−100…+100 (0 during compression)', reading='0 with squeeze on = energy building; when it fires, positive = breakout long, negative = short')
def ttm_squeeze(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    n = p['period']
    m, s, e, a = sma(c, n), stdev(c, n), ema(c, n), atr(h, lo, c, n)
    base = [None if m[i] is None else c[i] - ((highest(h, n, i) + lowest(lo, n, i)) / 2 + m[i]) / 2 for i in range(len(c))]

    def f(i):
        w = base[i - n + 1: i + 1] if i >= n - 1 else None
        if not w or any(x is None for x in w) or not a[i] or s[i] is None:
            return None
        b, a0, _ = linreg(w)
        mom = a0 + b * (n - 1)
        on = (m[i] + p['deviations'] * s[i]) < (e[i] + p['keltner'] * a[i]) and (m[i] - p['deviations'] * s[i]) > (e[i] - p['keltner'] * a[i])
        return (0.0 if on else 100 * mom / (p['scale'] * a[i])), {'squeeze_on': 1.0 if on else 0.0, 'momentum': mom}
    return score_rows(len(c), f)


@strategy(no=44, code='BOLLINGER_BANDWIDTH', label='Bollinger bandwidth', family='Volatility & regime', role='FILTER', markets='FX Idx Eq F&O Cmd Crypto',
          params={'period': (20, 2, 300), 'deviations': (2.0, 0.5, 5.0), 'lookback': (125, 20, 2000)},
          equation='BW = (upper − lower) ÷ middle; percentile of BW among the last `lookback` values; score = 2·(percentile − 50)',
          range='BW ≥ 0 → score −100…+100', reading='−100 = the tightest bands in the look-back (compression: a breakout is near); +100 = widest (expansion, possible exhaustion)')
def bandwidth(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    m, s, k, lb = sma(c, p['period']), stdev(c, p['period']), p['deviations'], p['lookback']
    bw = [None if m[i] is None or not m[i] else 2 * k * s[i] / m[i] for i in range(len(c))]

    def f(i):
        w = bw[i - lb + 1: i + 1] if i >= lb - 1 else None
        if not w or any(x is None for x in w):
            return None
        pct = 100 * sum(1 for x in w if x < bw[i]) / (len(w) - 1 or 1)
        return 2 * (pct - 50), {'bandwidth': bw[i], 'percentile': pct}
    return score_rows(len(c), f)


def _hv(c, n, per_year):
    r = logret(c)
    return [None if i < n else (lambda s: None if s is None else 100 * s * math.sqrt(per_year))(sd(r[i - n + 1: i + 1])) for i in range(len(c))]


@strategy(no=45, code='IV_VS_HV', label='Implied vs historical volatility', family='Volatility & regime', role='FILTER', markets='F&O Idx FX',
          params={'period': (20, 5, 252), 'bars_per_year': (252, 1, 100000)}, data=('bars', 'options'),
          equation='HV = σ(log returns, n)·√(bars per year)·100; IV = at-the-money implied volatility (% a year); score = 100·(IV ÷ HV − 1) ÷ 0.5',
          range='ratio > 0 → score −100…+100', reading='positive = options rich vs realised moves (sell premium, #95–96); negative = cheap (buy options, #97–98)')
def iv_hv(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    hv, opt = _hv(c, p['period'], p['bars_per_year']), align(ctx.get('options'), len(c))
    return score_rows(len(c), lambda i: None if not hv[i] or not opt[i] or not opt[i].get('atm_iv') else
                      (100 * (opt[i]['atm_iv'] / hv[i] - 1) / 0.5, {'hv': hv[i], 'iv': float(opt[i]['atm_iv'])}))


@strategy(no=46, code='GARCH_VOL', label='GARCH(1,1) volatility forecast', family='Volatility & regime', role='FILTER', markets='FX Idx Crypto',
          params={'alpha': (0.08, 0.01, 0.3), 'beta': (0.9, 0.5, 0.99), 'period': (250, 50, 5000), 'bars_per_year': (252, 1, 100000)},
          equation='σ²ₜ = ω + α·r²ₜ₋₁ + β·σ²ₜ₋₁ with ω = (1 − α − β)·long-run variance of the last n returns; '
                   'score = 100·(σ_forecast ÷ σ_long − 1) ÷ 0.5',
          range='−100…+100', reading='positive = volatility rising above normal (cut size, widen stops); negative = calmer than normal (room to add)')
def garch(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    r, n, a, b = logret(c), p['period'], p['alpha'], p['beta']
    if a + b >= 1:
        b = 0.999 - a
    var, out = None, []
    for i in range(len(c)):
        if i < n or any(x is None for x in r[i - n + 1: i + 1]):
            out.append(None); continue
        lv = (sd(r[i - n + 1: i + 1]) or 0.0) ** 2
        var = lv if var is None else (1 - a - b) * lv + a * r[i] ** 2 + b * var
        f, lng = math.sqrt(var), math.sqrt(lv)
        ann = math.sqrt(p['bars_per_year']) * 100
        out.append(None if not lng else (100 * (f / lng - 1) / 0.5, {'garch_vol_pct': f * ann, 'long_run_vol_pct': lng * ann}))
    return score_rows(len(c), lambda i: out[i])


@strategy(no=47, code='INDIA_VIX_REGIME', label='India VIX regime', family='Volatility & regime', role='FILTER', markets='Idx F&O',
          params={'calm': (13.0, 5.0, 40.0), 'fear': (20.0, 8.0, 80.0)}, data=('bars', 'second'),
          equation='VIX = India VIX close (the second series); score = +100 at or below calm, −100 at or above fear, straight line between',
          range='VIX ≈ 10…35 → score −100…+100', reading='+100 calm (option selling and trend trades fit); −100 fear (smaller size, wider stops, buy protection)')
def india_vix(bars, p, ctx):
    v = align(ctx.get('second'), len(bars))
    lo, hi = p['calm'], max(p['fear'], p['calm'] + 0.01)

    def f(i):
        if not v[i]:
            return None
        x = float(v[i]['close'])
        return 100 - 200 * (x - lo) / (hi - lo), {'vix': x}
    return score_rows(len(bars), f)


@strategy(no=48, code='VOL_TERM_STRUCTURE', label='Volatility term structure', family='Volatility & regime', role='FILTER', markets='Idx',
          params={'band': (0.2, 0.05, 1.0)}, data=('bars', 'second', 'third'),
          equation='ratio = front-month volatility index ÷ 3-month index (second ÷ third series, e.g. VIX ÷ VIX3M); score = −100·(ratio − 1) ÷ band',
          range='ratio ≈ 0.8…1.2 → score −100…+100', reading='positive = contango (normal, risk-on); negative = backwardation (stress, cut long exposure)')
def term_structure(bars, p, ctx):
    a, b = align(ctx.get('second'), len(bars)), align(ctx.get('third'), len(bars))
    return score_rows(len(bars), lambda i: None if not a[i] or not b[i] or not float(b[i]['close']) else
                      (-100 * (float(a[i]['close']) / float(b[i]['close']) - 1) / p['band'], {'ratio': float(a[i]['close']) / float(b[i]['close'])}))


@strategy(no=49, code='CHOPPINESS', label='Choppiness index', family='Volatility & regime', role='FILTER', markets='FX Crypto Idx',
          params={'period': (14, 2, 200)},
          equation='CHOP = 100·log₁₀(Σ ATR₁ over n ÷ (HHₙ − LLₙ)) ÷ log₁₀(n); score = 100·(50 − CHOP) ÷ 11.8',
          range='CHOP 0…100 → score −100…+100', reading='CHOP < 38.2 (score ≥ +100) = trending, use trend formulas; > 61.8 (≤ −100) = choppy, use range formulas')
def choppiness(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    t, n = tr(h, lo, c), p['period']

    def f(i):
        if i < n:
            return None
        rng = highest(h, n, i) - lowest(lo, n, i)
        if rng <= 0:
            return None
        ch = 100 * math.log10(sum(t[i - n + 1: i + 1]) / rng) / math.log10(n)
        return 100 * (50 - ch) / 11.8, {'chop': ch}
    return score_rows(len(c), f)


def _hmm_fit(r: list[float], iters: int = 15):
    """Two-state Gaussian HMM (zero-mean states, low and high variance) fitted by Baum-Welch on r."""
    v = sum(x * x for x in r) / len(r) or 1e-12
    s2, A, pi = [v * 0.5, v * 2.0], [[0.95, 0.05], [0.05, 0.95]], [0.5, 0.5]
    pdf = lambda x, k: math.exp(-x * x / (2 * s2[k])) / math.sqrt(2 * math.pi * s2[k])  # noqa: E731
    for _ in range(iters):
        al, cs = [], []
        for t, x in enumerate(r):
            a = [(pi[k] if t == 0 else sum(al[-1][j] * A[j][k] for j in range(2))) * pdf(x, k) for k in range(2)]
            z = sum(a) or 1e-300
            al.append([y / z for y in a]); cs.append(z)
        be = [[1.0, 1.0]]
        for t in range(len(r) - 1, 0, -1):
            b = [sum(A[k][j] * pdf(r[t], j) * be[0][j] for j in range(2)) / cs[t] for k in range(2)]
            be.insert(0, b)
        g = [[al[t][k] * be[t][k] for k in range(2)] for t in range(len(r))]
        g = [[y / (sum(row) or 1e-300) for y in row] for row in g]
        xi = [[0.0, 0.0], [0.0, 0.0]]
        for t in range(len(r) - 1):
            m = [[al[t][j] * A[j][k] * pdf(r[t + 1], k) * be[t + 1][k] for k in range(2)] for j in range(2)]
            z = sum(sum(row) for row in m) or 1e-300
            for j in range(2):
                for k in range(2):
                    xi[j][k] += m[j][k] / z
        for j in range(2):
            tot = sum(xi[j]) or 1e-300
            A[j] = [xi[j][0] / tot, xi[j][1] / tot]
            w = sum(g[t][j] for t in range(len(r))) or 1e-300
            s2[j] = max(1e-14, sum(g[t][j] * r[t] * r[t] for t in range(len(r))) / w)
        pi = g[0]
    hi = 0 if s2[0] > s2[1] else 1
    return A, s2, hi


@strategy(no=50, code='VOL_REGIME_HMM', label='Two-state volatility regime (HMM)', family='Volatility & regime', role='FILTER', markets='Idx FX Crypto',
          params={'period': (250, 60, 2000), 'refit': (50, 5, 500)},
          equation='two-state Gaussian hidden Markov model on log returns (calm and high-volatility states), fitted by Baum-Welch on the last n '
                   'returns every `refit` bars; p = filtered probability of the high-volatility state now; score = 100·(1 − 2p)',
          range='p 0…1 → score −100…+100', reading='−100 = almost surely the high-volatility state (defensive: smaller size, hedge); +100 = calm state (full size)')
def hmm(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    r, n, rf = logret(c), p['period'], p['refit']
    model, prob, out = None, None, []
    for i in range(len(c)):
        if i < n or r[i] is None:
            out.append(None); continue
        if model is None or i % rf == 0:
            w = r[i - n + 1: i + 1]
            if any(x is None for x in w):
                out.append(None); continue
            model, prob = _hmm_fit(w), None
        A, s2, hi = model
        pdf = [math.exp(-r[i] ** 2 / (2 * s2[k])) / math.sqrt(2 * math.pi * s2[k]) for k in range(2)]
        prior = [0.5, 0.5] if prob is None else [sum(prob[j] * A[j][k] for j in range(2)) for k in range(2)]
        post = [prior[k] * pdf[k] for k in range(2)]
        z = sum(post) or 1e-300
        prob = [x / z for x in post]
        out.append((100 * (1 - 2 * prob[hi]), {'p_high_vol': prob[hi]}))
    return score_rows(len(c), lambda i: out[i])


_ = (clamp, sd)
