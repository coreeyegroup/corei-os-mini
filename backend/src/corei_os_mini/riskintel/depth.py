"""Order-book depth and time to exit (1.29.0, RI-18): how much of the book an order takes and how long a position
takes to leave.

Why it exists: spread alone says nothing about size. A desk asks "what share of the visible book does this order
eat, at what average price, and how many minutes of normal volume would it take to get out?" — the questions behind
market-impact limits at leading brokers and risk systems. Depth comes from the market-data collector (Upstox quotes
give 5 levels; other sources can post it through the depth API).
Purpose: save(...) (latest book per symbol), latest(db, account, instrument) (fresh only), walk(book, side, units)
(visible size, share %, average fill price, slippage in basis points, levels used, what is left unfilled),
exit_minutes(db, account, instrument, units) (minutes of recent M1 volume at the participation rate), view(db).
Must never: treat stale depth as fresh (older than depth.max_age_seconds is None); invent volume; use binary floating
point (levels are stored as exact decimal strings and read back as Decimal).
Dependencies: config_store, trading.common (quote). Consumers: trading.risk (MAX_DEPTH_SHARE_PCT, MAX_EXIT_MINUTES),
md.store (writes), md_api (POST depth), riskintel.analytics (liquidity view).
Architectural position: Stage 2 data used by Stage 5 risk.
"""
from __future__ import annotations

from decimal import Decimal

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from ..trading.common import D, ZERO
from . import settings

MAX_LEVELS = 50


def norm(levels) -> list[list[str]]:
    """[[price, quantity, orders?], …] best first → exact decimal strings; bad rows are dropped."""
    out = []
    for lv in (levels or [])[:MAX_LEVELS]:
        try:
            if isinstance(lv, dict):
                p, q, o = lv.get('price'), lv.get('quantity'), lv.get('orders')
            else:
                p, q, o = (list(lv) + [None, None, None])[:3]
            p, q = Decimal(str(p)), Decimal(str(q))
            if p > 0 and q > 0:
                out.append([str(p), str(q), int(o) if o not in (None, '') else None])
        except (ArithmeticError, ValueError, TypeError):
            continue
    return out


class DepthIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: str
    broker_symbol: str = Field(min_length=1, max_length=120)
    bids: list = Field(max_length=MAX_LEVELS)
    asks: list = Field(max_length=MAX_LEVELS)
    source: str = Field(default='API', max_length=40)


def save(db, account_id, broker_symbol: str, bids, asks, source: str = 'COLLECTOR', at=None) -> None:
    b, a = norm(bids), norm(asks)
    if not b and not a:
        return
    db.execute("""INSERT INTO md_depth(account_id, broker_symbol, bids, asks, levels, source, received_at) VALUES (%s,%s,%s,%s,%s,%s,COALESCE(%s, now()))
                  ON CONFLICT (account_id, broker_symbol) DO UPDATE SET bids=EXCLUDED.bids, asks=EXCLUDED.asks, levels=EXCLUDED.levels,
                  source=EXCLUDED.source, received_at=EXCLUDED.received_at""",
               (str(account_id), broker_symbol, Jsonb(b), Jsonb(a), max(len(b), len(a)), source, at))


def post(actor: str, data: DepthIn) -> dict:
    with store.transaction('write') as db:
        if not db.execute('SELECT 1 FROM cfg_accounts WHERE id=%s', (data.account_id,)).fetchone():
            raise HTTPException(404, 'Account not found.')
        save(db, data.account_id, data.broker_symbol, data.bids, data.asks, data.source)
    return {'saved': True}


def latest(db, account_id, instrument_id) -> dict | None:
    from ..trading.common import quote
    q = quote(db, account_id, instrument_id)
    if not q:
        return None
    age = int((settings.get(db).get('depth') or {}).get('max_age_seconds', 10))
    r = db.execute('SELECT *, EXTRACT(EPOCH FROM now() - received_at)::int AS age FROM md_depth WHERE account_id=%s AND broker_symbol=%s',
                   (str(q['account_id']), q['broker_symbol'])).fetchone()
    if not r or r['age'] > age:
        return None
    return {**dict(r), 'mid': q.get('mid')}


