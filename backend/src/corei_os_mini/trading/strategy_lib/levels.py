"""Strategy library · intraday and price levels (61–70): opening range breakout, central pivot range, floor pivots, Camarilla,
Fibonacci retracement, Asian-range breakout, previous day high/low, gaps, Heikin-Ashi, market structure.

Why it exists: levels from the previous session or the opening minutes that many traders watch (and so act at), with
the Indian-market practice (NSE 09:15–15:30 IST = 03:45–10:00 UTC) as defaults where it applies.
Purpose: one registered SIGNAL per formula. Session times are minutes after 00:00 UTC; `session_offset_min` shifts the
day boundary (e.g. +120 makes a 22:00 UTC FX session start count as the next day). Must never: look at a later bar.
Dependencies: strategy_lib.series. Consumers: the strategy_lib registry. Architectural position: Stage 3 formulas.
"""
from __future__ import annotations

from . import strategy
from .series import cols, days, highest, lowest, minutes_of_day, score_rows, sign

ID = ('bars', 'intraday')


@strategy(no=61, code='OPENING_RANGE_BREAKOUT', label='Opening range breakout (ORB)', family='Intraday & levels', role='SIGNAL', markets='Idx F&O Eq',
          params={'session_start_min': (225, 0, 1439), 'minutes': (15, 1, 240)}, data=ID, price_lines=('or_high', 'or_low'),
          equation='OR = high and low of the first `minutes` after the session start (NSE 09:15 IST = 225 min UTC); '
                   'after it: +100 when C > OR high, −100 when C < OR low, 0 inside (stop at the other side, target 1–2 × OR height)',
          range='−100, 0, +100', reading='+100 = upside break of the opening range (long for the day); −100 = downside break; 0 = still inside')
