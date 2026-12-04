"""Indian F&O expiry calendar (release 0.91.0): every listed expiry, from dated exchange rules and the holiday list.

Why it exists: Indian expiries are predefined by the exchanges and SEBI, not chosen by a trader: NIFTY weekly every Tuesday
(NSE), SENSEX weekly every Thursday (BSE), every other index monthly only; NSE monthlies on the last Tuesday, BSE monthlies on
the last Thursday; an expiry on a trading holiday moves to the previous trading day. A desk that picks "the current week"
must land on the exchange's date even in a holiday week, and must notice when the broker lists something else.
Purpose: expiries() (the calendar), resolve() (an expiry rule → one date, broker list first), check() (calendar vs the
broker's contract master).
Responsibilities: read WEEKLY_SERIES / WEEKLY_EXPIRY_DOW / MONTHLY_EXPIRY_DOW as of each date; holidays from the stored
exchange HOLIDAY events (Intelligence › Events › import holidays); say where a date came from.
Must never: invent a date when rules are missing (no weekday rule → no expiry), or let the calendar override the broker's
listed contract — the contract master wins, and a mismatch is reported.
Dependencies: fno.rules. Consumers: oc_api (/calendar, /expiries), fno.scheduler, fno.options_engine, the Options desk.
Architectural position: reference data for Stage 1 (derivatives), point-in-time.
"""
from __future__ import annotations

import calendar as cal
from datetime import date, datetime, timedelta, timezone

from . import rules

IST = timezone(timedelta(hours=5, minutes=30))
RULES = ('NEAREST', 'CURRENT_WEEK', 'NEXT_WEEK', 'CURRENT_MONTH', 'NEXT_MONTH')   # and MIN_DAYS:n, DATE:yyyy-mm-dd (1.2.0: one listed expiry chosen from the list)


# 0.97.0: national holidays on a fixed date that NSE and BSE close for every year (Republic Day, Maharashtra Day,
# Independence Day, Gandhi Jayanti, Christmas). The exchanges publish each year's list in December, so until it is imported
# a calendar date in the new year would ignore them (live: NIFTYNXT50 January 2027 resolved to Tue 26 Jan, the broker
# listed Mon 25 Jan). Holidays on moving dates (Holi, Diwali …) still come only from the imported list.
FIXED_HOLIDAYS = ((1, 26), (5, 1), (8, 15), (10, 2), (12, 25))


def holidays(db, exchange: str, start: date, end: date, fixed: bool = True) -> set[date]:
    """Imported exchange holidays, plus the fixed national ones (fixed=False: imported only, e.g. to know an import is due)."""
    rs = db.execute("""SELECT at FROM intel_events WHERE impact='HOLIDAY' AND currency=%s AND at BETWEEN %s AND %s""",
                    (exchange, datetime.combine(start - timedelta(days=1), datetime.min.time(), timezone.utc),
                     datetime.combine(end + timedelta(days=1), datetime.min.time(), timezone.utc))).fetchall()
    std = {date(y, m, d) for y in range(start.year, end.year + 1) for m, d in FIXED_HOLIDAYS} if fixed and exchange in ('NSE', 'BSE') else set()
    return {r['at'].astimezone(IST).date() for r in rs} | {d for d in std if start <= d <= end}


def _trading_back(d: date, hol: set[date]) -> date:
    while d.weekday() >= 5 or d in hol:
        d -= timedelta(days=1)
    return d


def _dow(db, ex: str, ul: str, field: str, on: date) -> int | None:
    r = rules.rule(db, ex, ul, field, on)
    return int(r['value']) if r else None


def expiries(db, underlying: str, start: date, weeks: int = 10, months: int = 3, hol: set[date] | None = None) -> list[dict]:
    """Scheduled expiries from `start` (inclusive): weekly (if the series is listed) for `weeks` weeks, monthly for `months`
    months, each moved back over holidays and weekends. kind MONTHLY wins when both fall on the same day."""
    ex = rules.exchange_of(underlying)
    end = start + timedelta(days=7 * weeks + 31 * (months + 1))
    hol = holidays(db, ex, start, end) if hol is None else hol
    out: dict[date, dict] = {}
    y, m = start.year, start.month
    for _ in range(months + 1):
        last = date(y, m, cal.monthrange(y, m)[1])
        dow = _dow(db, ex, underlying, 'MONTHLY_EXPIRY_DOW', last)
        if dow:
            d = last - timedelta(days=(last.isoweekday() - dow) % 7)
            e = _trading_back(d, hol)
            if e >= start:
                out[e] = {'expiry': e, 'kind': 'MONTHLY', 'scheduled': d, 'shifted': e != d}
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    d = start
    for _ in range(weeks + 1):
        series = rules.rule(db, ex, underlying, 'WEEKLY_SERIES', d)
        dow = _dow(db, ex, underlying, 'WEEKLY_EXPIRY_DOW', d)
        if series and series['value'] == '1' and dow:
            s = d + timedelta(days=(dow - d.isoweekday()) % 7)
            e = _trading_back(s, hol)
            if e >= start and e not in out and len([x for x in out.values() if x['kind'] == 'WEEKLY']) < weeks:
                out[e] = {'expiry': e, 'kind': 'WEEKLY', 'scheduled': s, 'shifted': e != s}
        d += timedelta(days=7)
    return [out[k] for k in sorted(out)]


