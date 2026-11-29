"""Strategy library · arbitrage and relative value (81–90): pairs (distance), cointegration (Engle–Granger), Kalman pairs,
triangular arbitrage, covered interest parity, cash-futures basis, calendar spread, crypto funding rate, relative strength,
inter-market lead-lag.

Why it exists: trade one price against another that should stay linked, so market direction matters less.
Purpose: one registered formula each, scored for THIS instrument (the chart's symbol); the linked prices come in the
context ('second', 'third' aligned bar by bar; 'rates'; 'funding'). Pure arbitrage uses closes here, not bid/ask:
a real arbitrage also needs both sides' spreads and fast execution. Must never: look at a later bar, or score without
its linked prices. Dependencies: strategy_lib.series. Consumers: the strategy_lib registry.
Architectural position: Stage 3 formulas.
"""
from __future__ import annotations

import math

from . import strategy
from .series import align, cols, corr, ols, score_rows, sd

PAIR = ('bars', 'second')


def _close(x):
    return None if not x else float(x['close'])


def _z(xs, i, n):
    w = xs[i - n + 1: i + 1] if i >= n - 1 else None
    if not w or any(x is None for x in w):
        return None
    s = sd(w)
    return 0.0 if not s else (xs[i] - sum(w) / n) / s


@strategy(no=81, code='PAIRS_DISTANCE', label='Pairs trading (distance method)', family='Relative value', role='SIGNAL', markets='Eq F&O Idx',
          params={'period': (250, 20, 2000), 'zmax': (2.0, 0.5, 5.0)}, data=PAIR,
          equation='both prices normalised to 1 at the start of the window: spread = C ÷ C₋ₙ − S ÷ S₋ₙ (S = the second series); '
                   'z = (spread − mean) ÷ σ over n; score for this instrument = −100·z ÷ zmax (Gatev, Goetzmann & Rouwenhorst 2006)',
          range='−100…+100', reading='−100 = this leg rich vs its pair (short it, long the pair); +100 = cheap (the reverse); exit near 0, stop if |z| > 4')