def walk(book: dict, side: str, units: Decimal) -> dict:
    """A BUY takes the asks, a SELL the bids, best first."""
    levels = [(D(p), D(q)) for p, q, *_ in (book['asks'] if side == 'BUY' else book['bids'])]
    visible = sum((q for _, q in levels), ZERO)
    left, cost, used = units, ZERO, 0
    for p, q in levels:
        if left <= 0:
            break
        take = min(q, left)
        cost += take * p
        left -= take
        used += 1
    filled = units - left
    avg = cost / filled if filled > 0 else None
    best = levels[0][0] if levels else None
    ref = D(book.get('mid')) or best
    bps = ((avg - ref) / ref * 10000 * (1 if side == 'BUY' else -1)) if avg is not None and ref else None
    return {'visible': str(visible), 'share_pct': str((units / visible * 100).quantize(Decimal('0.01'))) if visible > 0 else '100000',
            'avg_price': str(avg.quantize(Decimal('0.000001'))) if avg is not None else None,
            'slippage_bps': str(bps.quantize(Decimal('0.01'))) if bps is not None else None, 'levels_used': used,
            'unfilled': str(max(left, ZERO)), 'levels': len(levels)}


def exit_minutes(db, account_id, instrument_id, units: Decimal) -> dict:
    """Minutes to trade `units` at participation × the average M1 volume of the last 30 minutes with volume."""
    from ..trading.common import quote
    if units <= 0:
        return {'minutes': '0'}
    q = quote(db, account_id, instrument_id)
    if not q:
        return {'minutes': None, 'problem': 'no price source'}
    part = Decimal(str((settings.get(db).get('depth') or {}).get('participation_pct', 10))) / 100
    rows = db.execute("SELECT volume FROM md_bars WHERE account_id=%s AND broker_symbol=%s AND timeframe='M1' AND volume > 0 "
                      'ORDER BY bar_time DESC LIMIT 30', (str(q['account_id']), q['broker_symbol'])).fetchall()
    if len(rows) < 5:
        return {'minutes': None, 'problem': f'only {len(rows)} recent one-minute bars with volume'}
    per_min = sum((Decimal(str(r['volume'])) for r in rows), ZERO) / len(rows)
    if per_min <= 0:
        return {'minutes': None, 'problem': 'no traded volume'}
    return {'minutes': str((units / (per_min * part)).quantize(Decimal('0.1'))), 'volume_per_minute': str(per_min.quantize(Decimal('0.01'))),
            'participation_pct': str(part * 100)}


def view(db) -> list[dict]:
    """Every held instrument: its book (if fresh), the share a full exit would take, and the time to exit."""
    out = []
    for p in db.execute('SELECT p.account_id, p.instrument_id, p.mode, p.quantity, i.symbol, i.contract_size FROM pf_positions p '
                        'JOIN cfg_instruments i ON i.id=p.instrument_id WHERE p.quantity <> 0').fetchall():
        units = abs(D(p['quantity'])) * (D(p['contract_size']) or Decimal(1))
        book = latest(db, p['account_id'], p['instrument_id'])
        exit_side = 'SELL' if D(p['quantity']) > 0 else 'BUY'
        out.append({'account_id': str(p['account_id']), 'mode': p['mode'], 'symbol': p['symbol'], 'units': str(units),
                    'book': {'bids': book['bids'][:10], 'asks': book['asks'][:10], 'age_seconds': book['age'], 'source': book['source']} if book else None,
                    'exit_walk': walk(book, exit_side, units) if book else None, 'exit_time': exit_minutes(db, p['account_id'], p['instrument_id'], units)})
    return out
