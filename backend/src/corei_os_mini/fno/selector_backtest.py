"""Contract selector backtest and report card on the stored option-chain reads — release 0.96.0.

Why it exists: the selector (0.93) ranks calls and puts and sets entry, stop and target on the premium. Before trusting
it, the operator must see how those exact rules would have done on the reads COREI already stored, and how the
selections actually recorded turned out.
Purpose: `backtest(db, underlying, s, since, until)` replays the selector on every stored read of the nearest listed
expiry, one position at a time: enter at the chosen entry when the decision is PLAN, then walk the later reads of that
contract and exit at the stop, the target, the horizon, the desk's time exit or the end of the IST day — whichever comes
first; `report(db, underlying, since)` applies the same exit walk to the selections recorded in oc_plans.
Rules of the walk (no look-ahead): a read decides only from itself and the reads before it; the exit is checked from the
next read on, against that read's mid premium; when a read's mid crosses the stop it exits at the stop and at the target
it exits at the target (a fill at the level, not better); if both are crossed between two reads the stop is assumed.
Must never: use the machine clock (every time comes from the reads), read a future read to decide, present a model or
sample result as a forecast, or use binary float for a rupee figure it returns (R multiples are ratios; rupees are
decimals).
Dependencies: fno.selector, fno.options_engine (Settings), fno.option_math (IST), fno.rules.contract_spec.
Consumers: oc_api (/api/oc/selector/backtest, /api/oc/selector/report), the Options desk's step 9 window.
Architectural position: research over stored reads; nothing is placed or stored.
"""
from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta
from decimal import Decimal

from . import option_math as om
from . import rules, selector

MAX_READS = 4000


def _reads(db, underlying: str, since: datetime, until: datetime) -> list[dict]:
    """The nearest expiry's reads (with rows) between since and until, oldest first: at each moment only the nearest
    expiry that was read then counts, as the desk's NEAREST rule would have chosen."""
    rs = db.execute("""SELECT DISTINCT ON (taken_at) id, underlying, expiry, taken_at, spot, forward, rows, intel FROM oc_snapshots
                       WHERE underlying=%s AND taken_at >= %s AND taken_at <= %s AND jsonb_array_length(rows) > 0 AND expiry >= (taken_at AT TIME ZONE 'Asia/Kolkata')::date
                       ORDER BY taken_at, expiry LIMIT %s""", (underlying, since, until, MAX_READS)).fetchall()
    return [dict(r) for r in rs]


def _mid(snap: dict, strike: str, kind: str) -> float | None:
    for x in snap.get('rows') or []:
        if selector._k(float(x['strike'])) == strike:
            s = x.get(kind.lower()) or {}
            return selector._mid(s)
    return None


def _ist(t: datetime) -> datetime:
    return t.astimezone(om.IST)


def _walk(reads: list[dict], i0: int, c: dict, s, horizon_min: int) -> dict:
    """Exit of one position entered at reads[i0], walking reads[i0+1:]."""
    entry, stop, target = Decimal(c['entry']), Decimal(c['stop']), Decimal(c['target'])
    short = c.get('side') == 'SELL'   # 0.97.0: a sold leg stops out when the premium rises to the stop, and wins when it falls to the target
    t0 = reads[i0]['taken_at']
    day = _ist(t0).date()
    hh, mm = (int(x) for x in str(s.time_exit).split(':')[:2])
    last = None
    for j in range(i0 + 1, len(reads)):
        r = reads[j]
        if r['expiry'] != reads[i0]['expiry'] or _ist(r['taken_at']).date() != day:
            break
        p = _mid(r, c['strike'], c['kind'])
        if p is None:
            continue
        last = (r, Decimal(str(round(p, 2))))
        if (last[1] >= stop) if short else (last[1] <= stop):
            return {'exit': str(stop), 'exit_at': r['taken_at'], 'why': 'STOP'}
        if (last[1] <= target) if short else (last[1] >= target):
            return {'exit': str(target), 'exit_at': r['taken_at'], 'why': 'TARGET'}
        if r['taken_at'] - t0 >= timedelta(minutes=horizon_min):
            return {'exit': str(last[1]), 'exit_at': r['taken_at'], 'why': 'HORIZON'}
        if _ist(r['taken_at']).time() >= dtime(hh, mm):
            return {'exit': str(last[1]), 'exit_at': r['taken_at'], 'why': 'TIME_EXIT'}
    if last is None:
        return {'exit': None, 'exit_at': None, 'why': 'NO_LATER_READ'}
    return {'exit': str(last[1]), 'exit_at': last[0]['taken_at'], 'why': 'DAY_END'}


