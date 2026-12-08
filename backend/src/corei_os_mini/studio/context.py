"""Market context as rule inputs (1.32.0, SI-18): the economic-event window and the option-chain reading become features
every rule, graph and algorithm can use, point-in-time, in the runtime and in every backtest alike.

Why it exists: 1.31.0 could filter on regime and higher timeframes, but "do not enter 30 minutes around a high-impact
event" and "only sell premium when the put/call ratio is high" could not be written as rules: the event calendar and
the option chain lived outside the strategy's feature rows.
Purpose: enrich(db, account_id, symbol, bars, rows, tf, market) adds to every row:
  event_window (1 inside ±window minutes of a HIGH-impact event, else 0), minutes_to_event, minutes_since_event;
  oc_pcr, oc_atm_iv, oc_iv_rank, oc_max_pain_gap_pct, oc_age_min — from the latest option-chain snapshot taken at or
  before the bar's close and no older than oc_max_age_minutes (else absent).
FEATURES lists the names (they appear in the Studio's rule editor).
Must never: use a snapshot taken after the bar closed (no look-ahead); invent a value when there is no data (the feature
is absent, and a rule on it does not hold); fail a run because context is missing (errors leave the rows unchanged).
Dependencies: intel_events, fno_events, oc_snapshots, cfg_symbol_mappings, stratintel.settings. Consumers:
trading.runtime.series, trading.backtest, trading.optimise, studio.service.preview.
Architectural position: Stage 2→4 boundary, feature enrichment.
"""
from __future__ import annotations

import logging
from bisect import bisect_left, bisect_right
from datetime import timedelta

log = logging.getLogger(__name__)
FEATURES = ('event_window', 'minutes_to_event', 'minutes_since_event', 'oc_pcr', 'oc_atm_iv', 'oc_iv_rank', 'oc_max_pain_gap_pct', 'oc_age_min')


def _underlying(db, account_id, symbol: str) -> tuple[str, str | None]:
    if not account_id:
        return symbol.upper(), None
    r = db.execute("""SELECT i.underlying, i.symbol, i.market FROM cfg_symbol_mappings m JOIN cfg_instruments i ON i.id=m.instrument_id
                      JOIN cfg_accounts a ON a.connection_id=m.connection_id WHERE a.id=%s AND m.broker_symbol=%s LIMIT 1""",
                   (str(account_id), symbol)).fetchone()
    if r:
        return (r['underlying'] or r['symbol'] or symbol).upper(), r['market']
    return symbol.upper(), None


def _currencies(symbol: str, market: str | None) -> list[str]:
    s = ''.join(ch for ch in symbol.upper() if ch.isalpha())
    out = ['ALL']
    if len(s) >= 6 and s[:6].isalpha() and (market or '').upper() not in ('NSE', 'BSE', 'NSE_FO', 'INDIA'):
        out += [s[:3], s[3:6]]
    if (market or '').upper() in ('NSE', 'BSE', 'NSE_FO', 'INDIA') or 'NIFTY' in s or 'SENSEX' in s:
        out.append('INR')
    return out


def enrich(db, account_id, symbol: str, bars: list[dict], rows: list[dict], tf: str, market: str | None = None) -> list[dict]:
    if not bars or not rows:
        return rows
    try:
        with db.transaction():
            return _enrich(db, account_id, symbol, bars, rows, tf, market)
    except Exception:  # noqa: BLE001 - context never stops a run; the features are simply absent
        log.exception('context features for %s', symbol)
        return rows


def _enrich(db, account_id, symbol, bars, rows, tf, market):
    from ..intel import engine
    from ..stratintel import settings
    cfg = settings.get(db)
    window = int(cfg['regime'].get('event_minutes', 60))
    oc_age = int(cfg.get('context', {}).get('oc_max_age_minutes', 24 * 60))
    und, inst_market = _underlying(db, account_id, symbol)
    closes = [engine.bar_end(b['bar_time'], tf, market) for b in bars]
    lo, hi = closes[0] - timedelta(days=8), closes[-1] + timedelta(days=8)
    times = [r['at'] for r in db.execute("SELECT at FROM intel_events WHERE impact='HIGH' AND currency = ANY(%s) AND at BETWEEN %s AND %s",
                                         (_currencies(symbol, market or inst_market), lo, hi)).fetchall()]
    times += [r['at'] for r in db.execute("""SELECT at FROM fno_events WHERE impact='HIGH' AND at BETWEEN %s AND %s
                                             AND (cardinality(underlyings) = 0 OR %s = ANY(underlyings))""", (lo, hi, und)).fetchall()]
    times.sort()
    snaps = db.execute('SELECT taken_at, metrics FROM oc_snapshots WHERE underlying=%s AND taken_at BETWEEN %s AND %s ORDER BY taken_at',
                       (und, closes[0] - timedelta(minutes=oc_age), closes[-1])).fetchall()
    snap_t = [s['taken_at'] for s in snaps]
    out = []
    for i, row in enumerate(rows):
        c = closes[i]
        extra: dict = {}
        k = bisect_left(times, c)
        nxt = times[k] if k < len(times) else None
        prev = times[bisect_right(times, c) - 1] if bisect_right(times, c) > 0 else None
        to_next = (nxt - c).total_seconds() / 60 if nxt else None
        since = (c - prev).total_seconds() / 60 if prev else None
        extra['event_window'] = 1.0 if (to_next is not None and to_next <= window) or (since is not None and since <= window) else 0.0
        if to_next is not None:
            extra['minutes_to_event'] = round(to_next, 1)
        if since is not None:
            extra['minutes_since_event'] = round(since, 1)
        j = bisect_right(snap_t, c) - 1
        if j >= 0:
            age = (c - snap_t[j]).total_seconds() / 60
            if age <= oc_age:
                m = snaps[j]['metrics'] or {}
                for key, name in (('pcr', 'oc_pcr'), ('atm_iv', 'oc_atm_iv'), ('iv_rank', 'oc_iv_rank')):
                    if m.get(key) is not None:
                        try:
                            extra[name] = float(m[key])
                        except (TypeError, ValueError):
                            pass
                if m.get('max_pain') is not None and bars[i]['close']:
                    try:
                        extra['oc_max_pain_gap_pct'] = round((float(bars[i]['close']) - float(m['max_pain'])) / float(bars[i]['close']) * 100, 4)
                    except (TypeError, ValueError, ZeroDivisionError):
                        pass
                extra['oc_age_min'] = round(age, 1)
        out.append({**row, **extra})
    return out
