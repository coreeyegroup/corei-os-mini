"""Options intelligence features, point in time (release 1.0.0).

Why it exists: a forecast is only as honest as its inputs. Every input the regime engine and the forecast use is computed
here, once, from stored option-chain reads up to the read being judged. The same function runs live and when signals are
replayed or labelled, so a past signal can be recomputed exactly.
Purpose: `compute(snap, hist)` → named features (price, positioning, volatility, gamma, calendar) with the reads they
used and the ones that could not be computed (`missing`), never a silent zero.
Responsibilities: windows by the reads' own times (market event time), intraday realised volatility, trend slope,
changes of ATM IV, PCR and the OI walls over the window, distances in σ units, calendar position in the session.
Must never: read the machine clock or the database, look at a read later than `snap`, or invent a value it lacks.
Dependencies: fno.option_math (IST, year fraction).
Consumers: fno.regime, fno.forecast, fno.signals (stored with each signal), oc_api /intel.
Architectural position: pure domain logic.
"""
from __future__ import annotations

import math
from datetime import datetime, time, timedelta

from . import option_math as om

# 1.1.0: intraday moves are measured in trading time. An annual vol spread over calendar minutes (525,600) understates a
# session hour's σ by √(525,600 / 94,500) ≈ 2.36×, and realised vol annualised over calendar minutes overstates it by the
# same factor — the live 1.0.0 desk showed NIFTY realised 47.6% against an implied 14.9% for that reason.
TRADING_MIN_PER_YEAR = 252 * 375
RV_STEP_MIN = 5   # realised vol from returns ≥ 5 min apart: 30-second index reads carry bid/ask noise of the constituents
SESSION_OPEN, SESSION_CLOSE = time(9, 15), time(15, 30)


def _f(v) -> float | None:
    try:
        x = None if v is None else float(v)
        return x if x is not None and math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _at(hist: list[dict], when: datetime) -> dict | None:
    """The newest read at or before `when` (hist oldest first)."""
    best = None
    for h in hist:
        if h['taken_at'] <= when:
            best = h
        else:
            break
    return best


def _m(h: dict | None, k: str) -> float | None:
    return None if h is None else _f((h.get('metrics') or {}).get(k))


