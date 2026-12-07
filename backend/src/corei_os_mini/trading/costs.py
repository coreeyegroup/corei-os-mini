"""The cost engine (S-3.2, release 1.10.0): what a fill and a held position cost, from the schedule in force that day.

Why it exists: a strategy that is profitable before costs can lose after them, and costs differ by broker, product and
date (commission schedules change, taxes change by budget, swap rates change weekly). Before this module each place
kept its own idea of cost: the backtest a flat commission, paper accounts their own settings, Indian options their
statutory table, and live orders none. One engine now answers for every market, from versioned schedules, so the
backtest, paper, the live pre-trade estimate and post-trade attribution agree.
Purpose:
  * schedule_for — the most specific schedule in force on a day: instrument > asset class on the connection >
    connection > asset class (ref_fee_schedules, valid_from / valid_to);
  * fill_cost — every cost line of one fill: commission (per lot, bps of value, minimum), exchange and regulatory fees,
    stamp duty on buys, tax on charges; Indian options on NSE/BSE use the statutory table (fno.costs) instead;
  * holding_cost — overnight swap per rollover (FX/CFD: 17:00 New York, the triple day counting three nights), crypto
    funding per 8 hours, borrowing per day.
Must never: use binary float, invent a schedule (no schedule → zero cost with basis 'NONE', said so), or apply a
schedule outside its validity.
Dependencies: PostgreSQL (ref_fee_schedules, cfg_accounts, cfg_instruments), fno.costs.
Consumers: trading.risk (estimate recorded with every check), trading.backtest (cost model SCHEDULE), the Reference API.
Architectural position: trading domain, pure arithmetic over reference data; no orders, no clock.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

P = Decimal('0.01')
BPS = Decimal(10000)
NY = ZoneInfo('America/New_York')


def _q(x: Decimal) -> Decimal:
    return x.quantize(P, rounding=ROUND_HALF_UP)


def schedule_for(db, account_id, instrument_id, on: date) -> dict | None:
    row = db.execute("""SELECT s.* FROM ref_fee_schedules s, cfg_accounts a, cfg_instruments i
                        WHERE a.id=%s AND i.id=%s AND s.valid_from <= %s AND (s.valid_to IS NULL OR s.valid_to >= %s)
                          AND (s.connection_id IS NULL OR s.connection_id = a.connection_id)
                          AND (s.instrument_id IS NULL OR s.instrument_id = i.id)
                          AND (s.asset_class IS NULL OR s.asset_class = i.asset_class)
                        ORDER BY (s.instrument_id IS NOT NULL) DESC, (s.asset_class IS NOT NULL AND s.connection_id IS NOT NULL) DESC,
                                 (s.connection_id IS NOT NULL) DESC, (s.asset_class IS NOT NULL) DESC, s.valid_from DESC LIMIT 1""",
                     (str(account_id), str(instrument_id), on, on)).fetchone()
    return dict(row) if row else None


def fill_cost(db, account_id, instrument_id, side: str, qty: Decimal, price: Decimal, on: date) -> dict:
    """Every cost line of one fill, in the schedule's currency (or INR for Indian options)."""
    ins = db.execute('SELECT symbol, asset_class, contract_size, market FROM cfg_instruments WHERE id=%s', (str(instrument_id),)).fetchone() or {}
    qty, price = abs(Decimal(qty)), Decimal(price)
    value = qty * price * (Decimal(ins.get('contract_size') or 1))
    market = str(ins.get('market') or '')
    if ins.get('asset_class') == 'OPTION' and market.split('_')[0] in ('NSE', 'BSE'):
        from ..fno import costs as fno_costs
        premium = value
        # 1.26.0 (CR-37): one fee source — statutory charges from the dated table (fno.costs), the broker's brokerage
        # from the account's fee schedule when one is in force (else the table's default per executed order).
        s = schedule_for(db, account_id, instrument_id, on)
        brokerage = (max(qty * Decimal(s['commission_per_lot']) + value * Decimal(s['commission_bps']) / BPS, Decimal(s['min_commission']))
                     if s else Decimal('20'))
        out = fno_costs.charges(premium if side == 'BUY' else Decimal(0), premium if side == 'SELL' else Decimal(0), 1, market.split('_')[0],
                                str(ins.get('symbol') or ''), on, brokerage)
        lines = {k: Decimal(out[k]) for k in ('stt', 'exchange', 'ipft', 'sebi', 'stamp', 'brokerage', 'gst')}
        return {'basis': 'INDIA_OPTIONS_STATUTORY', 'schedule_id': str(s['id']) if s else None, 'brokerage_from': 'SCHEDULE' if s else 'DEFAULT',
                'currency': 'INR', 'lines': lines, 'total': _q(Decimal(out.get('total', 0)))}
    s = schedule_for(db, account_id, instrument_id, on)
    if not s:
        return {'basis': 'NONE', 'schedule_id': None, 'currency': None, 'lines': {}, 'total': Decimal('0.00')}
    commission = max(qty * Decimal(s['commission_per_lot']) + value * Decimal(s['commission_bps']) / BPS, Decimal(s['min_commission']))
    lines = {'commission': _q(commission),
             'exchange_fee': _q(value * Decimal(s['exchange_fee_bps']) / BPS),
             'regulatory_fee': _q(value * Decimal(s['regulatory_fee_bps']) / BPS),
             'stamp_duty': _q(value * Decimal(s['stamp_bps_buy']) / BPS) if side == 'BUY' else Decimal('0.00')}
    tax = _q((lines['commission'] + lines['exchange_fee'] + lines['regulatory_fee']) * Decimal(s['tax_on_charges_pct']) / 100)
    if tax:
        lines['tax_on_charges'] = tax
    lines = {k: v for k, v in lines.items() if v or k == 'commission'}
    return {'basis': 'SCHEDULE', 'schedule_id': str(s['id']), 'schedule': s['name'], 'currency': s['currency'], 'lines': lines,
            'total': _q(sum(lines.values(), Decimal(0))), 'spread_markup_ticks': Decimal(s['spread_markup_ticks'])}


def _rollovers(start: datetime, end: datetime, triple: int | None) -> int:
    """Nights charged between two instants: each 17:00 New York rollover crossed on a weekday counts one night, the
    triple day three (the weekend's nights are charged on it)."""
    nights = 0
    day = start.astimezone(NY).date()
    while True:
        roll = datetime(day.year, day.month, day.day, 17, 0, tzinfo=NY)
        if roll > end:
            break
        if roll > start and roll.isoweekday() <= 5:
            nights += 3 if triple and roll.isoweekday() == triple else 1
        day += timedelta(days=1)
    return nights


def holding_cost(schedule: dict | None, side: str, qty: Decimal, start: datetime, end: datetime, value: Decimal | None = None) -> Decimal:
    """Cost (negative) or credit (positive) of holding a position from start to end: swap per lot per night (FX/CFD),
    funding per 8 hours and borrowing per day as bps of value (crypto, short stock)."""
    if not schedule or end <= start:
        return Decimal('0.00')
    qty = abs(Decimal(qty))
    swap = Decimal(schedule['swap_long_per_lot'] if side == 'BUY' else schedule['swap_short_per_lot'])
    total = swap * qty * _rollovers(start, end, schedule.get('triple_swap_weekday'))
    if value is not None:
        hours = Decimal(int((end - start).total_seconds() // 3600))
        total -= abs(value) * Decimal(schedule['funding_bps_8h']) / BPS * (hours / 8)
        if side == 'SELL':
            total -= abs(value) * Decimal(schedule['borrow_bps_day']) / BPS * (hours / 24)
    return _q(total)
