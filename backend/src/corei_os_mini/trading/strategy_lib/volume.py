"""Strategy library · volume, VWAP and order flow (51–60): session VWAP, anchored VWAP, OBV, Chaikin A/D, money flow index,
relative volume, volume profile, initial balance (market profile), cumulative volume delta, order-book imbalance.

Why it exists: volume shows whether a move has participation. Spot FX has no central volume: bars carry tick volume (the
number of price changes), a usable proxy. Purpose: one registered SIGNAL per formula. The volume profile and the
volume delta are built from bars (each bar's volume placed at its typical price, its direction from where it closed):
approximations of the trade-by-trade versions, said so in their equations. Order-book imbalance needs depth data.
Must never: look at a later bar. Dependencies: strategy_lib.series. Consumers: the strategy_lib registry.
Architectural position: Stage 3 formulas.
"""
from __future__ import annotations

import math

from . import strategy
from .series import align, atr, cols, day_of, ema, minutes_of_day, score_rows, sd, sma

VOL = ('bars', 'volume')


@strategy(no=51, code='SESSION_VWAP', label='Session VWAP trend', family='Volume & order flow', role='SIGNAL', markets='Idx F&O Eq',
          params={'deviations': (2.0, 0.5, 5.0), 'session_offset_min': (0, -720, 720)}, data=('bars', 'volume', 'intraday'),
          price_lines=('vwap', 'upper', 'lower'),
          equation='VWAP = Σ(TP·V) ÷ ΣV from the session open, TP = (H+L+C)/3; σ = volume-weighted deviation of TP from VWAP; score = 100·(C − VWAP) ÷ (k·σ)',
          range='−100…+100', reading='positive = holding above VWAP (buyers in control, buy pullbacks to it); negative = below (sellers); ±100 = at the ±kσ band, stretched')
def session_vwap(bars, p, ctx):
    _, h, lo, c, v = cols(bars)
    key, pv, vv, p2, out = None, 0.0, 0.0, 0.0, []
    for i, b in enumerate(bars):
        k = day_of(b, p['session_offset_min'])
        if k != key:
            key, pv, vv, p2 = k, 0.0, 0.0, 0.0
        tp = (h[i] + lo[i] + c[i]) / 3
        pv, vv, p2 = pv + tp * v[i], vv + v[i], p2 + tp * tp * v[i]
        if vv <= 0:
            out.append(None); continue
        vw = pv / vv
        s = math.sqrt(max(0.0, p2 / vv - vw * vw))
        k2 = p['deviations']
        out.append((0.0 if s == 0 else 100 * (c[i] - vw) / (k2 * s), {'vwap': vw, 'upper': vw + k2 * s, 'lower': vw - k2 * s}))
    return score_rows(len(c), lambda i: out[i])


@strategy(no=52, code='ANCHORED_VWAP', label='Anchored VWAP', family='Volume & order flow', role='SIGNAL', markets='Eq Idx Crypto',
          params={'period': (100, 10, 2000), 'scale': (2.0, 0.2, 10.0)}, data=VOL, price_lines=('anchored_vwap',),
          equation='anchor = the bar of the lowest low (in an uptrend) or highest high (in a downtrend, C < SMAₙ) of the last n bars; '
                   'AVWAP = Σ(TP·V) ÷ ΣV since the anchor; score = 100·(C − AVWAP) ÷ (scale·ATR14)',
          range='−100…+100', reading='positive = above the anchored VWAP (trend intact, the line is support); negative = lost it (trend broken)')
def anchored_vwap(bars, p, ctx):
    _, h, lo, c, v = cols(bars)
    n, a, m = p['period'], atr(h, lo, c, 14), sma(c, p['period'])

    def f(i):
        if i < n or not a[i] or m[i] is None:
            return None
        rng = range(i - n + 1, i + 1)
        j = min(rng, key=lambda k: lo[k]) if c[i] >= m[i] else max(rng, key=lambda k: h[k])
        vv = sum(v[k] for k in range(j, i + 1))
        if vv <= 0:
            return None
        av = sum((h[k] + lo[k] + c[k]) / 3 * v[k] for k in range(j, i + 1)) / vv
        return 100 * (c[i] - av) / (p['scale'] * a[i]), {'anchored_vwap': av, 'anchor_bars_ago': i - j}
    return score_rows(len(c), f)


