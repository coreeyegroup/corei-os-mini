"""Indian F&O option trading costs by date (release 1.0.0).

Why it exists: an option trade that looks good before costs can lose after them. STT, exchange charges, SEBI fee, stamp
duty, GST and brokerage on a small premium are a large share of the edge, and the rates change by circular and budget.
A model that uses today's rates on last year's trades misstates every backtest.
Purpose: `charges(buy_premium, sell_premium, orders, exchange, underlying, on)`: every statutory charge of a set of
option fills at the rates in force on `on`, exactly (Decimal, rounded to the paisa), with each line named.
Responsibilities: the dated rate table, which exchange and product rate applies, the sum.
Must never: use binary float for a rupee amount, guess a rate for a date before the table starts (it says so), or
present a broker's brokerage as statutory (brokerage is the desk's own setting, default ₹20 per executed order).
Dependencies: none (pure).
Consumers: fno.ev (expected value after costs), the Options cockpit's ticket.
Architectural position: reference data and arithmetic; no database, no clock.

Rates (sources checked 4 Dec 2026):
- STT on options sold, on premium: 0.0625% to 30 Sep 2024; 0.1% from 1 Oct 2024; 0.15% from 1 Apr 2026 (Finance Act
  2026; Zerodha bulletin 1 Apr 2026). On exercise, on intrinsic value: 0.125%, 0.15% from 1 Apr 2026.
- NSE option transaction charge, on premium, each side: 0.03503% + IPFT 0.0005% from 1 Oct 2024 (NSE/FA/64323).
- BSE index options (SENSEX, BANKEX): ₹3,250 per crore of premium from 1 Oct 2024; SENSEX 50 and stock options ₹500 per crore.
- SEBI turnover fee ₹10 per crore; stamp duty 0.003% on the buy side; GST 18% on brokerage + exchange + SEBI + IPFT.
"""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

P = Decimal('0.01')
CRORE = Decimal('10000000')
STT_SELL = ((date(2026, 4, 1), Decimal('0.0015')), (date(2024, 10, 1), Decimal('0.001')), (date(2016, 6, 1), Decimal('0.000625')))
STT_EXERCISE = ((date(2026, 4, 1), Decimal('0.0015')), (date(2016, 6, 1), Decimal('0.00125')))
NSE_TXN = ((date(2024, 10, 1), Decimal('0.0003503')), (date(2016, 6, 1), Decimal('0.0005')))
NSE_IPFT = Decimal('0.000005')
BSE_INDEX_TXN = ((date(2024, 10, 1), Decimal('3250') / CRORE), (date(2016, 6, 1), Decimal('0.0005')))
BSE_OTHER_TXN = Decimal('500') / CRORE
BSE_INDEX = {'SENSEX', 'BANKEX'}
SEBI = Decimal('10') / CRORE
STAMP_BUY = Decimal('0.00003')
GST = Decimal('0.18')
START = date(2016, 6, 1)


def _at(table, on: date) -> Decimal:
    for since, rate in table:
        if on >= since:
            return rate
    raise ValueError(f'No rate before {START}: costs for {on} are not known')


def rates(exchange: str, underlying: str, on: date) -> dict:
    """The rates in force on `on` (fractions of premium)."""
    if exchange == 'BSE':
        txn, ipft = (_at(BSE_INDEX_TXN, on) if underlying in BSE_INDEX else BSE_OTHER_TXN), Decimal(0)
    else:
        txn, ipft = _at(NSE_TXN, on), NSE_IPFT
    return {'stt_sell': _at(STT_SELL, on), 'stt_exercise': _at(STT_EXERCISE, on), 'txn': txn, 'ipft': ipft, 'sebi': SEBI, 'stamp_buy': STAMP_BUY, 'gst': GST}


def charges(buy_premium: Decimal, sell_premium: Decimal, orders: int, exchange: str, underlying: str, on: date,
            brokerage_per_order: Decimal = Decimal('20')) -> dict:
    """All charges of option fills: `buy_premium` / `sell_premium` are the rupee premium turnover bought and sold
    (price × quantity, summed), `orders` the executed orders (brokerage is per executed order)."""
    r = rates(exchange, underlying, on)
    b, s = Decimal(buy_premium), Decimal(sell_premium)
    turnover = b + s
    q = lambda x: x.quantize(P, rounding=ROUND_HALF_UP)   # noqa: E731
    stt = q(s * r['stt_sell'])
    txn = q(turnover * r['txn'])
    ipft = q(turnover * r['ipft'])
    sebi = q(turnover * r['sebi'])
    stamp = q(b * r['stamp_buy'])
    brokerage = q(Decimal(orders) * Decimal(brokerage_per_order))
    gst = q((brokerage + txn + sebi + ipft) * r['gst'])
    total = stt + txn + ipft + sebi + stamp + brokerage + gst
    return {'stt': str(stt), 'exchange': str(txn), 'ipft': str(ipft), 'sebi': str(sebi), 'stamp': str(stamp), 'brokerage': str(brokerage),
            'gst': str(gst), 'total': str(total), 'on': str(on), 'exchange_name': exchange,
            'rates': {k: str(v) for k, v in r.items()}}
