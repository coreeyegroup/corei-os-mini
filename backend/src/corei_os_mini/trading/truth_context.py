"""Signal Truth Engine · layer 3 (1.39.0, DEC-191): the context fingerprint of a bar.

Why it exists: an all-history hit rate answers the wrong question. A trend formula that works in London trends and fails
in Asian ranges averages to a coin flip. Each event therefore carries a short, categorical description of the
conditions it happened in, so the probability can be asked "in conditions like now".
Purpose:
  fingerprint(bars, feats, i, side, ...)  about fifteen categorical features of bar i for a trade on `side`:
      regime (trend with / against the side, range, transition), volatility (high / normal / low), session (by market),
      weekday, expiry day, news event window, higher-timeframe alignment, distance to the previous day's high/low,
      round-number proximity, cross-asset agreement, spread against ATR, bars since the formula last acted, the speed
      of the score, and the strength bucket.
  session_of(t, market)                   the trading session of a bar start (FX: Asia / London / London-NY overlap / NY;
                                          India: open / mid-day / close; other: hour bands).
  FEATURES, LABELS                        the feature names and their readable labels for screens.
Must never: use a bar after i (every input is known at the close of bar i), guess data that is not collected (a missing
input is 'NA', said as "not collected"), or carry money values.
Dependencies: intel.regime (the platform's regime classifier, the same one every screen uses).
Consumers: trading.truth, trading.brain, trading.cockpit.
Architectural position: Stage 3 research features, pure functions.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..intel import regime as regime_mod

IST = ZoneInfo('Asia/Kolkata')
FEATURES = ('bucket', 'regime', 'vol', 'session', 'weekday', 'expiry', 'event', 'htf', 'level', 'round', 'cross',
            'spread', 'since', 'speed')
LABELS = {'bucket': 'Strength', 'regime': 'Market state', 'vol': 'Volatility', 'session': 'Session', 'weekday': 'Day',
          'expiry': 'Expiry day', 'event': 'News window', 'htf': 'Higher timeframe', 'level': 'Key level', 'round': 'Round number',
          'cross': 'Related market', 'spread': 'Spread', 'since': 'Since last signal', 'speed': 'Score speed'}
DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')


def _utc(t) -> datetime:
    if isinstance(t, str):
        t = datetime.fromisoformat(t)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def is_india(market: str | None) -> bool:
    return (market or '').upper() in ('NSE', 'BSE', 'NFO', 'BFO', 'MCX', 'INDIA', 'NSE_INDEX', 'IN')


def session_of(t, market: str | None) -> str:
    t = _utc(t)
    if is_india(market):
        local = t.astimezone(IST)
        m = local.hour * 60 + local.minute
        if m < 10 * 60 + 15:
            return 'IN_OPEN'
        if m >= 14 * 60 + 30:
            return 'IN_CLOSE'
        return 'IN_MID'
    h = t.hour   # every other market by the global FX sessions (UTC hours)
    if 12 <= h < 16:
        return 'LDN_NY'
    if 7 <= h < 12:
        return 'LONDON'
    if 16 <= h < 21:
        return 'NEW_YORK'
    return 'ASIA'


def _regime(feat: dict | None, i: int, side: str) -> tuple[str, str]:
    if not feat:
        return 'NA', 'NA'
    try:
        cls = regime_mod.classify(feat, i + 1)
    except Exception:  # noqa: BLE001 - a feature row without the regime inputs
        return 'NA', 'NA'
    r = cls.get('regime') or 'NA'
    if r in ('TREND_UP', 'TREND_DOWN'):
        with_side = (r == 'TREND_UP') == (side == 'BUY')
        r = 'TREND_WITH' if with_side else 'TREND_AGAINST'
    elif r == 'WARMING_UP':
        r = 'NA'
    v = cls.get('volatility') or 'NA'
    return r, v


def _prev_day_levels(bars: list[dict], i: int) -> tuple[float, float] | None:
    day = _utc(bars[i]['bar_time']).date()
    hi = lo = None
    prev_day = None
    for j in range(i - 1, -1, -1):
        d = _utc(bars[j]['bar_time']).date()
        if d == day:
            continue
        if prev_day is None:
            prev_day = d
        if d != prev_day:
            break
        h, l_ = float(bars[j]['high']), float(bars[j]['low'])
        hi = h if hi is None else max(hi, h)
        lo = l_ if lo is None else min(lo, l_)
    return None if hi is None else (hi, lo)


def _round_step(price: float) -> float:
    for step in (10000, 1000, 100, 50, 10, 5, 1, 0.5, 0.1, 0.05, 0.01, 0.005, 0.001):
        if price / step >= 50:
            return step
    return 0.0005


def fingerprint(bars: list[dict], feats: list[dict] | None, i: int, side: str, *, atr_value: float | None, scores: list,
                market: str | None = None, since: int | None = None, events_at: list[datetime] | None = None,
                event_window_h: float = 2.0, expiry_days: set | None = None, cross: list[float | None] | None = None,
                bucket_value: int | None = None) -> dict:
    """Categorical context of bar i for a trade on `side`. Every value is a short code; 'NA' when not known."""
    from .truth_events import score_of
    f = feats[i] if feats and i < len(feats) else None
    reg, vol = _regime(f, i, side)
    t = _utc(bars[i]['bar_time'])
    close = float(bars[i]['close'])
    out = {'bucket': str(bucket_value) if bucket_value is not None else 'NA', 'regime': reg, 'vol': vol,
           'session': session_of(t, market), 'weekday': DAYS[t.weekday()]}
    if expiry_days is None:
        out['expiry'] = 'NA'
    else:
        out['expiry'] = 'YES' if t.astimezone(IST).date() in expiry_days else 'NO'
    if events_at is None:
        out['event'] = 'NA'
    else:
        w = timedelta(hours=event_window_h)
        out['event'] = 'YES' if any(abs(e - t) <= w for e in events_at) else 'NO'
    e50, e200 = (f or {}).get('ema50'), (f or {}).get('ema200')
    if e50 is None or e200 is None:
        out['htf'] = 'NA'
    else:
        up = float(e50) > float(e200)
        out['htf'] = 'ALIGNED' if up == (side == 'BUY') else 'OPPOSED'
    lv = _prev_day_levels(bars, i) if atr_value else None
    if lv is None or not atr_value:
        out['level'] = 'NA'
    else:
        hi, lo = lv
        ahead = hi if side == 'BUY' else lo
        dist = abs(ahead - close) / atr_value
        out['level'] = 'NEAR' if dist < 0.5 else 'FAR'
    if atr_value:
        step = _round_step(close)
        nearest = round(close / step) * step
        out['round'] = 'NEAR' if abs(nearest - close) < 0.25 * atr_value else 'FAR'
    else:
        out['round'] = 'NA'
    if cross is None or i >= len(cross) or i < 20 or cross[i] is None or cross[i - 20] is None:
        out['cross'] = 'NA'
    else:
        up = cross[i] > cross[i - 20]
        out['cross'] = 'AGREE' if up == (side == 'BUY') else 'DISAGREE'
    spread = bars[i].get('spread_avg')
    if spread is None or not atr_value:
        out['spread'] = 'NA'
    else:
        out['spread'] = 'WIDE' if float(spread) > 0.1 * atr_value else 'TIGHT'
    out['since'] = 'NA' if since is None else ('FRESH' if since <= 3 else 'SETTLED' if since <= 20 else 'OLD')
    s_now = score_of(scores[i]) if i < len(scores) else None
    s_before = score_of(scores[i - 3]) if i >= 3 else None
    if s_now is None or s_before is None:
        out['speed'] = 'NA'
    else:
        change = (s_now - s_before) * (1 if side == 'BUY' else -1)
        out['speed'] = 'RISING' if change > 10 else 'FALLING' if change < -10 else 'STEADY'
    return out