@strategy(no=53, code='OBV_TREND', label='On-balance volume', family='Volume & order flow', role='SIGNAL', markets='Eq Idx Crypto',
          params={'period': (20, 5, 500)}, data=VOL,
          equation='OBVₜ = OBVₜ₋₁ ± V (+ when C rises, − when it falls); z = (OBV − SMAₙ(OBV)) ÷ σₙ(OBV); score = 50·z',
          range='−100…+100', reading='positive = volume flowing in (confirms a rise, or accumulation before it); negative = distribution; divergence from price = warning')
def obv(bars, p, ctx):
    _, _, _, c, v = cols(bars)
    o, ob = 0.0, []
    for i in range(len(c)):
        if i:
            o += v[i] if c[i] > c[i - 1] else -v[i] if c[i] < c[i - 1] else 0
        ob.append(o)
    n = p['period']

    def f(i):
        if i < n:
            return None
        w = ob[i - n + 1: i + 1]
        s, m = sd(w), sum(w) / n
        return (0.0 if not s else 50 * (ob[i] - m) / s), {'obv': ob[i]}
    return score_rows(len(c), f)


@strategy(no=54, code='CHAIKIN_AD', label='Accumulation/distribution (Chaikin)', family='Volume & order flow', role='SIGNAL', markets='Eq Idx',
          params={'fast': (3, 1, 50), 'slow': (10, 2, 200)}, data=VOL,
          equation='MFM = ((C − L) − (H − C)) ÷ (H − L); ADₜ = ADₜ₋₁ + MFM·V; oscillator = EMA3(AD) − EMA10(AD); '
                   'score = 100·oscillator ÷ (average volume over the slow period)',
          range='MFM −1…+1; score −100…+100', reading='positive = closes near the highs on volume (buying); negative = selling; zero cross = signal')
def chaikin(bars, p, ctx):
    _, h, lo, c, v = cols(bars)
    ad, x = [], 0.0
    for i in range(len(c)):
        mfm = 0.0 if h[i] == lo[i] else ((c[i] - lo[i]) - (h[i] - c[i])) / (h[i] - lo[i])
        x += mfm * v[i]
        ad.append(x)
    f, s, av = ema(ad, p['fast']), ema(ad, p['slow']), sma(v, p['slow'])
    return score_rows(len(c), lambda i: None if s[i] is None or not av[i] else (100 * (f[i] - s[i]) / av[i], {'chaikin_osc': f[i] - s[i]}))


@strategy(no=55, code='MONEY_FLOW_INDEX', label='Money flow index', family='Volume & order flow', role='SIGNAL', markets='Eq Idx Crypto',
          params={'period': (14, 2, 200)}, data=VOL,
          equation='MF = TP·V; ratio = Σ positive MFₙ ÷ Σ negative MFₙ; MFI = 100 − 100 ÷ (1 + ratio); score = −2·(MFI − 50)',
          range='MFI 0…100 → score −100…+100', reading='MFI < 20 oversold (score > +60, buy); > 80 overbought (sell); a volume-weighted RSI')
def mfi(bars, p, ctx):
    _, h, lo, c, v = cols(bars)
    tp = [(h[i] + lo[i] + c[i]) / 3 for i in range(len(c))]
    n = p['period']

    def f(i):
        if i < n:
            return None
        pos = sum(tp[j] * v[j] for j in range(i - n + 1, i + 1) if tp[j] > tp[j - 1])
        neg = sum(tp[j] * v[j] for j in range(i - n + 1, i + 1) if tp[j] < tp[j - 1])
        m = 100.0 if neg == 0 else 100 - 100 / (1 + pos / neg)
        return -2 * (m - 50), {'mfi': m}
    return score_rows(len(c), f)


