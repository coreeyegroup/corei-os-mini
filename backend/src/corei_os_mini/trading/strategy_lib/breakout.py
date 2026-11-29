"""Strategy library · breakout and channel (12–20): Turtle, Keltner, Bollinger breakout, Williams volatility breakout, NR7,
inside bar, Chandelier exit, 52-week high, triangle breakout.

Why it exists: the professional breakout formulas beyond the core Donchian channel (11), each scored −100…+100.
Purpose: one registered function per formula. Must never: look at a later bar. Dependencies: strategy_lib.series.
Consumers: the strategy_lib registry. Architectural position: Stage 3 formulas.
"""
from __future__ import annotations

from . import strategy
from .series import atr, clamp, cols, days, ema, highest, linreg, lowest, score_rows, sma, stdev


@strategy(no=12, code='TURTLE', label='Turtle trading system', family='Breakout', role='SIGNAL', markets='FX Cmd Idx',
          params={'entry': (20, 5, 300), 'exit': (10, 2, 200), 'atr_period': (20, 2, 200)},
          price_lines=('entry_high', 'entry_low', 'exit_high', 'exit_low'),
          equation='long when C > highest high of the previous entry bars, exit long when C < lowest low of the previous exit bars '
                   '(short mirrored); N = ATR20 for stops (2N) and size (1% ÷ N); score = +100 long, −100 short, 0 flat',
          range='−100, 0, +100', reading='+100 = in a long breakout, −100 = in a short breakout, 0 = flat (no position)')
