"""Time controls (1.28.0, R13): no-trade windows, event windows and the daily square-off time.

Why it exists: intraday traders need predictable time rules (an Indian broker squares off intraday positions at a
fixed time; many desks avoid trading around high-impact events or the first minutes of a session). The signal stage
already skipped signals near events; risk now applies the same idea to every order, from any source.
Purpose: problems(db, scopes, instrument, now) → reasons for risk-adding orders inside a no-trade window, an event
window or after today's square-off; due_square_offs(db, now) → scopes whose square-off time has just come.
Must never: block an order that reduces a position (the caller passes only risk-adding orders); read an unreadable
calendar as "no events" (it refuses with EVENT_CHECK_UNAVAILABLE while the event block is on).
Dependencies: riskintel.settings, intel.workspace (calendar). Consumers: trading.risk.check, riskintel.monitor.
Architectural position: Stage 5.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo


def _local(now: datetime, zone: str | None) -> datetime:
    try:
        return now.astimezone(ZoneInfo(zone or 'UTC'))
    except Exception:  # noqa: BLE001 - an unknown zone is rejected at save; UTC if one slipped through
        return now


def _inside(now: datetime, w: dict) -> bool:
    loc = _local(now, w.get('zone'))
    if w.get('days') and loc.isoweekday() not in w['days']:
        return False
    s, e, t = time.fromisoformat(w['start']), time.fromisoformat(w['end']), loc.time()
    return s <= t < e if s <= e else (t >= s or t < e)


def _scope_hit(entry: dict, scopes: dict) -> bool:
    sc = entry.get('scope', 'FIRM')
    if sc == 'FIRM':
        return True
    want = scopes.get(sc)
    ids = {str(x) for x in want} if isinstance(want, (list, tuple, set)) else ({str(want)} if want else set())
    return str(entry.get('target_id')) in ids


def problems(db, scopes: dict, ins: dict, now: datetime) -> list[str]:
    from . import settings
    cfg = settings.get(db)
    out = []
    for w in cfg['no_trade_windows']:
        if _scope_hit(w, scopes) and _inside(now, w):
            out.append(f"NO_TRADE_WINDOW: {w.get('label') or 'no-trade window'} {w['start']}–{w['end']} {w.get('zone') or 'UTC'}")
    for sq in cfg['square_off']:
        if _scope_hit(sq, scopes):
            loc = _local(now, sq.get('zone'))
            if (not sq.get('days') or loc.isoweekday() in sq['days']) and loc.time() >= time.fromisoformat(sq['time']):
                out.append(f"SQUARE_OFF: after today's square-off time {sq['time']} {sq.get('zone') or 'UTC'} only closing orders go")
    ev = cfg['event_block']
    if ev.get('on'):
        before, after = int(ev.get('before_minutes') or 15), int(ev.get('after_minutes') or 15)
        try:
            with db.transaction():   # a savepoint: an unreadable calendar never aborts the order's transaction
                events = db.execute('SELECT * FROM intel_events WHERE at BETWEEN %s AND %s ORDER BY at',
                                    (now - timedelta(minutes=after), now + timedelta(minutes=before))).fetchall()
            want = {'HIGH'} if str(ev.get('importance') or 'HIGH').upper() == 'HIGH' else {'HIGH', 'MEDIUM'}
            near = [e for e in events if str(e.get('impact') or '').upper() in want
                    and (not e.get('currency') or e['currency'] in ('ALL', ins.get('base_currency'), ins.get('quote_currency')))]
        except Exception as exc:  # noqa: BLE001 - an unreadable calendar is unknown evidence, never "no events"
            return out + [f'EVENT_CHECK_UNAVAILABLE: the economic calendar could not be read ({type(exc).__name__})']
        if near:
            out.append('EVENT_WINDOW: ' + ', '.join(f"{e.get('currency') or ''} {e.get('title') or ''}".strip() for e in near)[:200])
    return out


def due_square_offs(db, now: datetime, last: datetime | None) -> list[dict]:
    """Square-off entries whose time fell between the previous tick and now (each fires once a day)."""
    from . import settings
    out = []
    for sq in settings.get(db)['square_off']:
        loc_now, loc_last = _local(now, sq.get('zone')), _local(last or now - timedelta(seconds=10), sq.get('zone'))
        if sq.get('days') and loc_now.isoweekday() not in sq['days']:
            continue
        mark = loc_now.replace(hour=int(sq['time'][:2]), minute=int(sq['time'][3:]), second=0, microsecond=0)
        if loc_last < mark <= loc_now:
            out.append(sq)
    return out