def listed(db, underlying: str, today: date) -> list[date]:
    return [r['expiry'] for r in db.execute("""SELECT DISTINCT expiry FROM fno_contracts WHERE underlying=%s AND expiry >= %s
                                               AND instrument_type IN ('CE','PE') ORDER BY expiry""", (underlying, today)).fetchall()]


def resolve(db, underlying: str, rule: str, today: date) -> dict:
    """One expiry for a rule. The broker's listed expiries first (they are the tradable contracts); the calendar when nothing
    is synced, said so in `source`."""
    lst = listed(db, underlying, today)
    calx = expiries(db, underlying, today)
    if lst:
        pool, source = [{'expiry': e, 'kind': next((c['kind'] for c in calx if c['expiry'] == e), 'LISTED')} for e in lst], 'contract master'
    else:
        pool, source = calx, 'exchange calendar (no contracts synced)'
    if not pool:
        return {'expiry': None, 'source': source, 'reason': f'No {underlying} expiry is known: sync contracts or add weekday rules.'}
    wk = [p for p in pool if p['kind'] == 'WEEKLY']
    mo = [p for p in pool if p['kind'] != 'WEEKLY'] if lst else [p for p in pool if p['kind'] == 'MONTHLY']
    pick = None
    if rule == 'NEAREST':
        pick = pool[0]
    elif rule == 'CURRENT_WEEK':
        pick = (wk or pool)[0]
    elif rule == 'NEXT_WEEK':
        # 1.1.0: an index with no weekly (monthly only) has no "next week" contract: the first expiry at least 7 days away,
        # not the second monthly — the live desk read NIFTYNXT50's January monthly (no trades) for a "next week" rule
        pick = (wk[1:2] or pool[1:2] or [None])[0] if wk else next((p for p in pool if (p['expiry'] - today).days >= 7), None)
    elif rule == 'CURRENT_MONTH':
        pick = (mo or [None])[0]
    elif rule == 'NEXT_MONTH':
        pick = (mo[1:2] or [None])[0]
    elif rule.startswith('MIN_DAYS:'):
        n = int(rule.split(':', 1)[1])
        pick = next((p for p in pool if (p['expiry'] - today).days >= n), None)
    elif rule.startswith('DATE:'):   # 1.2.0: the operator picked this exact expiry from the dropdown (exchange dates are fixed)
        d = date.fromisoformat(rule.split(':', 1)[1])
        pick = next((p for p in pool if p['expiry'] == d), None)
        if not pick:
            why = (f'{underlying} {d} has expired — choose a current expiry.' if d < today
                   else f'{d} is not a listed {underlying} expiry ({source}) — choose one from the list.')
            return {'expiry': None, 'source': source, 'reason': why}
    if not pick:
        return {'expiry': None, 'source': source, 'reason': f'No {underlying} expiry matches {rule}.'}
    return {'expiry': pick['expiry'], 'kind': pick['kind'], 'source': source, 'days': (pick['expiry'] - today).days}


def check(db, underlying: str, today: date) -> dict:
    """The calendar against the broker's list for the next weeks: matched, only in the calendar, only at the broker."""
    lst = set(listed(db, underlying, today))
    horizon = max(lst) if lst else today + timedelta(days=70)
    calx = [c for c in expiries(db, underlying, today) if c['expiry'] <= horizon]
    cset = {c['expiry'] for c in calx}
    near = {e for e in lst if e <= today + timedelta(days=70)}
    only_cal, only_broker = sorted(cset - lst) if lst else [], sorted(near - cset) if lst else []
    status = 'NOT_SYNCED' if not lst else 'OK' if not only_cal and not only_broker else 'MISMATCH'
    return {'underlying': underlying, 'status': status, 'calendar': calx, 'listed': sorted(lst), 'only_calendar': only_cal,
            'only_broker': only_broker,
            'note': {'OK': 'The broker lists exactly the exchange calendar.', 'NOT_SYNCED': 'Sync contracts to compare with the broker.',
                     'MISMATCH': 'The broker and the calendar differ: the broker list is used for trading; check holidays and rules.'}[status]}
