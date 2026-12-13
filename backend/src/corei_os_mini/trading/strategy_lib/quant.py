"""Strategy library · institutional quant and FX macro (71–80): time-series momentum, cross-sectional momentum, FX carry,
FX value, dual momentum, volatility targeting, risk parity, multi-speed CTA trend, Kelly sizing, calendar seasonality.

Why it exists: the published, multi-decade strategies of hedge funds and CTAs (Moskowitz, Ooi & Pedersen 2012; Baz et al.
2015). Purpose: SIGNALs score −100…+100; volatility targeting and Kelly are SIZING and risk parity is PORTFOLIO (their
weight is in the inputs, score 0). Carry needs interest rates, value needs the real exchange rate, cross-sectional
momentum and risk parity need a universe, dual momentum a second series: without them they return None.
Must never: look at a later bar. Dependencies: strategy_lib.series. Consumers: the strategy_lib registry.
Architectural position: Stage 3 formulas (sizing and portfolio outputs for Stages 4 and 6).
"""
from __future__ import annotations

import math

from . import strategy
from .series import align, cols, ema, logret, score_rows, sd, sign


def _ann_vol(r, i, n, per_year):
    w = r[i - n + 1: i + 1] if i >= n else None
    if not w or any(x is None for x in w):
        return None
    s = sd(w)
    return None if not s else s * math.sqrt(per_year)


@strategy(no=71, code='TSMOM', label='Time-series momentum', family='Institutional quant', role='SIGNAL', markets='FX Idx Cmd',
          params={'lookback': (252, 20, 2000), 'vol_period': (60, 10, 500), 'target_vol_pct': (40.0, 1.0, 100.0), 'bars_per_year': (252, 1, 100000)},
          equation='signal = sign(C ÷ C₋ₙ − 1) over the look-back (12 months daily); weight = target vol ÷ annualised vol (each market at equal risk); '
                   'score = 100·signal',
          range='−100, +100', reading='+100 = the past year rose (long), −100 = fell (short); size each market by `weight`; rebalance monthly')