@strategy(no=56, code='RELATIVE_VOLUME', label='Relative volume (RVOL)', family='Volume & order flow', role='SIGNAL', markets='Eq Idx Crypto',
          params={'days': (20, 3, 200), 'threshold': (2.0, 1.0, 10.0)}, data=VOL,
          equation='RVOL = V ÷ average V of the bars at the same time of day over the previous `days` occurrences; '
                   'score = sign(C − O) × min(100, 50·RVOL) when RVOL ≥ threshold, else 0',
          range='RVOL > 0 → score −100…+100', reading='a large |score| = unusual participation in the bar direction (confirms a breakout); 0 = ordinary volume, ignore')
def rvol(bars, p, ctx):
    o, _, _, c, v = cols(bars)
    seen: dict[int, list[float]] = {}
    out = []
    for i, b in enumerate(bars):
        k = minutes_of_day(b)
        hist = seen.setdefault(k, [])
        if len(hist) >= p['days'] and sum(hist[-p['days']:]) > 0:
            r = v[i] / (sum(hist[-p['days']:]) / p['days'])
            s = (1 if c[i] > o[i] else -1 if c[i] < o[i] else 0) * min(100, 50 * r) if r >= p['threshold'] else 0.0
            out.append((s, {'rvol': r}))
        else:
            out.append(None)
        hist.append(v[i])
    return score_rows(len(c), lambda i: out[i])


@strategy(no=57, code='VOLUME_PROFILE', label='Volume profile (POC, value area)', family='Volume & order flow', role='SIGNAL', markets='Idx F&O Crypto Cmd',
          params={'period': (100, 20, 2000), 'bins': (24, 6, 200), 'value_area': (70.0, 50.0, 95.0)}, data=VOL, price_lines=('poc', 'vah', 'val'),
          equation='histogram of V by price over n bars (each bar\'s volume at its typical price — an approximation of the trade-by-trade profile); '
                   'POC = busiest bin; value area = bins around the POC holding 70% of V (VAL…VAH); score = 100·(C − POC) ÷ (VAH − VAL)',
          range='−100…+100', reading='near 0 = at the point of control (range day, fade the value-area edges); ±100 = accepted outside the value area (trend toward the next volume node)')
def volume_profile(bars, p, ctx):
    _, h, lo, c, v = cols(bars)
    n, nb = p['period'], int(p['bins'])

    def f(i):
        if i < n - 1:
            return None
        hi, lw = max(h[i - n + 1: i + 1]), min(lo[i - n + 1: i + 1])
        if hi <= lw:
            return None
        w = (hi - lw) / nb
        hist = [0.0] * nb
        for j in range(i - n + 1, i + 1):
            tp = (h[j] + lo[j] + c[j]) / 3
            hist[min(nb - 1, int((tp - lw) / w))] += v[j]
        tot = sum(hist)
        if tot <= 0:
            return None
        poc = max(range(nb), key=lambda k: hist[k])
        a, b, acc = poc, poc, hist[poc]
        while acc < tot * p['value_area'] / 100 and (a > 0 or b < nb - 1):
            up = hist[b + 1] if b < nb - 1 else -1
            dn = hist[a - 1] if a > 0 else -1
            if up >= dn:
                b += 1; acc += hist[b]
            else:
                a -= 1; acc += hist[a]
        pp, vah, val = lw + (poc + 0.5) * w, lw + (b + 1) * w, lw + a * w
        return 100 * (c[i] - pp) / (vah - val), {'poc': pp, 'vah': vah, 'val': val}
    return score_rows(len(c), f)