def _summary(trades: list[dict]) -> dict:
    done = [t for t in trades if t.get('r') is not None]
    wins = [t for t in done if t['r'] > 0]
    rs = [t['r'] for t in done]
    eq, peak, dd = 0.0, 0.0, 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    pnl = sum((Decimal(t['pnl']) for t in done if t.get('pnl') is not None), Decimal(0))
    return {'trades': len(done), 'open_or_unpriced': len(trades) - len(done), 'wins': len(wins), 'win_rate': round(len(wins) / len(done) * 100, 1) if done else None,
            'avg_r': round(sum(rs) / len(rs), 2) if rs else None, 'total_r': round(sum(rs), 2), 'max_drawdown_r': round(dd, 2), 'pnl': str(pnl),
            'by_exit': {k: sum(1 for t in done if t['why'] == k) for k in ('TARGET', 'STOP', 'HORIZON', 'TIME_EXIT', 'DAY_END')},
            'by_side': {k: sum(1 for t in done if t['kind'] == k) for k in ('CE', 'PE')}}


def _trade(c: dict, ex: dict, lot: Decimal, at: datetime, read_id) -> dict:
    entry, stop = Decimal(c['entry']), Decimal(c['stop'])
    short = c.get('side') == 'SELL'
    risk = (stop - entry) if short else (entry - stop)
    out = {'at': at, 'side': c.get('side') or 'BUY', 'snapshot_id': str(read_id), 'contract': c.get('contract') or f"{c['strike']} {c['kind']}", 'strike': c['strike'], 'kind': c['kind'],
           'entry': c['entry'], 'stop': c['stop'], 'target': c['target'], 'lots': c.get('lots') or 1, **ex}
    if ex['exit'] is None or risk <= 0:
        return {**out, 'r': None, 'pnl': None}
    move = (entry - Decimal(ex['exit'])) if short else (Decimal(ex['exit']) - entry)
    return {**out, 'r': round(float(move / risk), 2), 'pnl': str(move * lot * int(c.get('lots') or 1))}


def backtest(db, underlying: str, s, since: datetime, until: datetime, engine_score: float | None = None) -> dict:
    """Replay the selector on the stored reads, one position at a time (see the module notes)."""
    reads = _reads(db, underlying, since, until)
    sel = s.selector
    trades, decisions, i = [], {'PLAN': 0, 'HOLD': 0, 'WAIT': 0}, 0
    specs: dict[date, dict] = {}
    while i < len(reads):
        r = reads[i]
        spec = specs.get(r['expiry']) or specs.setdefault(r['expiry'], rules.contract_spec(db, underlying, r['expiry'], _ist(r['taken_at']).date()))
        day = _ist(r['taken_at']).date()
        past = [x for x in reads[max(0, i - sel.lookback_reads):i] if x['expiry'] == r['expiry'] and _ist(x['taken_at']).date() == day]
        out = selector.select(r, past, spec, s, r['taken_at'], engine_score)
        decisions[out['decision']] = decisions.get(out['decision'], 0) + 1
        if out['decision'] != 'PLAN' or not out.get('chosen'):
            i += 1
            continue
        ex = _walk(reads, i, out['chosen'], s, sel.hold_minutes)
        trades.append(_trade(out['chosen'], ex, Decimal(str(spec.get('lot_size') or 0)), r['taken_at'], r['id']))
        if ex['exit_at'] is None:
            break
        while i < len(reads) and reads[i]['taken_at'] <= ex['exit_at']:   # one position at a time: the next entry is after the exit
            i += 1
    return {'underlying': underlying, 'since': since, 'until': until, 'reads': len(reads), 'capped': len(reads) >= MAX_READS,
            'decisions': decisions, 'summary': _summary(trades), 'trades': trades[-200:],
            'notes': [n for n in ('Direction from the option chain only: the desk engine score is not stored per read.' if s.direction_from != 'OC' else None,
                                  'Exits are checked on the stored reads only (every 30–60 s), at the level crossed; slippage and charges are not included.') if n]}


def report(db, underlying: str, since: datetime, s) -> dict:
    """How the recorded selections did: each recorded SELECT plan walked through the reads after it."""
    plans = db.execute("""SELECT id, taken_at, expiry, plan FROM oc_plans WHERE underlying=%s AND taken_at >= %s AND plan->>'kind_of_plan'='SELECT'
                          AND plan->'chosen' IS NOT NULL AND plan->'chosen' <> 'null'::jsonb ORDER BY taken_at LIMIT 500""", (underlying, since)).fetchall()
    trades = []
    for p in plans:
        c = p['plan']['chosen']
        if not c.get('entry'):
            continue
        reads = db.execute("""SELECT id, expiry, taken_at, rows FROM oc_snapshots WHERE underlying=%s AND expiry=%s AND taken_at >= %s
                              AND jsonb_array_length(rows) > 0 ORDER BY taken_at LIMIT 800""", (underlying, p['expiry'], p['taken_at'])).fetchall()
        reads = [dict(r) for r in reads]
        if not reads:
            continue
        ex = _walk(reads, 0, c, s, int((p['plan'].get('settings_hold') or s.selector.hold_minutes)))
        t = _trade(c, ex, Decimal(str(p['plan'].get('lot_size') or 0)), p['taken_at'], reads[0]['id'])
        trades.append({**t, 'plan_id': str(p['id']), 'decision': p['plan'].get('decision')})
    return {'underlying': underlying, 'since': since, 'recorded': len(plans), 'summary': _summary(trades), 'trades': trades[-200:]}