def tsmom(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    n, r = p['lookback'], logret(c)

    def f(i):
        v = _ann_vol(r, i, p['vol_period'], p['bars_per_year'])
        if i < n or not v or not c[i - n]:
            return None
        ret = c[i] / c[i - n] - 1
        return 100 * sign(ret), {'return_lookback': ret, 'ann_vol': v, 'weight': p['target_vol_pct'] / 100 / v}
    return score_rows(len(c), f)


@strategy(no=72, code='XS_MOMENTUM', label='Cross-sectional momentum', family='Institutional quant', role='SIGNAL', markets='Eq FX Crypto',
          params={'lookback': (252, 20, 2000), 'skip': (21, 0, 250)}, data=('bars', 'universe'),
          equation='r = C₋skip ÷ C₋lookback − 1 (12-1 months) for this instrument and every member of the universe; rank percentile among them; score = 200·(rank − 0.5)',
          range='rank 0…1 → score −100…+100', reading='+100 = the strongest of the universe (long); −100 = the weakest (short); the last month is skipped because it tends to reverse')
def xs_momentum(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    n, sk, uni = int(p['lookback']), int(p['skip']), ctx.get('universe') or {}
    series = {k: align(v, len(c)) for k, v in uni.items()}

    def ret(xs, i):
        a, b = xs[i - sk] if i - sk >= 0 else None, xs[i - n] if i - n >= 0 else None
        return None if a is None or not b else float(a) / float(b) - 1

    def f(i):
        mine = ret(c, i)
        others = [x for x in (ret(s, i) for s in series.values()) if x is not None]
        if mine is None or not others:
            return None
        rank = sum(1 for x in others if x < mine) / len(others)
        return 200 * (rank - 0.5), {'return_12_1': mine, 'rank': rank, 'peers': float(len(others))}
    return score_rows(len(c), f)


@strategy(no=73, code='FX_CARRY', label='FX carry', family='Institutional quant', role='SIGNAL', markets='FX',
          params={'vol_period': (60, 10, 500), 'full_at': (0.5, 0.05, 5.0), 'bars_per_year': (252, 1, 100000)}, data=('bars', 'rates'),
          equation='carry = base currency rate − quote currency rate (% a year); carry-to-risk = carry ÷ annualised volatility; score = 100·carry-to-risk ÷ full_at',
          range='−100…+100', reading='positive = the base currency pays more (long the pair and earn it); negative = short; crashes in risk-off, so gate it with #48 or #50')
def carry(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    r, rates = logret(c), align(ctx.get('rates'), len(c))

    def f(i):
        v = _ann_vol(r, i, p['vol_period'], p['bars_per_year'])
        x = rates[i]
        if not v or not x or x.get('base') is None or x.get('quote') is None:
            return None
        cy = float(x['base']) - float(x['quote'])
        return 100 * (cy / 100 / v) / p['full_at'], {'carry_pct': cy, 'ann_vol': v, 'carry_to_risk': cy / 100 / v}
    return score_rows(len(c), f)


@strategy(no=74, code='FX_VALUE', label='FX value (real exchange rate)', family='Institutional quant', role='SIGNAL', markets='FX',
          params={'lookback': (1260, 60, 5000), 'zmax': (2.0, 0.5, 5.0)}, data=('bars', 'macro'),
          equation='z = (REER − mean of the last `lookback` REER values) ÷ their σ (real effective exchange rate of the base currency); score = −100·z ÷ zmax',
          range='−100…+100', reading='+100 = the currency is cheap vs its own history (long over months); −100 = expensive (short); a slow, years-long signal')
def fx_value(bars, p, ctx):
    m = align(ctx.get('macro'), len(bars))
    xs = [None if not x or x.get('reer') is None else float(x['reer']) for x in m]
    n = int(p['lookback'])

    def f(i):
        w = [x for x in xs[max(0, i - n + 1): i + 1] if x is not None]
        if xs[i] is None or len(w) < min(n, 20):
            return None
        s = sd(w)
        z = 0.0 if not s else (xs[i] - sum(w) / len(w)) / s
        return -100 * z / p['zmax'], {'reer': xs[i], 'z': z}
    return score_rows(len(bars), f)


@strategy(no=75, code='DUAL_MOMENTUM', label='Dual momentum', family='Institutional quant', role='SIGNAL', markets='Idx Eq',
          params={'lookback': (252, 20, 2000), 'cash_pct': (4.0, 0.0, 20.0), 'bars_per_year': (252, 1, 100000)}, data=('bars', 'second'),
          equation='absolute: r = C ÷ C₋ₙ − 1 must beat cash (cash % × n ÷ bars per year); relative: r must beat the alternative (second series) over n; '
                   'score = +100 both, 0 when the alternative is stronger, −100 when r is below cash',
          range='−100, 0, +100', reading='+100 = hold this asset; 0 = switch to the alternative; −100 = hold cash / bonds (risk-off)')
def dual_momentum(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    s, n = align(ctx.get('second'), len(c)), int(p['lookback'])

    def f(i):
        if i < n or not s[i] or not s[i - n] or not c[i - n]:
            return None
        r, ro = c[i] / c[i - n] - 1, float(s[i]['close']) / float(s[i - n]['close']) - 1
        hurdle = p['cash_pct'] / 100 * n / p['bars_per_year']
        return (100 if r > hurdle and r > ro else 0 if r > hurdle else -100), {'return': r, 'return_alternative': ro, 'cash_hurdle': hurdle}
    return score_rows(len(c), f)


@strategy(no=76, code='VOL_TARGET', label='Volatility targeting', family='Institutional quant', role='SIZING', markets='FX Idx Eq F&O Cmd Crypto',
          params={'period': (60, 10, 500), 'target_vol_pct': (10.0, 1.0, 100.0), 'max_leverage': (3.0, 0.1, 20.0), 'bars_per_year': (252, 1, 100000)},
          equation='weight = min(max leverage, target vol ÷ annualised vol of the last n returns)',
          range='weight 0…max (score 0)', reading='volatility up = smaller position, down = larger; keeps risk steady and improves the Sharpe ratio of trend strategies')
def vol_target(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    r = logret(c)
    return score_rows(len(c), lambda i: (lambda v: None if not v else
                      (0.0, {'ann_vol': v, 'weight': min(p['max_leverage'], p['target_vol_pct'] / 100 / v)}))(_ann_vol(r, i, p['period'], p['bars_per_year'])))


@strategy(no=77, code='RISK_PARITY', label='Risk parity (inverse volatility)', family='Institutional quant', role='PORTFOLIO', markets='Idx FX Cmd Eq',
          params={'period': (60, 10, 500), 'bars_per_year': (252, 1, 100000)}, data=('bars', 'universe'),
          equation='wᵢ = (1 ÷ σᵢ) ÷ Σⱼ(1 ÷ σⱼ) over this instrument and the universe (annualised volatility of the last n returns)',
          range='weight 0…1 (score 0)', reading='the share of capital this instrument gets so that each one carries the same risk')
def risk_parity(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    n, per = int(p['period']), p['bars_per_year']
    uni = {k: [None if x is None else float(x) for x in align(v, len(c))] for k, v in (ctx.get('universe') or {}).items()}
    mine, others = logret(c), {k: logret([x or 0.0 for x in v]) for k, v in uni.items()}

    def f(i):
        v0 = _ann_vol(mine, i, n, per)
        vs = [x for x in (_ann_vol(r, i, n, per) for r in others.values()) if x]
        if not v0 or not vs:
            return None
        w = (1 / v0) / (1 / v0 + sum(1 / x for x in vs))
        return 0.0, {'weight': w, 'ann_vol': v0}
    return score_rows(len(c), f)


@strategy(no=78, code='CTA_MULTI_SPEED', label='Multi-speed CTA trend', family='Institutional quant', role='SIGNAL', markets='FX Idx Cmd',
          params={'price_vol': (63, 10, 500), 'norm': (252, 50, 2000)},
          equation='for speeds (8, 24), (16, 48), (32, 96): x = (EMA_s − EMA_l) ÷ σ₆₃(price), then ÷ its own σ over 252 bars; '
                   'response u = x·e^(−x²/4) ÷ 0.89; score = 100 × average u',
          range='−100…+100', reading='positive = blended trend up (long), negative = down; the response cuts size when a trend is extremely stretched')
def cta(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    pv, nn = int(p['price_vol']), int(p['norm'])
    sp = [(8, 24), (16, 48), (32, 96)]
    xs = []
    for a, b in sp:
        ea, eb = ema(c, a), ema(c, b)
        raw = [None if ea[i] is None or eb[i] is None or i < pv else (lambda s: None if not s else (ea[i] - eb[i]) / s)(sd(c[i - pv + 1: i + 1]))
               for i in range(len(c))]
        xs.append([None if raw[i] is None or i < nn or any(y is None for y in raw[i - nn + 1: i + 1]) else
                   (lambda s: None if not s else raw[i] / s)(sd(raw[i - nn + 1: i + 1])) for i in range(len(c))])

    def f(i):
        vals = [x[i] for x in xs]
        if any(v is None for v in vals):
            return None
        u = [v * math.exp(-v * v / 4) / 0.89 for v in vals]
        return 100 * sum(u) / 3, {'x_8_24': vals[0], 'x_16_48': vals[1], 'x_32_96': vals[2], 'response': sum(u) / 3}
    return score_rows(len(c), f)


@strategy(no=79, code='KELLY_SIZING', label='Kelly / fractional Kelly sizing', family='Institutional quant', role='SIZING', markets='FX Idx Eq F&O Cmd Crypto',
          params={'period': (100, 20, 2000), 'fraction': (0.5, 0.05, 1.0), 'cap': (5.0, 0.1, 20.0)},
          equation='f* = μ ÷ σ² of the last n log returns (continuous Kelly); trade fraction × f*, capped at ±cap',
          range='fraction of equity (score 0)', reading='the growth-optimal exposure; full Kelly is too volatile in practice, so desks use a quarter to a half')
def kelly(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    r, n = logret(c), int(p['period'])

    def f(i):
        w = r[i - n + 1: i + 1] if i >= n else None
        if not w or any(x is None for x in w):
            return None
        mu, s = sum(w) / n, sd(w)
        if not s:
            return None
        k = mu / (s * s)
        return 0.0, {'kelly_full': k, 'kelly_used': max(-p['cap'], min(p['cap'], p['fraction'] * k)), 'mu': mu}
    return score_rows(len(c), f)


@strategy(no=80, code='SEASONALITY', label='Calendar seasonality (day of month)', family='Institutional quant', role='SIGNAL', markets='Idx Eq',
          params={'min_samples': (3, 2, 100), 'scale': (1.0, 0.1, 10.0)},
          equation='average past bar return on the same day of the month (only bars already closed) ÷ σ of all past returns; score = 100·that ÷ scale',
          range='−100…+100', reading='a bias, not an entry: positive = historically strong day (e.g. turn of the month), negative = weak; needs years of daily bars')
def seasonality(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    r = logret(c)
    by: dict[int, list[float]] = {}   # day → [sum, count] of returns so far
    n, mean_r, m2 = 0, 0.0, 0.0       # running sample sd of every return so far (Welford; 1.40.5: was recomputed each bar)
    out = []
    for i, b in enumerate(bars):
        d = b['bar_time'].day
        tot, cnt = by.get(d, (0.0, 0))
        s = math.sqrt(m2 / (n - 1)) if n > 10 else None
        out.append(None if cnt < p['min_samples'] or not s else
                   (100 * (tot / cnt) / s / p['scale'], {'day': float(d), 'avg_return': tot / cnt, 'samples': float(cnt)}))
        if r[i] is not None:
            by[d] = (tot + r[i], cnt + 1)
            n += 1
            delta = r[i] - mean_r
            mean_r += delta / n
            m2 += delta * (r[i] - mean_r)
    return score_rows(len(c), lambda i: out[i])