@strategy(no=58, code='INITIAL_BALANCE', label='Market profile initial balance', family='Volume & order flow', role='SIGNAL', markets='Idx F&O',
          params={'session_start_min': (225, 0, 1439), 'ib_minutes': (60, 5, 240)}, data=('bars', 'intraday'), price_lines=('ib_high', 'ib_low'),
          equation='initial balance = high and low of the first `ib_minutes` after the session start (minutes after 00:00 UTC; NSE 09:15 IST = 225); '
                   'after it: +100 above the IB high, −100 below the IB low, inside = 100·(2·position − 1)·0.5',
          range='−100…+100', reading='±100 = the initial balance has broken (trend day: trade the break); small |score| = inside it (range day: fade its edges)')
def initial_balance(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    s0, ib = int(p['session_start_min']), int(p['ib_minutes'])
    key, hi, lw, done, out = None, None, None, False, []
    for i, b in enumerate(bars):
        m = minutes_of_day(b)
        k = b['bar_time'].date() if m >= s0 else None
        if k is None:
            out.append(None); continue
        if k != key:
            key, hi, lw, done = k, h[i], lo[i], False
        if m < s0 + ib:
            hi, lw = max(hi, h[i]), min(lw, lo[i])
            out.append(None); continue
        done = True
        pos = 0.5 if hi == lw else (c[i] - lw) / (hi - lw)
        s = 100 if c[i] > hi else -100 if c[i] < lw else 100 * (2 * pos - 1) * 0.5
        out.append((s, {'ib_high': hi, 'ib_low': lw}))
    _ = done
    return score_rows(len(c), lambda i: out[i])


@strategy(no=59, code='VOLUME_DELTA', label='Cumulative volume delta (bar estimate)', family='Volume & order flow', role='SIGNAL', markets='Crypto Idx F&O',
          params={'period': (20, 5, 500)}, data=VOL,
          equation='bar delta ≈ V·(2C − H − L) ÷ (H − L) (buying when it closes near the high — an estimate; exact delta needs every trade); '
                   'CVD = running sum; z = (CVD − CVD₋ₙ) ÷ (σₙ(bar delta)·√n); score = 50·z',
          range='−100…+100', reading='positive = net buying; price up while the score falls = absorption (reversal risk); price down while it rises = hidden buying')
def volume_delta(bars, p, ctx):
    _, h, lo, c, v = cols(bars)
    d = [0.0 if h[i] == lo[i] else v[i] * (2 * c[i] - h[i] - lo[i]) / (h[i] - lo[i]) for i in range(len(c))]
    cvd, x = [], 0.0
    for y in d:
        x += y
        cvd.append(x)
    n = p['period']

    def f(i):
        if i < n:
            return None
        s = sd(d[i - n + 1: i + 1])
        return (0.0 if not s else 50 * (cvd[i] - cvd[i - n]) / (s * math.sqrt(n))), {'cvd': cvd[i], 'bar_delta': d[i]}
    return score_rows(len(c), f)


@strategy(no=60, code='ORDER_BOOK_IMBALANCE', label='Order-book imbalance', family='Volume & order flow', role='SIGNAL', markets='Crypto Idx F&O',
          params={'full_at': (0.5, 0.1, 1.0)}, data=('bars', 'depth'),
          equation='OBI = (bid volume − ask volume) ÷ (bid + ask) over the top levels of the book at the bar close; score = 100·OBI ÷ full_at',
          range='OBI −1…+1 → score −100…+100', reading='> +0.3 = buy pressure (short-term up); < −0.3 = sell pressure; a seconds-to-minutes signal, best for execution timing')
def obi(bars, p, ctx):
    d = align(ctx.get('depth'), len(bars))

    def f(i):
        x = d[i]
        if not x or (float(x.get('bid', 0)) + float(x.get('ask', 0))) <= 0:
            return None
        b, a = float(x['bid']), float(x['ask'])
        return 100 * ((b - a) / (b + a)) / p['full_at'], {'imbalance': (b - a) / (b + a)}
    return score_rows(len(bars), f)
