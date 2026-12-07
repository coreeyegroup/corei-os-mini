"""Reference data service (S-3.1, release 1.10.0): contracts as they were, closed days per market, corporate actions.

Why it exists: research and post-trade must read the world as it was. A contract size, tick or lot that changed last
month silently re-prices every older backtest; an exchange holiday the platform does not know lets an order through
on a closed day; a split not applied makes every price before it wrong by its ratio. One module answers these
questions for every market (FX, crypto, Indian and other exchanges), so each consumer stops keeping its own copy.
Purpose:
  * instrument_as_of / instrument_versions — the contract in force at a time (versions kept by a database trigger on
    every change to cfg_instruments);
  * holidays / is_open — closed days per market (ref_holidays plus the F&O exchange calendar's HOLIDAY events), used by
    the pre-trade check and the calendars;
  * price_factor / quantity_factor — the back-adjustment for splits, bonus issues and consolidations before an
    ex-date (dividends are recorded, not price-adjusted);
  * markets — every market COREI knows with its session and time zone.
Must never: guess a version before the first one (returns None), edit a past version, or use binary float.
Dependencies: PostgreSQL (ref_* tables), md.markets (sessions), fno.calendar (F&O holidays).
Consumers: trading.risk (market closed), trading.backtest (as-of contracts, adjusted bars), the Reference API.
Architectural position: trading domain, read-mostly reference layer below risk, research and post-trade.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from ..md import markets as md_markets


def instrument_as_of(db, instrument_id, at: datetime) -> dict | None:
    row = db.execute('SELECT spec FROM ref_instrument_versions WHERE instrument_id=%s AND valid_from <= %s AND (valid_to IS NULL OR valid_to > %s) '
                     'ORDER BY valid_from DESC LIMIT 1', (str(instrument_id), at, at)).fetchone()
    return dict(row['spec']) if row else None


def instrument_versions(db, instrument_id) -> list[dict]:
    rows = db.execute('SELECT valid_from, valid_to, spec FROM ref_instrument_versions WHERE instrument_id=%s ORDER BY valid_from',
                      (str(instrument_id),)).fetchall()
    return [{'valid_from': r['valid_from'], 'valid_to': r['valid_to'], 'spec': r['spec']} for r in rows]


def holidays(db, market: str | None, start: date, end: date) -> frozenset[date]:
    """Closed days of a market between two dates: ref_holidays, and for Indian exchanges also the F&O calendar's
    imported HOLIDAY events and fixed national holidays."""
    if not market:
        return frozenset()
    days = {r['day'] for r in db.execute('SELECT day FROM ref_holidays WHERE market=%s AND day BETWEEN %s AND %s', (market, start, end)).fetchall()}
    exchange = 'BSE' if market.startswith('BSE') else 'NSE' if market.startswith('NSE') else None
    if exchange:
        try:
            from ..fno import calendar
            days |= set(calendar.holidays(db, exchange, start, end))
        except Exception:  # noqa: BLE001 - the F&O calendar adds days; ref_holidays alone still applies
            pass
    return frozenset(days)


def is_open(db, market: str | None, t: datetime, instrument_id=None) -> bool:
    """The market's session and holidays; and (1.26.0, CR-21) the instrument's own trading hours when it has them."""
    if instrument_id is not None and not instrument_hours_open(db, instrument_id, t):
        return False
    if not market:
        return True
    from zoneinfo import ZoneInfo
    local = t.astimezone(ZoneInfo(md_markets.MARKETS[market].zone)).date() if market in md_markets.MARKETS else t.date()
    return md_markets.is_open(market, t, holidays(db, market, local, local))


def hours_open(hours: dict | None, t: datetime) -> bool:
    """True when t falls in one of the windows (no hours set: open). A window closing before it opens runs past midnight."""
    if not hours or not hours.get('windows'):
        return True
    from datetime import time as _time
    from zoneinfo import ZoneInfo
    if hours.get('offset_minutes') is not None:   # 1.27.0 (G-MD-04): broker server time (fixed offset at the push)
        from datetime import timedelta, timezone as _tz
        local = t.astimezone(_tz(timedelta(minutes=int(hours['offset_minutes']))))
    else:
        local = t.astimezone(ZoneInfo(hours.get('zone') or 'UTC'))
    now, day = local.time(), local.isoweekday()
    for w in hours['windows']:
        o, c = _time.fromisoformat(w['open']), _time.fromisoformat(w['close'])
        days = w.get('days') or [1, 2, 3, 4, 5, 6, 7]
        if o <= c and day in days and o <= now < c:
            return True
        if o > c and ((day in days and now >= o) or ((day - 2) % 7 + 1 in days and now < c)):
            return True
    return False


def instrument_hours_open(db, instrument_id, t: datetime) -> bool:
    row = db.execute('SELECT trading_hours FROM cfg_instruments WHERE id=%s', (str(instrument_id),)).fetchone()
    return hours_open((row or {}).get('trading_hours'), t)


def _ratio_rows(db, instrument_id, before: date):
    return db.execute("SELECT ratio_new, ratio_old FROM ref_corporate_actions WHERE instrument_id=%s AND kind IN ('SPLIT','BONUS','CONSOLIDATION') "
                      'AND ex_date > %s', (str(instrument_id), before)).fetchall()


def price_factor(db, instrument_id, on: date) -> Decimal:
    """Multiply a price observed on `on` by this to compare it with today's prices (a 2-for-1 split → 0.5 before it)."""
    f = Decimal(1)
    for r in _ratio_rows(db, instrument_id, on):
        f = f * Decimal(r['ratio_old']) / Decimal(r['ratio_new'])
    return f


def quantity_factor(db, instrument_id, on: date) -> Decimal:
    """Multiply a quantity held on `on` by this for today's terms (a 2-for-1 split → 2 before it)."""
    f = Decimal(1)
    for r in _ratio_rows(db, instrument_id, on):
        f = f * Decimal(r['ratio_new']) / Decimal(r['ratio_old'])
    return f


def markets() -> list[dict]:
    out = []
    for code, m in md_markets.MARKETS.items():
        out.append({'code': code, 'name': m.name, 'time_zone': m.zone, 'open': m.open.isoformat() if m.open else None,
                    'close': m.close.isoformat() if m.close else None, 'days': list(m.days), 'currency': m.currency, 'note': m.note})
    return out
