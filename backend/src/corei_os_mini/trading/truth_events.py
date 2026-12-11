"""Signal Truth Engine · layers 1–2 (1.39.0, DEC-191): events, the real trade path, and how unique each trade is.

Why it exists: a formula's value is in what happens when you act on it. Testing every bar counts the same move twenty
times and gives false confidence; testing "did price go up in h bars" ignores the stop that would have closed the trade
first. This module finds the moments a formula acts and replays the trade a person would have taken, bar by bar.
Purpose:
  atr(bars, n)                   Wilder ATR per bar (None while warming up), analytics floats.
  events(scores, threshold, ...) the bars where a formula ACTS: it takes a side (ENTRY), changes side (FLIP) or steps
                                 up to a higher strength bucket on the same side (STEP).
  simulate(bars, i, side, ...)   the trade from the next bar's open: SL, TP1 (part booked, stop to break-even), TP2 or
                                 time-out; which came first, MFE and MAE in ATR, bars to each, the result in R after
                                 spread, slippage and commission. On a bar that touches both the stop and a target the
                                 stop is assumed first (never flatter the formula).
  uniqueness(spans, n)           López de Prado's average uniqueness: a trade that overlaps four others weighs about a
                                 quarter, so one long move counts as about one case.
Must never: look past the bar it is answering for when finding events (scores up to bar i only), use the event bar's own
close as the entry (entry is the next bar's open), treat analytics floats as money (prices for orders are built later as
exact decimals in trading.cockpit), or report an outcome it could not see (too few bars left → None).
Dependencies: none (pure functions). Consumers: trading.truth (the factory), trading.brain, trading.cockpit.
Architectural position: Stage 3 research, pure arithmetic over closed bars.
"""
from __future__ import annotations

from typing import Any

BUCKETS = (50.0, 70.0, 90.0)


def _f(x: Any) -> float | None:
    return None if x is None else float(x)


def atr(bars: list[dict], n: int = 14) -> list[float | None]:
    """Wilder's average true range; None until n bars have been seen."""
    out: list[float | None] = []
    prev_close = None
    value = None
    trs: list[float] = []
    for b in bars:
        h, lo, c = float(b['high']), float(b['low']), float(b['close'])
        tr = h - lo if prev_close is None else max(h - lo, abs(h - prev_close), abs(lo - prev_close))
        prev_close = c
        if value is None:
            trs.append(tr)
            if len(trs) == n:
                value = sum(trs) / n
            out.append(value)
        else:
            value = (value * (n - 1) + tr) / n
            out.append(value)
    return out


def score_of(x: Any) -> float | None:
    """A compute() row is None or (score, inputs); a plain number is accepted too."""
    if x is None:
        return None
    if isinstance(x, (tuple, list)):
        return _f(x[0])
    return _f(x)


def bucket(score: float, buckets: tuple[float, ...] = BUCKETS) -> int:
    """0 below the first bucket, 1 for [50, 70), 2 for [70, 90), 3 for 90 and above (by default)."""
    a = abs(score)
    return sum(1 for b in buckets if a >= b)


def events(scores: list, threshold: float = 40.0, buckets: tuple[float, ...] = BUCKETS, exit_threshold: float | None = None) -> list[dict]:
    """The bars where the formula acts. A side is taken at |score| ≥ threshold and held until |score| falls below the exit
    threshold (half the threshold by default) or the sign turns. Uses scores up to bar i only."""
    ex = threshold / 2 if exit_threshold is None else exit_threshold
    side = None
    last_bucket = 0
    out: list[dict] = []
    for i, raw in enumerate(scores):
        s = score_of(raw)
        if s is None:
            continue
        new = side
        if s >= threshold:
            new = 'BUY'
        elif s <= -threshold:
            new = 'SELL'
        elif side == 'BUY' and s < ex or side == 'SELL' and s > -ex:
            new = None
        b = bucket(s, buckets)
        if new is not None and new != side:
            out.append({'i': i, 'side': new, 'kind': 'FLIP' if side else 'ENTRY', 'score': round(s, 2), 'bucket': b})
            last_bucket = b
        elif new is not None and new == side and b > last_bucket:
            out.append({'i': i, 'side': new, 'kind': 'STEP', 'score': round(s, 2), 'bucket': b})
            last_bucket = b
        elif new is None:
            last_bucket = 0
        side = new
    return out


