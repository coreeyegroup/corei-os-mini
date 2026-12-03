"""Option positions at the broker, read-only — release 0.94.0.

Why it exists: once a selection or plan is placed (by hand today), the desk must show what is actually open at the
broker — each option leg, its quantity, average price, last price and P&L — beside the plan that suggested it.
Purpose: `read(account_id, actor, fetch=None)` → the account's F&O positions (NFO / BFO) from Upstox's short-term
positions, each mapped through the contract master to underlying, expiry, strike and CE / PE, with P&L computed here.
Responsibilities: map the broker's rows; compute P&L from the broker's own values (sell value − buy value + net quantity ×
multiplier × last price) as exact decimals; keep the broker's figure beside it and flag a difference (Upstox users report
its pnl field can disagree with its own web platform, and the endpoint is cached up to a minute); total by underlying.
Must never: send, modify or cancel an order, square off a position, or use binary float for a rupee amount.
Dependencies: trading.brokers.Upstox (the account's daily login), fno_contracts. Consumers: oc_api /api/oc/positions,
the Options desk's Output 6. Architectural position: read-only broker adapter; nothing is stored.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from fastapi import HTTPException

from .. import config_store as store

FNO_EXCHANGES = {'NFO', 'BFO'}


def _d(v) -> Decimal | None:
    try:
        return None if v is None or v == '' else Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


def _n(x: Decimal) -> str:
    """26050.0000 → '26050' (normalize alone would print 2.605E+4)."""
    return f'{x.normalize():f}'


def read(account_id, actor: str, fetch=None) -> dict:
    if fetch is None:
        from ..trading import brokers
        try:
            client = brokers.Upstox(account_id, actor, 'option positions')
        except brokers.NotSent as e:
            raise HTTPException(409, str(e)) from None
        fetch = lambda path: client.call('GET', path)   # noqa: E731
    try:
        rows = fetch('/v2/portfolio/short-term-positions')
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - the broker said no: say why
        raise HTTPException(502, f'The broker did not return positions: {e}') from None
    rows = [r for r in (rows if isinstance(rows, list) else []) if str(r.get('exchange')) in FNO_EXCHANGES]
    keys = [str(r.get('instrument_token') or '') for r in rows]
    with store.transaction('read') as db:
        spec = {r['instrument_key']: dict(r) for r in db.execute(
            """SELECT instrument_key, underlying, expiry, strike, instrument_type, lot_size, trading_symbol FROM fno_contracts
               WHERE instrument_key = ANY(%s)""", (keys,)).fetchall()} if keys else {}
    out, totals = [], {}
    for r in rows:
        key = str(r.get('instrument_token') or '')
        c = spec.get(key)
        qty, mult, ltp = _d(r.get('quantity')) or Decimal(0), _d(r.get('multiplier')) or Decimal(1), _d(r.get('last_price'))
        bv, sv = _d(r.get('buy_value')) or Decimal(0), _d(r.get('sell_value')) or Decimal(0)
        pnl = None if ltp is None else (sv - bv + qty * mult * ltp).quantize(Decimal('0.01'))
        broker = _d(r.get('pnl'))
        ul = c['underlying'] if c else None
        item = {'instrument_key': key, 'symbol': (c or {}).get('trading_symbol') or r.get('trading_symbol') or r.get('tradingsymbol') or key,
                'underlying': ul, 'expiry': c['expiry'] if c else None, 'strike': None if not c or c['strike'] is None else _n(c['strike']),
                'kind': c['instrument_type'] if c else None, 'lot_size': None if not c else _n(c['lot_size']),
                'lots': None if not c or not c['lot_size'] else _n(qty / c['lot_size']),
                'product': r.get('product'), 'quantity': str(qty), 'average_price': str(_d(r.get('average_price')) or ''),
                'last_price': None if ltp is None else str(ltp), 'buy_value': str(bv), 'sell_value': str(sv),
                'pnl': None if pnl is None else str(pnl), 'broker_pnl': None if broker is None else str(broker),
                'pnl_differs': pnl is not None and broker is not None and abs(pnl - broker) > Decimal('1'),
                'open': qty != 0, 'mapped': c is not None}
        out.append(item)
        if pnl is not None:
            t = totals.setdefault(ul or 'UNMAPPED', {'pnl': Decimal(0), 'open': 0, 'closed': 0})
            t['pnl'] += pnl
            t['open' if qty != 0 else 'closed'] += 1
    out.sort(key=lambda x: (not x['open'], x['underlying'] or '', x['expiry'] or '', x['strike'] or '', x['kind'] or ''))
    total = sum((t['pnl'] for t in totals.values()), Decimal(0))
    return {'items': out, 'by_underlying': {k: {**v, 'pnl': str(v['pnl'])} for k, v in totals.items()}, 'pnl': str(total),
            'note': "P&L = sell value − buy value + net quantity × multiplier × last price, from the broker's figures; the broker caches positions up to a minute."}