def orb(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    s0, mn = int(p['session_start_min']), int(p['minutes'])
    key, hi, lw, out = None, None, None, []
    for i, b in enumerate(bars):
        m = minutes_of_day(b)
        if m < s0:
            out.append(None); continue
        k = b['bar_time'].date()
        if k != key:
            key, hi, lw = k, h[i], lo[i]
        if m < s0 + mn:
            hi, lw = max(hi, h[i]), min(lw, lo[i])
            out.append(None); continue
        out.append((100 if c[i] > hi else -100 if c[i] < lw else 0, {'or_high': hi, 'or_low': lw}))
    return score_rows(len(c), lambda i: out[i])


def _prev_day(bars, p, f):
    d = days(bars, p.get('session_offset_min', 0))
    return score_rows(len(bars), lambda i: None if not d[i][1] else f(i, d[i][1], d[i][2]))


@strategy(no=62, code='CPR', label='Central pivot range (CPR)', family='Intraday & levels', role='SIGNAL', markets='Idx F&O Eq FX',
          params={'narrow_pct': (0.25, 0.02, 2.0), 'session_offset_min': (0, -720, 720)}, price_lines=('pivot', 'bc', 'tc'),
          equation="from the previous day: P = (H+L+C)/3, BC = (H+L)/2, TC = 2P − BC, width = |TC − BC| ÷ P × 100; "
                   'score = +100 above the upper CPR, −100 below the lower, 0 inside; halved when width > narrow_pct',
          range='−100, −50, 0, +50, +100', reading='narrow CPR (< ~0.25%) = trending day likely: trade the side price holds; wide CPR = range day (smaller score)')
def cpr(bars, p, ctx):
    _, _, _, c, _ = cols(bars)

    def f(i, pd, _o):
        ph, pl, pc, _ = pd
        pv, bc = (ph + pl + pc) / 3, (ph + pl) / 2
        tc = 2 * pv - bc
        top, bot = max(tc, bc), min(tc, bc)
        width = abs(tc - bc) / pv * 100 if pv else 0.0
        s = 100 if c[i] > top else -100 if c[i] < bot else 0
        return s * (1 if width <= p['narrow_pct'] else 0.5), {'pivot': pv, 'bc': bc, 'tc': tc, 'width_pct': width}
    return _prev_day(bars, p, f)


@strategy(no=63, code='FLOOR_PIVOTS', label='Classic floor pivots', family='Intraday & levels', role='SIGNAL', markets='FX Idx Eq',
          params={'session_offset_min': (0, -720, 720)}, price_lines=('pivot', 'r1', 's1', 'r2', 's2'),
          equation='P = (H+L+C)/3; R1 = 2P − L; S1 = 2P − H; R2 = P + (H − L); S2 = P − (H − L) (previous day); '
                   'score = 100·(C − P) ÷ (R1 − P) above P, 100·(C − P) ÷ (P − S1) below',
          range='−100…+100', reading='positive = above the pivot (bullish bias), +100 at R1 or beyond; negative = below, −100 at S1 or beyond; R2/S2 breaks = trend day')
def floor_pivots(bars, p, ctx):
    _, _, _, c, _ = cols(bars)

    def f(i, pd, _o):
        ph, pl, pc, _ = pd
        pv = (ph + pl + pc) / 3
        r1, s1, r2, s2 = 2 * pv - pl, 2 * pv - ph, pv + (ph - pl), pv - (ph - pl)
        d = (r1 - pv) if c[i] >= pv else (pv - s1)
        return (0.0 if d <= 0 else 100 * (c[i] - pv) / d), {'pivot': pv, 'r1': r1, 's1': s1, 'r2': r2, 's2': s2}
    return _prev_day(bars, p, f)


@strategy(no=64, code='CAMARILLA', label='Camarilla pivots', family='Intraday & levels', role='SIGNAL', markets='Idx F&O FX',
          params={'session_offset_min': (0, -720, 720)}, price_lines=('h3', 'l3', 'h4', 'l4'),
          equation='H3 = C + 1.1(H−L)/4, L3 = C − 1.1(H−L)/4, H4 = C + 1.1(H−L)/2, L4 = C − 1.1(H−L)/2 (previous day); '
                   'beyond H4 +100 (breakout), H3…H4 −50 (fade), L3…H3 −50…+50 toward the middle, L4…L3 +50, beyond L4 −100',
          range='−100…+100', reading='±100 = breakout beyond H4/L4 (go with it); between H3 and L3 = range (fade the edges)')
def camarilla(bars, p, ctx):
    _, _, _, c, _ = cols(bars)

    def f(i, pd, _o):
        ph, pl, pc, _ = pd
        r = 1.1 * (ph - pl)
        h3, l3, h4, l4 = pc + r / 4, pc - r / 4, pc + r / 2, pc - r / 2
        x = c[i]
        s = 100 if x > h4 else -100 if x < l4 else -50 if x > h3 else 50 if x < l3 else (-50 * (x - pc) / (r / 4) if r else 0.0)
        return s, {'h3': h3, 'l3': l3, 'h4': h4, 'l4': l4}
    return _prev_day(bars, p, f)


@strategy(no=65, code='FIB_RETRACEMENT', label='Fibonacci retracement', family='Intraday & levels', role='SIGNAL', markets='FX Idx Crypto',
          params={'period': (100, 10, 2000)}, price_lines=('swing_high', 'swing_low', 'fib_382', 'fib_618'),
          equation='swing = highest high and lowest low of n bars; uptrend when the high came after the low; retracement r = (high − C) ÷ (high − low) '
                   '(mirrored in a downtrend); score = +100 for r in 0.382…0.618, +50 below 0.382, 0 for 0.618…0.786, −100 beyond 0.786 (sign by trend)',
          range='−100…+100', reading='+100 = a pullback holding the 38.2–61.8% zone in an uptrend (continuation buy); −100 = deeper than 78.6% (trend in doubt)')
def fib(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    n = p['period']

    def f(i):
        if i < n - 1:
            return None
        w = range(i - n + 1, i + 1)
        jh, jl = max(w, key=lambda k: h[k]), min(w, key=lambda k: lo[k])
        hi, lw = h[jh], lo[jl]
        if hi <= lw:
            return None
        up = jh > jl
        r = (hi - c[i]) / (hi - lw) if up else (c[i] - lw) / (hi - lw)
        s = 50 if r < 0.382 else 100 if r <= 0.618 else 0 if r <= 0.786 else -100
        f382, f618 = (hi - 0.382 * (hi - lw), hi - 0.618 * (hi - lw)) if up else (lw + 0.382 * (hi - lw), lw + 0.618 * (hi - lw))
        return s * (1 if up else -1), {'swing_high': hi, 'swing_low': lw, 'retracement': r, 'fib_382': f382, 'fib_618': f618}
    return score_rows(len(c), f)


@strategy(no=66, code='ASIAN_RANGE_BREAKOUT', label='Asian range / London breakout', family='Intraday & levels', role='SIGNAL', markets='FX',
          params={'range_start_min': (0, 0, 1439), 'range_end_min': (420, 1, 1440)}, data=ID, price_lines=('asia_high', 'asia_low'),
          equation='range = high and low of the bars between range start and end (00:00–07:00 UTC, the Tokyo session); after it: +100 above the high, −100 below the low',
          range='−100, 0, +100', reading='+100 = London has broken the Asian high (long, stop mid-range); −100 = broken the low (short); 0 = inside')
def asian(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    a, b = int(p['range_start_min']), int(p['range_end_min'])
    key, hi, lw, out = None, None, None, []
    for i, bar in enumerate(bars):
        m, k = minutes_of_day(bar), bar['bar_time'].date()
        if k != key:
            key, hi, lw = k, None, None
        if a <= m < b:
            hi = h[i] if hi is None else max(hi, h[i])
            lw = lo[i] if lw is None else min(lw, lo[i])
            out.append(None); continue
        if hi is None or m < a:
            out.append(None); continue
        out.append((100 if c[i] > hi else -100 if c[i] < lw else 0, {'asia_high': hi, 'asia_low': lw}))
    return score_rows(len(c), lambda i: out[i])


@strategy(no=67, code='PREV_DAY_HIGH_LOW', label='Previous day high / low', family='Intraday & levels', role='SIGNAL', markets='FX Idx Eq F&O Cmd Crypto',
          params={'session_offset_min': (0, -720, 720)}, price_lines=('pdh', 'pdl'),
          equation='PDH, PDL = previous day high and low; +100 above PDH, −100 below PDL, inside = 100·(position − 0.5)',
          range='−100…+100', reading='±100 = a break of the previous day range (trend); a failed break back inside points to the other side')
def prev_day(bars, p, ctx):
    _, _, _, c, _ = cols(bars)

    def f(i, pd, _o):
        ph, pl, _, _ = pd
        pos = 0.5 if ph == pl else (c[i] - pl) / (ph - pl)
        return (100 if c[i] > ph else -100 if c[i] < pl else 100 * (pos - 0.5)), {'pdh': ph, 'pdl': pl}
    return _prev_day(bars, p, f)


@strategy(no=68, code='GAP_STRATEGY', label='Gap fill / gap and go', family='Intraday & levels', role='SIGNAL', markets='Eq Idx F&O',
          params={'small_pct': (0.5, 0.05, 5.0), 'session_offset_min': (0, -720, 720)}, price_lines=('prev_close',),
          equation="gap = (today's open − previous close) ÷ previous close × 100; small gap (< small_pct): fade it, score = −sign(gap)·100 until "
                   'the previous close is reached (then 0); large gap: go with it, score = sign(gap)·100 while price stays beyond the open',
          range='−100, 0, +100', reading='small gaps tend to fill (trade back to the previous close); large gaps on volume tend to run (trade in their direction)')
def gap(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    d = days(bars, p['session_offset_min'])

    def f(i):
        start, pd, o = d[i]
        if not pd or not pd[2]:
            return None
        pc = pd[2]
        g = (o - pc) / pc * 100
        if abs(g) < p['small_pct']:
            filled = any((c[j] <= pc) if g > 0 else (c[j] >= pc) for j in range(start, i + 1))
            s = 0.0 if filled or g == 0 else -sign(g) * 100
        else:
            s = sign(g) * 100 if (c[i] - o) * g >= 0 else 0.0
        return s, {'gap_pct': g, 'prev_close': pc}
    return score_rows(len(c), f)


@strategy(no=69, code='HEIKIN_ASHI', label='Heikin-Ashi trend', family='Intraday & levels', role='SIGNAL', markets='FX Crypto Idx',
          params={'period': (3, 1, 20)}, price_lines=('ha_open', 'ha_close'),
          equation='HA close = (O+H+L+C)/4; HA open = (HA open₋₁ + HA close₋₁)/2; per candle +1 green without a lower wick, +0.5 green, '
                   '−0.5 red, −1 red without an upper wick; score = 100 × average over the last n candles',
          range='−100…+100', reading='+100 = strong green candles without lower wicks (strong up); −100 = strong red; near 0 = small bodies, indecision')
def heikin(bars, p, ctx):
    o, h, lo, c, _ = cols(bars)
    ho, hc, pts = [], [], []
    for i in range(len(c)):
        x = (o[i] + h[i] + lo[i] + c[i]) / 4
        y = (o[i] + c[i]) / 2 if i == 0 else (ho[-1] + hc[-1]) / 2
        hh, hl = max(h[i], x, y), min(lo[i], x, y)
        ho.append(y); hc.append(x)
        pts.append((1.0 if min(x, y) <= hl + 1e-12 else 0.5) if x > y else (-1.0 if max(x, y) >= hh - 1e-12 else -0.5) if x < y else 0.0)
    n = p['period']
    return score_rows(len(c), lambda i: None if i < n else (100 * sum(pts[i - n + 1: i + 1]) / n, {'ha_open': ho[i], 'ha_close': hc[i]}))


@strategy(no=70, code='MARKET_STRUCTURE', label='Market structure (break of structure)', family='Intraday & levels', role='SIGNAL', markets='FX Crypto Idx',
          params={'k': (3, 1, 20)}, price_lines=('swing_high', 'swing_low'),
          equation='swing high/low = a bar whose high/low is beyond the k bars either side (confirmed k bars later); +100 after a close above the last '
                   'swing high (break of structure up), −100 after a close below the last swing low; holds until the opposite break',
          range='−100, +100', reading='+100 = bullish structure (higher highs; buy pullbacks); −100 = bearish (lower lows); the flip is a change of character')
def structure(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    k = int(p['k'])
    sh = sl = None
    side, out = 0, []
    for i in range(len(c)):
        j = i - k
        if j - k >= 0:
            if h[j] == highest(h, 2 * k + 1, i):
                sh = h[j]
            if lo[j] == lowest(lo, 2 * k + 1, i):
                sl = lo[j]
        if sh is not None and c[i] > sh:
            side = 1
        elif sl is not None and c[i] < sl:
            side = -1
        out.append(None if sh is None or sl is None else (100 * side, {'swing_high': sh, 'swing_low': sl}))
    return score_rows(len(c), lambda i: out[i])
