"""Strategy library: the shared arithmetic every formula uses (averages, ranges, volatility, sessions, regression).

Why it exists: one tested implementation of each building block, so a thousand formulas do not carry a thousand copies.
Purpose: float series helpers; each output position i uses inputs up to i only. None marks "not enough bars yet".
Must never: look ahead, or turn a missing value into 0. Consumers: every strategy_lib family module.
Architectural position: Stage 3 helpers.
"""
from __future__ import annotations

import math
from datetime import timedelta

S = list  # list[float | None]


def clamp(x: float, lo: float = -100.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


def sign(x: float) -> float:
    return 1.0 if x > 0 else -1.0 if x < 0 else 0.0


def r6(x):
    return None if x is None else round(x, 6)


def cols(bars: list[dict]):
    o = [float(b['open']) for b in bars]
    h = [float(b['high']) for b in bars]
    lo = [float(b['low']) for b in bars]
    c = [float(b['close']) for b in bars]
    v = [float(b.get('volume') or 0) or float(b.get('ticks') or 0) for b in bars]
    return o, h, lo, c, v


def sma(xs: S, n: int) -> S:
    out, s, q = [], 0.0, []
    for x in xs:
        if x is None:
            out.append(None); q.clear(); s = 0.0; continue
        q.append(x); s += x
        if len(q) > n:
            s -= q.pop(0)
        out.append(s / n if len(q) == n else None)
    return out


def ema(xs: S, n: int) -> S:
    a, e, out, seen = 2 / (n + 1), None, [], 0
    for x in xs:
        if x is None:
            out.append(None); continue
        e = x if e is None else e + a * (x - e)
        seen += 1
        out.append(e if seen >= n else None)
    return out


def wilder(xs: S, n: int) -> S:
    out, e, buf = [], None, []
    for x in xs:
        if x is None:
            out.append(None); continue
        if e is None:
            buf.append(x)
            if len(buf) == n:
                e = sum(buf) / n
            out.append(e)
        else:
            e = (e * (n - 1) + x) / n
            out.append(e)
    return out


def wma(xs: S, n: int) -> S:
    w = n * (n + 1) / 2
    return [None if i < n - 1 or any(xs[j] is None for j in range(i - n + 1, i + 1)) else
            sum(xs[i - n + 1 + k] * (k + 1) for k in range(n)) / w for i in range(len(xs))]


def stdev(xs: S, n: int) -> S:
    out = []
    for i in range(len(xs)):
        w = xs[max(0, i - n + 1): i + 1]
        if len(w) < n or any(x is None for x in w):
            out.append(None); continue
        m = sum(w) / n
        out.append(math.sqrt(sum((x - m) ** 2 for x in w) / n))
    return out


def tr(h, lo, c) -> list[float]:
    return [h[0] - lo[0]] + [max(h[i] - lo[i], abs(h[i] - c[i - 1]), abs(lo[i] - c[i - 1])) for i in range(1, len(c))]


def atr(h, lo, c, n: int = 14) -> S:
    return wilder(tr(h, lo, c), n)


def highest(xs, n: int, i: int, lag: int = 0):
    j = i - lag
    return None if j - n + 1 < 0 else max(xs[j - n + 1: j + 1])


def lowest(xs, n: int, i: int, lag: int = 0):
    j = i - lag
    return None if j - n + 1 < 0 else min(xs[j - n + 1: j + 1])


def rsi(c, n: int) -> S:
    up = [0.0] + [max(0.0, c[i] - c[i - 1]) for i in range(1, len(c))]
    dn = [0.0] + [max(0.0, c[i - 1] - c[i]) for i in range(1, len(c))]
    au, ad = wilder(up[1:], n), wilder(dn[1:], n)
    out = [None]
    for u, d in zip(au, ad):
        out.append(None if u is None else (100.0 if d == 0 else 100 - 100 / (1 + u / d)))
    return out


def linreg(ys: list[float]) -> tuple[float, float, float]:
    """Slope, intercept (at x = 0), R² of ys against 0..n−1."""
    n = len(ys)
    mx, my = (n - 1) / 2, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in range(n))
    sxy = sum((x - mx) * (y - my) for x, y in enumerate(ys))
    b = sxy / sxx if sxx else 0.0
    a = my - b * mx
    sst = sum((y - my) ** 2 for y in ys)
    sse = sum((y - (a + b * x)) ** 2 for x, y in enumerate(ys))
    return b, a, (1 - sse / sst) if sst else 0.0


def logret(c) -> S:
    return [None] + [math.log(c[i] / c[i - 1]) if c[i - 1] > 0 and c[i] > 0 else None for i in range(1, len(c))]


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def sd(xs):
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def ols(xs, ys) -> tuple[float, float]:
    """beta, alpha of y = alpha + beta·x."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0
    return b, my - b * mx


def corr(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va, vb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    return None if not va or not vb else sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def day_of(bar, offset_min: float = 0):
    """The trading day a bar belongs to: its UTC time shifted by offset minutes (e.g. a session that starts at 22:00)."""
    return (bar['bar_time'] + timedelta(minutes=offset_min)).date()


def days(bars, offset_min: float = 0):
    """Per bar: (index of the first bar of its day, previous day's (H, L, C, O) or None, this day's open)."""
    out, start, prev, cur_h, cur_l, cur_o, cur_c, key = [], 0, None, None, None, None, None, None
    for i, b in enumerate(bars):
        k = day_of(b, offset_min)
        if k != key:
            if key is not None:
                prev = (cur_h, cur_l, cur_c, cur_o)
            key, start, cur_h, cur_l, cur_o = k, i, float(b['high']), float(b['low']), float(b['open'])
        cur_h, cur_l, cur_c = max(cur_h, float(b['high'])), min(cur_l, float(b['low'])), float(b['close'])
        out.append((start, prev, cur_o))
    return out


def minutes_of_day(bar) -> int:
    t = bar['bar_time']
    return t.hour * 60 + t.minute


def align(ctx_series, n: int):
    """A context series (list per bar) cut or padded to n bars."""
    s = list(ctx_series or [])
    return (s + [None] * n)[:n]


def score_rows(n: int, f) -> list:
    """Run f(i) -> None | (score, inputs) for every bar, rounding inputs."""
    out = []
    for i in range(n):
        r = f(i)
        if r is None:
            out.append(None)
        else:
            s, inp = r
            out.append((round(clamp(s), 4), {k: (r6(v) if isinstance(v, float) else v) for k, v in inp.items()}))
    return out