def turtle(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    a, e, x, side, out = atr(h, lo, c, p['atr_period']), p['entry'], p['exit'], 0, []
    for i in range(len(c)):
        eh, el, xh, xl = highest(h, e, i, 1), lowest(lo, e, i, 1), highest(h, x, i, 1), lowest(lo, x, i, 1)
        if eh is None or a[i] is None:
            out.append(None); continue
        if side == 1 and c[i] < xl or side == -1 and c[i] > xh:
            side = 0
        if c[i] > eh:
            side = 1
        elif c[i] < el:
            side = -1
        out.append((100 * side, {'entry_high': eh, 'entry_low': el, 'exit_high': xh, 'exit_low': xl, 'n': a[i]}))
    return score_rows(len(c), lambda i: out[i])


@strategy(no=13, code='KELTNER_BREAKOUT', label='Keltner channel breakout', family='Breakout', role='SIGNAL', markets='FX Idx Crypto',
          params={'period': (20, 2, 300), 'atr_period': (10, 2, 200), 'multiplier': (2.0, 0.5, 6.0)}, price_lines=('middle', 'upper', 'lower'),
          equation='middle = EMA20; bands = middle ± m·ATR10; score = 100·(C − middle) ÷ (m·ATR)',
          range='−100…+100', reading='+100 = at or beyond the upper band (strong up-momentum); −100 = beyond the lower band; near 0 = inside, ranging')
def keltner(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    m, a, k = ema(c, p['period']), atr(h, lo, c, p['atr_period']), p['multiplier']
    return score_rows(len(c), lambda i: None if m[i] is None or not a[i] else
                      (100 * (c[i] - m[i]) / (k * a[i]), {'middle': m[i], 'upper': m[i] + k * a[i], 'lower': m[i] - k * a[i]}))


@strategy(no=14, code='BOLLINGER_BREAKOUT', label='Bollinger breakout', family='Breakout', role='SIGNAL', markets='FX Idx Eq Crypto',
          params={'period': (20, 2, 300), 'deviations': (2.0, 0.5, 5.0)}, price_lines=('middle', 'upper', 'lower'),
          equation='bands = SMA20 ± 2σ; %B = (C − lower) ÷ (upper − lower); score = 100·(C − SMA) ÷ (k·σ)  (the reverse of reversion #32)',
          range='−100…+100 (%B 0…1 inside the bands)', reading='+100 = closing at or above the upper band (breakout long); −100 = at or below the lower band (breakdown short)')
def bollinger_breakout(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    m, s, k = sma(c, p['period']), stdev(c, p['period']), p['deviations']
    return score_rows(len(c), lambda i: None if m[i] is None or not s[i] else
                      (100 * (c[i] - m[i]) / (k * s[i]), {'middle': m[i], 'upper': m[i] + k * s[i], 'lower': m[i] - k * s[i],
                                                          'percent_b': (c[i] - m[i] + k * s[i]) / (2 * k * s[i])}))


@strategy(no=15, code='WILLIAMS_VOL_BREAKOUT', label='Volatility breakout (Larry Williams)', family='Breakout', role='SIGNAL',
          markets='Idx F&O FX Crypto', params={'k': (0.6, 0.1, 2.0), 'session_offset_min': (0, -720, 720)}, price_lines=('buy_stop', 'sell_stop'),
          equation="buy stop = today's open + k·(yesterday's H − L); sell stop = open − k·range; score = 100·(C − open) ÷ (k·range)",
          range='−100…+100', reading='+100 = the buy stop has been hit (long for the day); −100 = the sell stop hit (short); in between = waiting')
def williams_breakout(bars, p, ctx):
    _, _, _, c, _ = cols(bars)
    d = days(bars, p['session_offset_min'])

    def f(i):
        _start, prev, o = d[i]
        if not prev or prev[0] <= prev[1]:
            return None
        r = p['k'] * (prev[0] - prev[1])
        return 100 * (c[i] - o) / r, {'buy_stop': o + r, 'sell_stop': o - r}
    return score_rows(len(c), f)


def _pattern_break(h, lo, c, find, look):
    """The latest pattern bar within `look` bars; +100 above its high, −100 below its low, 0 inside."""
    def f(i):
        for j in range(i - 1, max(-1, i - 1 - look), -1):
            if find(j):
                return (100 if c[i] > h[j] else -100 if c[i] < lo[j] else 0), {'pattern_high': h[j], 'pattern_low': lo[j], 'bars_since': i - j}
        return (0.0, {'pattern_high': None, 'pattern_low': None, 'bars_since': None}) if i >= look else None
    return f


@strategy(no=16, code='NR7_BREAKOUT', label='Narrow range 7 breakout', family='Breakout', role='SIGNAL', markets='Eq Idx FX',
          params={'period': (7, 3, 50), 'look': (5, 1, 50)}, price_lines=('pattern_high', 'pattern_low'),
          equation="NR bar = H − L smallest of the last n bars; score = +100 when C breaks above that bar's high, −100 below its low (within `look` bars)",
          range='−100, 0, +100', reading='a narrow bar marks compression; its break starts the move: +100 long, −100 short, 0 still inside')
def nr7(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    n = p['period']
    rng = [h[i] - lo[i] for i in range(len(c))]
    return score_rows(len(c), _pattern_break(h, lo, c, lambda j: j >= n - 1 and rng[j] == min(rng[j - n + 1: j + 1]), p['look']))


@strategy(no=17, code='INSIDE_BAR_BREAKOUT', label='Inside-bar breakout', family='Breakout', role='SIGNAL', markets='FX Idx',
          params={'look': (5, 1, 50)}, price_lines=('pattern_high', 'pattern_low'),
          equation="mother bar j: H(j+1) ≤ H(j) and L(j+1) ≥ L(j); score = +100 when C > mother high, −100 when C < mother low",
          range='−100, 0, +100', reading='+100 = upside break of the mother bar (long, stop at its low); −100 = downside break')
def inside_bar(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    return score_rows(len(c), _pattern_break(h, lo, c, lambda j: j + 1 < len(c) and h[j + 1] <= h[j] and lo[j + 1] >= lo[j], p['look']))


@strategy(no=18, code='CHANDELIER', label='ATR channel / Chandelier exit', family='Breakout', role='SIGNAL', markets='FX Idx Eq',
          params={'period': (22, 2, 300), 'multiplier': (3.0, 0.5, 10.0)}, price_lines=('long_stop', 'short_stop'),
          equation='long stop = HH22 − 3·ATR22; short stop = LL22 + 3·ATR22; long while C > long stop, short once C < it (and back)',
          range='−100, +100', reading='+100 = long side (trail with the long stop); −100 = short side; a flip is the exit and reversal')
def chandelier(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    n, m = p['period'], p['multiplier']
    a, side, out = atr(h, lo, c, n), 1, []
    for i in range(len(c)):
        hh, ll = highest(h, n, i), lowest(lo, n, i)
        if hh is None or a[i] is None:
            out.append(None); continue
        ls, ss = hh - m * a[i], ll + m * a[i]
        if side == 1 and c[i] < ls:
            side = -1
        elif side == -1 and c[i] > ss:
            side = 1
        out.append((100 * side, {'long_stop': ls, 'short_stop': ss}))
    return score_rows(len(c), lambda i: out[i])


@strategy(no=19, code='HIGH_52W', label='52-week high breakout', family='Breakout', role='SIGNAL', markets='Eq Idx',
          params={'period': (252, 20, 1000), 'floor': (0.7, 0.3, 0.95)}, price_lines=('period_high',),
          equation='distance = C ÷ highest high of n bars (252 daily = 52 weeks); score = 200·(distance − floor) ÷ (1 − floor) − 100',
          range='−100…+100', reading='+100 = at a new 52-week high (momentum long); −100 = at or below `floor` of the high (avoid longs)')
def high_52w(bars, p, ctx):
    _, h, _, c, _ = cols(bars)
    n, fl = p['period'], p['floor']
    return score_rows(len(c), lambda i: None if i < n - 1 else
                      (200 * (c[i] / highest(h, n, i) - fl) / (1 - fl) - 100, {'period_high': highest(h, n, i), 'distance': c[i] / highest(h, n, i)}))


@strategy(no=20, code='TRIANGLE_BREAKOUT', label='Triangle / flag breakout', family='Breakout', role='SIGNAL', markets='Eq Idx Crypto',
          params={'period': (40, 10, 300), 'volume_mult': (1.5, 1.0, 5.0)}, data=('bars', 'volume'), price_lines=('upper_line', 'lower_line'),
          equation='lines fitted (least squares) to the highs and to the lows of the previous n bars and extended to now; converging = the gap narrows; '
                   'score = +100 when C > upper line with volume > m × average, −100 below the lower line, else 0',
          range='−100, 0, +100', reading='a volume-confirmed close outside a narrowing pattern = entry in that direction; 0 = still inside or no volume')
def triangle(bars, p, ctx):
    _, h, lo, c, v = cols(bars)
    n = p['period']
    av = sma(v, n)

    def f(i):
        if i < n or av[i - 1] is None:
            return None
        bh, ah, _ = linreg(h[i - n: i])
        bl, al, _ = linreg(lo[i - n: i])
        up, dn = ah + bh * n, al + bl * n
        conv = (up - dn) < (ah - al)
        vol_ok = av[i - 1] > 0 and v[i] > p['volume_mult'] * av[i - 1]
        s = (100 if c[i] > up else -100 if c[i] < dn else 0) if conv and vol_ok else 0
        return s, {'upper_line': up, 'lower_line': dn, 'converging': 1.0 if conv else 0.0}
    return score_rows(len(c), f)


_ = clamp