def pairs_distance(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    s, n = [_close(x) for x in align(ctx.get('second'), len(c))], int(p['period'])
    sp = [None if i < n or s[i] is None or not s[i - n] or not c[i - n] else c[i] / c[i - n] - s[i] / s[i - n] for i in range(len(c))]
    return score_rows(len(c), lambda i: (lambda z: None if z is None else (-100 * z / p['zmax'], {'spread': sp[i], 'z': z}))(_z(sp, i, n)))


@strategy(no=82, code='COINTEGRATION_PAIRS', label='Cointegration pairs (Engle–Granger)', family='Relative value', role='SIGNAL',
          markets='FX Eq Idx Crypto', params={'period': (250, 50, 2000), 'zmax': (2.0, 0.5, 5.0), 'adf_critical': (-3.34, -6.0, -1.0)}, data=PAIR,
          equation='regress C = α + β·S over n bars; residual e = C − α − β·S; Dickey–Fuller t of Δeₜ = γ·eₜ₋₁; cointegrated when t < critical (−3.34 ≈ 5%); '
                   'score = −100·z(e) ÷ zmax while cointegrated, else 0',
          range='−100…+100', reading='trade only while cointegrated: −100 = this leg rich (short it, long β of the pair), +100 = cheap; 0 = not cointegrated now')
def cointegration(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    s, n = [_close(x) for x in align(ctx.get('second'), len(c))], int(p['period'])

    def f(i):
        if i < n - 1 or any(x is None for x in s[i - n + 1: i + 1]):
            return None
        xs, ys = s[i - n + 1: i + 1], c[i - n + 1: i + 1]
        b, a = ols(xs, ys)
        e = [y - a - b * x for x, y in zip(xs, ys)]
        g, _ = ols(e[:-1], [e[k] - e[k - 1] for k in range(1, n)])
        res = [e[k] - e[k - 1] - g * e[k - 1] for k in range(1, n)]
        se_res, sxx = sd(res), sum(x * x for x in e[:-1])
        t = g / (se_res / math.sqrt(sxx)) if se_res and sxx else 0.0
        z = (e[-1] - sum(e) / n) / (sd(e) or 1)
        return (-100 * z / p['zmax'] if t < p['adf_critical'] else 0.0), {'beta': b, 'z': z, 'adf_t': t}
    return score_rows(len(c), f)


@strategy(no=83, code='KALMAN_PAIRS', label='Kalman filter hedge-ratio pairs', family='Relative value', role='SIGNAL', markets='FX Eq Crypto',
          params={'delta': (0.0001, 0.0000001, 0.1), 'zmax': (2.0, 0.5, 5.0), 'warmup': (50, 10, 1000)}, data=PAIR,
          equation='state (α, β) of ln C = α + β·ln S updated every bar by a Kalman filter (process noise δ ÷ (1 − δ)); e = forecast error, Q its variance; '
                   'z = e ÷ √Q; score = −100·z ÷ zmax',
          range='−100…+100', reading='as cointegration pairs, but the hedge ratio adapts every bar, so fewer pairs break')
def kalman_pairs(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    s = [_close(x) for x in align(ctx.get('second'), len(c))]
    vw = p['delta'] / (1 - p['delta'])
    th, P, ve, out = [0.0, 0.0], [[1.0, 0.0], [0.0, 1.0]], 0.001, []
    seen = 0
    for i in range(len(c)):
        if s[i] is None or s[i] <= 0 or c[i] <= 0:
            out.append(None); continue
        x, y = [1.0, math.log(s[i])], math.log(c[i])
        R = [[P[0][0] + vw, P[0][1]], [P[1][0], P[1][1] + vw]]
        yh = th[0] * x[0] + th[1] * x[1]
        Rx = [R[0][0] * x[0] + R[0][1] * x[1], R[1][0] * x[0] + R[1][1] * x[1]]
        Q = x[0] * Rx[0] + x[1] * Rx[1] + ve
        e = y - yh
        K = [Rx[0] / Q, Rx[1] / Q]
        th = [th[0] + K[0] * e, th[1] + K[1] * e]
        P = [[R[a][b] - K[a] * Rx[b] for b in range(2)] for a in range(2)]
        seen += 1
        z = e / math.sqrt(Q)
        out.append(None if seen < p['warmup'] else (-100 * z / p['zmax'], {'beta': th[1], 'z': z}))
    return score_rows(len(c), lambda i: out[i])


@strategy(no=84, code='TRIANGULAR_ARBITRAGE', label='Triangular arbitrage (FX)', family='Relative value', role='SIGNAL', markets='FX',
          params={'threshold_bp': (2.0, 0.1, 100.0)}, data=('bars', 'second', 'third'),
          equation='this instrument is the cross (e.g. EURJPY); implied = second × third (EURUSD × USDJPY); gap = (C ÷ implied − 1) × 10,000 bp; '
                   'score = −100·gap ÷ threshold',
          range='gap ≈ 0 bp → score −100…+100', reading='a gap beyond spreads and costs: −100 = the cross is rich (sell it, buy the legs); +100 = cheap; at banks it lasts milliseconds')
def triangular(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    a, b = align(ctx.get('second'), len(c)), align(ctx.get('third'), len(c))

    def f(i):
        if not a[i] or not b[i]:
            return None
        imp = float(a[i]['close']) * float(b[i]['close'])
        if not imp:
            return None
        g = (c[i] / imp - 1) * 10000
        return -100 * g / p['threshold_bp'], {'implied': imp, 'gap_bp': g}
    return score_rows(len(c), f)


@strategy(no=85, code='COVERED_INTEREST_PARITY', label='Covered interest parity (forward basis)', family='Relative value', role='FILTER', markets='FX',
          params={'days': (90, 1, 730), 'threshold_bp': (20.0, 1.0, 500.0)}, data=('bars', 'second', 'rates'),
          equation='fair forward F = S·(1 + i_quote·T) ÷ (1 + i_base·T), T = days ÷ 365 (S = this spot, second = the market forward); '
                   'basis = (F_market ÷ F − 1) × 10,000 bp; score = −100·|basis| ÷ threshold',
          range='0…−100', reading='near 0 = parity holds (normal funding); toward −100 = a wide basis: dollar funding stress, a risk-off warning')
def cip(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    fw, rt = align(ctx.get('second'), len(c)), align(ctx.get('rates'), len(c))
    t = p['days'] / 365

    def f(i):
        if not fw[i] or not rt[i] or rt[i].get('base') is None or rt[i].get('quote') is None:
            return None
        fair = c[i] * (1 + float(rt[i]['quote']) / 100 * t) / (1 + float(rt[i]['base']) / 100 * t)
        basis = (float(fw[i]['close']) / fair - 1) * 10000
        return -100 * abs(basis) / p['threshold_bp'], {'fair_forward': fair, 'basis_bp': basis}
    return score_rows(len(c), f)


@strategy(no=86, code='CASH_FUTURES_BASIS', label='Cash-futures arbitrage (index basis)', family='Relative value', role='SIGNAL', markets='F&O Idx',
          params={'rate_pct': (6.5, 0.0, 30.0), 'dividend_pct': (1.3, 0.0, 10.0), 'days_to_expiry': (20, 0, 400), 'threshold_pct': (0.3, 0.01, 5.0)},
          data=('bars', 'second'),
          equation='this instrument = the future, second = the cash index; fair F = S·e^((r − q)·T), T = days ÷ 365; '
                   'mispricing = (F − fair) ÷ S × 100; score = −100·mispricing ÷ threshold',
          range='−100…+100', reading='−100 = futures rich (sell futures, buy cash: cash-and-carry); +100 = cheap (the reverse); converges by expiry')
def basis(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    sp = align(ctx.get('second'), len(c))
    t = p['days_to_expiry'] / 365

    def f(i):
        s = _close(sp[i])
        if not s:
            return None
        fair = s * math.exp((p['rate_pct'] - p['dividend_pct']) / 100 * t)
        mis = (c[i] - fair) / s * 100
        return -100 * mis / p['threshold_pct'], {'fair_future': fair, 'mispricing_pct': mis}
    return score_rows(len(c), f)


@strategy(no=87, code='CALENDAR_SPREAD', label='Calendar spread / rollover', family='Relative value', role='SIGNAL', markets='F&O Cmd',
          params={'period': (60, 10, 1000), 'zmax': (2.0, 0.5, 5.0)}, data=('bars', 'second'),
          equation='this instrument = the near-month future, second = the next month; spread = next − near; z over n bars; score = +100·z ÷ zmax',
          range='−100…+100', reading='+100 = next month unusually rich (buy near, sell next); −100 = unusually cheap (the reverse); near expiry watch rollover')
def calendar(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    nx, n = [_close(x) for x in align(ctx.get('second'), len(c))], int(p['period'])
    sp = [None if nx[i] is None else nx[i] - c[i] for i in range(len(c))]
    return score_rows(len(c), lambda i: (lambda z: None if z is None else (100 * z / p['zmax'], {'spread': sp[i], 'z': z}))(_z(sp, i, n)))


@strategy(no=88, code='FUNDING_RATE', label='Crypto funding rate', family='Relative value', role='SIGNAL', markets='Crypto',
          params={'threshold_pct': (0.05, 0.001, 1.0)}, data=('bars', 'funding'),
          equation='funding = rate per 8 hours paid by longs to shorts when the perpetual trades above spot; annualised = rate × 3 × 365; '
                   'score = −100·rate ÷ threshold (contrarian)',
          range='rate ≈ −0.1…+0.1% → score −100…+100', reading='−100 = crowded longs paying a lot (contrarian sell, or earn it: long spot, short perpetual); +100 = crowded shorts')
def funding(bars, p, ctx):
    fd = align(ctx.get('funding'), len(bars))
    return score_rows(len(bars), lambda i: None if fd[i] is None else
                      (-100 * float(fd[i]) / p['threshold_pct'], {'funding_pct': float(fd[i]), 'annualised_pct': float(fd[i]) * 3 * 365}))


@strategy(no=89, code='RELATIVE_STRENGTH', label='Relative strength vs benchmark', family='Relative value', role='SIGNAL', markets='Eq Idx FX',
          params={'period': (60, 5, 1000), 'scale_pct': (10.0, 0.5, 100.0)}, data=('bars', 'second'),
          equation='RS = C ÷ benchmark (second series, e.g. NIFTY); RS momentum = 100·(RS ÷ RS₋ₙ − 1); score = 100·momentum ÷ scale',
          range='−100…+100', reading='positive = outperforming the benchmark (a leader: buy pullbacks); negative = lagging (avoid or short)')
def relative_strength(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    b, n = [_close(x) for x in align(ctx.get('second'), len(c))], int(p['period'])
    rs = [None if not b[i] else c[i] / b[i] for i in range(len(c))]
    return score_rows(len(c), lambda i: None if i < n or rs[i] is None or not rs[i - n] else
                      (100 * (100 * (rs[i] / rs[i - n] - 1)) / p['scale_pct'], {'rs': rs[i], 'rs_momentum_pct': 100 * (rs[i] / rs[i - n] - 1)}))


@strategy(no=90, code='INTERMARKET_LEAD_LAG', label='Inter-market correlation and lead-lag', family='Relative value', role='SIGNAL', markets='FX Cmd Idx',
          params={'period': (60, 10, 1000), 'min_corr': (0.5, 0.1, 0.95)}, data=('bars', 'second'),
          equation="ρ = correlation of this market's returns with the leader's previous-bar returns over n; β = their regression slope; "
                   "expected = β × the leader's last return; score = 100·expected ÷ (2σ of own returns) when |ρ| ≥ min_corr, else 0",
          range='−100…+100', reading="positive = the leader moved first in a way that has pulled this market up (buy the laggard); 0 = the link is too weak now")
def lead_lag(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    s, n = [_close(x) for x in align(ctx.get('second'), len(c))], int(p['period'])
    rr = [None if i == 0 or not c[i - 1] else c[i] / c[i - 1] - 1 for i in range(len(c))]
    lr = [None if i == 0 or s[i] is None or not s[i - 1] else s[i] / s[i - 1] - 1 for i in range(len(c))]

    def f(i):
        if i < n + 1:
            return None
        pairs = [(lr[k - 1], rr[k]) for k in range(i - n + 1, i + 1) if lr[k - 1] is not None and rr[k] is not None]
        if len(pairs) < n // 2 or lr[i] is None:
            return None
        xs, ys = [a for a, _ in pairs], [b for _, b in pairs]
        rho = corr(xs, ys)
        b, _ = ols(xs, ys)
        sd_own = sd(ys) or 0.0
        exp_ = b * lr[i]
        return (100 * exp_ / (2 * sd_own) if rho is not None and abs(rho) >= p['min_corr'] and sd_own else 0.0), \
            {'corr': rho, 'beta': b, 'expected_return': exp_}
    return score_rows(len(c), f)