def simulate(bars: list[dict], i: int, side: str, atr_value: float | None, *, sl_atr: float = 1.0, tp1_atr: float = 1.0,
             tp2_atr: float = 2.0, horizon: int = 24, partial: float = 0.5, breakeven: bool = True,
             slippage_bps: float = 1.0, commission_bps: float = 0.0) -> dict | None:
    """Replay the trade decided on bar i (entered at bar i+1's open). Returns None when the bar has no ATR or there is no
    next bar. A trade cut short by the end of the data is marked open (complete=False) and is not used for statistics."""
    if atr_value is None or atr_value <= 0 or i + 1 >= len(bars):
        return None
    d = 1 if side == 'BUY' else -1
    entry = float(bars[i + 1]['open'])
    risk = sl_atr * atr_value
    sl = entry - d * risk
    tp1 = entry + d * tp1_atr * atr_value
    tp2 = entry + d * tp2_atr * atr_value
    spread = _f(bars[i + 1].get('spread_avg')) or 0.0
    cost_price = spread + entry * (2 * slippage_bps + commission_bps) / 10000.0
    cost_r = cost_price / risk if risk else 0.0
    mfe = mae = 0.0
    first = None
    bars_tp1 = bars_tp2 = bars_sl = None
    booked = 0.0           # R already booked on the first part
    stop = sl
    rest_r = None
    end = min(len(bars), i + 1 + horizon)
    complete = i + horizon < len(bars)
    last_j = i + 1
    for j in range(i + 1, end):
        last_j = j
        h, lo = float(bars[j]['high']), float(bars[j]['low'])
        fav = (h - entry) * d if d == 1 else (entry - lo)
        adv = (entry - lo) if d == 1 else (h - entry)
        mfe = max(mfe, fav / atr_value)
        mae = max(mae, adv / atr_value)
        hit_stop = lo <= stop if d == 1 else h >= stop
        if bars_tp1 is None:
            hit_tp1 = h >= tp1 if d == 1 else lo <= tp1
            if hit_stop:                      # stop first when both are touched on one bar
                first, bars_sl = 'SL', j - i
                rest_r = -1.0
                break
            if hit_tp1:
                bars_tp1 = j - i
                booked = partial * tp1_atr / sl_atr
                if breakeven:
                    stop = entry
                hit_tp2 = h >= tp2 if d == 1 else lo <= tp2
                if hit_tp2:
                    first, bars_tp2 = 'TP2', j - i
                    rest_r = tp2_atr / sl_atr
                    break
                continue
        else:
            if hit_stop:
                first = 'TP1'
                rest_r = (stop - entry) * d / risk
                break
            hit_tp2 = h >= tp2 if d == 1 else lo <= tp2
            if hit_tp2:
                first, bars_tp2 = 'TP2', j - i
                rest_r = tp2_atr / sl_atr
                break
    if first is None:
        if not complete and bars_tp1 is None:
            return {'i': i, 'side': side, 'complete': False}
        close = float(bars[last_j]['close'])
        mark = (close - entry) * d / risk
        if bars_tp1 is not None:
            first = 'TP1'
            rest_r = mark
        else:
            first = 'TIMEOUT'
            rest_r = mark
    if bars_tp1 is not None:
        r = booked + (1 - partial) * rest_r
    else:
        r = rest_r
    return {'i': i, 'exit': last_j, 'side': side, 'complete': True, 'first': first, 'tp1_before_sl': bars_tp1 is not None,
            'tp2': first == 'TP2', 'sl': first == 'SL', 'timeout': first == 'TIMEOUT', 'bars_tp1': bars_tp1, 'bars_tp2': bars_tp2,
            'bars_sl': bars_sl, 'mfe': round(mfe, 4), 'mae': round(mae, 4), 'r': round(r - cost_r, 6), 'cost_r': round(cost_r, 6),
            'entry': entry, 'risk': risk}


def uniqueness(spans: list[tuple[int, int]], n_bars: int) -> list[float]:
    """Average uniqueness of each [start, end] span: mean over its bars of 1 / (number of spans covering the bar)."""
    if not spans:
        return []
    cover = [0] * (n_bars + 1)
    for s, e in spans:
        for t in range(max(0, s), min(n_bars, e) + 1):
            cover[t] += 1
    out = []
    for s, e in spans:
        ts = range(max(0, s), min(n_bars, e) + 1)
        vals = [1.0 / cover[t] for t in ts if cover[t]]
        out.append(sum(vals) / len(vals) if vals else 1.0)
    return out