def compute(snap: dict, hist: list[dict], ev: dict | None = None) -> dict:
    """Features of `snap` from the same-day reads of its expiry (`hist`, oldest first, metrics only; later reads are ignored)
    and, from 1.1.0, the events calendar's view at the read time (`ev`, fno.events.near; None: the calendar was not read)."""
    t0: datetime = snap['taken_at']
    day = t0.astimezone(om.IST).date()
    hist = [h for h in hist if h['taken_at'] <= t0 and h['taken_at'].astimezone(om.IST).date() == day and _f(h.get('spot'))]
    m = (snap.get('intel') or {}).get('metrics') or {}
    lv = (snap.get('intel') or {}).get('levels') or {}
    spot = _f(snap.get('spot')) or _f(m.get('spot'))
    f: dict = {'spot': spot, 'reads': len(hist)}
    missing: list[str] = []
    atm_iv = _f(m.get('atm_iv'))
    f['atm_iv'] = atm_iv
    vol = (atm_iv or 0) / 100
    # σ of the index over 60 min from the ATM IV: the unit every distance is measured in
    sig60 = spot * vol * math.sqrt(60 / TRADING_MIN_PER_YEAR) if spot and vol else None
    f['sigma_60'] = None if sig60 is None else round(sig60, 2)
    # price: returns over 15 / 30 / 60 min in σ(60) units, least-squares slope, intraday realised vol
    for w in (15, 30, 60):
        h = _at(hist, t0 - timedelta(minutes=w))
        if h is None or h['taken_at'] < t0 - timedelta(minutes=w * 2) or not spot:
            f[f'ret_{w}'] = f[f'ret_{w}_sigma'] = None
            missing.append(f'ret_{w}: no read {w} min earlier today')
            continue
        r = (spot - float(h['spot'])) / float(h['spot']) * 100
        f[f'ret_{w}'] = round(r, 4)
        f[f'ret_{w}_sigma'] = round((spot - float(h['spot'])) / sig60, 3) if sig60 else None
    pts = [((h['taken_at'] - t0).total_seconds() / 60, math.log(float(h['spot']))) for h in hist if h['taken_at'] >= t0 - timedelta(minutes=90)]
    if len(pts) >= 4:
        mx, my = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
        den = sum((p[0] - mx) ** 2 for p in pts)
        slope = sum((p[0] - mx) * (p[1] - my) for p in pts) / den if den else 0.0
        f['slope_pct_h'] = round(slope * 60 * 100, 4)
        res = [p[1] - (my + slope * (p[0] - mx)) for p in pts]
        tot = sum((p[1] - my) ** 2 for p in pts)
        f['trend_r2'] = round(1 - sum(e * e for e in res) / tot, 3) if tot else 0.0
    else:
        f['slope_pct_h'] = f['trend_r2'] = None
        missing.append('slope: fewer than 4 reads in 90 min')
    grid = []   # reads at least RV_STEP_MIN apart
    for h in hist:
        if not grid or (h['taken_at'] - grid[-1]['taken_at']).total_seconds() >= RV_STEP_MIN * 60:
            grid.append(h)
    rets, mins = [], 0.0
    for a, b in zip(grid, grid[1:]):
        dt = (b['taken_at'] - a['taken_at']).total_seconds() / 60
        if 0 < dt <= 30:
            rets.append(math.log(float(b['spot']) / float(a['spot'])))
            mins += dt
    if len(rets) >= 5 and mins:   # demeaned: a steady trend is drift, not volatility (the trend is measured by the slope)
        mr = sum(rets) / len(rets)
        f['rv_intraday'] = round(100 * math.sqrt(sum((r - mr) ** 2 for r in rets) / (len(rets) - 1) * len(rets) / (mins / TRADING_MIN_PER_YEAR)), 2)
    else:
        f['rv_intraday'] = None
        missing.append(f'rv_intraday: fewer than 6 reads {RV_STEP_MIN} min apart today')
    f['iv_vs_rv'] = None if f['rv_intraday'] is None or atm_iv is None else round(atm_iv - f['rv_intraday'], 2)
    # volatility and positioning changes over 30 min
    h30 = _at(hist, t0 - timedelta(minutes=30))
    h30 = h30 if h30 is not None and h30['taken_at'] >= t0 - timedelta(minutes=60) else None
    iv30, pcr30 = _m(h30, 'atm_iv'), _m(h30, 'pcr_near')
    pcr = _f(m.get('pcr_near'))
    f['iv_chg_30'] = None if iv30 is None or atm_iv is None else round(atm_iv - iv30, 3)
    f['pcr_near'] = pcr
    f['pcr_chg_30'] = None if pcr30 is None or pcr is None else round(pcr - pcr30, 4)
    if h30 is None:
        missing.append('changes over 30 min: no read 30–60 min earlier today')
    cw, pw = _f(lv.get('call_wall')), _f(lv.get('put_wall'))
    f['call_wall'], f['put_wall'] = cw, pw
    for k, now_v in (('call_wall', cw), ('put_wall', pw)):
        was = _m(_at(hist, t0 - timedelta(minutes=60)), k)
        f[f'{k}_shift'] = None if was is None or now_v is None else now_v - was
    f['to_call_wall_sigma'] = round((cw - spot) / sig60, 3) if cw and spot and sig60 else None
    f['to_put_wall_sigma'] = round((spot - pw) / sig60, 3) if pw and spot and sig60 else None
    if cw and pw and spot and cw > pw:
        f['wall_room'] = round(((cw - spot) - (spot - pw)) / (cw - pw), 3)   # +1: all room is above (bullish), −1: all below
    else:
        f['wall_room'] = None
    flip, mp = _f(lv.get('gamma_flip')), _f(m.get('max_pain'))
    f['to_flip_sigma'] = round((spot - flip) / sig60, 3) if flip and spot and sig60 else None
    f['to_max_pain_sigma'] = round((mp - spot) / sig60, 3) if mp and spot and sig60 else None
    f['gamma_regime'] = m.get('gamma_regime')
    f['pin'] = _f(lv.get('pin'))
    for k in ('iv_rank', 'skew_rr25', 'vrp', 'score', 'quality', 'vix', 'basis'):
        f['oc_score' if k == 'score' else k] = _f(m.get(k))
    comps = {c['key']: c['value'] for c in (snap.get('intel') or {}).get('components') or []}
    f['buildup'] = _f(comps.get('buildup'))
    f['participants'] = _f(comps.get('participants'))
    # calendar: position in the session and to expiry, by the read's own time
    ti = t0.astimezone(om.IST)
    close = datetime.combine(ti.date(), SESSION_CLOSE, om.IST)
    opn = datetime.combine(ti.date(), SESSION_OPEN, om.IST)
    f['min_to_close'] = round(max(0.0, (close - ti).total_seconds() / 60), 1)
    f['min_from_open'] = round(max(0.0, (ti - opn).total_seconds() / 60), 1)
    f['days_to_expiry'] = (snap['expiry'] - ti.date()).days
    f['expiry_day'] = f['days_to_expiry'] == 0
    f['hours_to_expiry'] = round(om.year_fraction(t0, snap['expiry']) * 365 * 24, 2)
    if ev is None:
        f['event'] = f['event_minutes'] = f['event_in_horizon'] = None
        missing.append('event: the events calendar was not read')
    else:
        nx = ev.get('next')
        f['event'] = None if not nx else f"{nx['name']} ({nx['impact'].lower()})"
        f['event_impact'] = None if not nx else nx['impact']
        f['event_minutes'] = None if not nx else nx['minutes']
        f['event_in_horizon'] = ev.get('in_horizon', False)
        f['events_today'] = len(ev.get('today') or [])
        f['high_event_today'] = ev.get('high_today', False)
    return {'features': f, 'missing': missing, 'as_of': t0}
