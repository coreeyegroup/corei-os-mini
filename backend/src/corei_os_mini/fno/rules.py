"""F&O reference data (release 0.88.0): exchange rules by date, the broker's contract master, expiries and underlyings.

Why it exists: lot size, freeze quantity and expiry weekday change by circular several times a year (NIFTY lot 75 → 65 from
the January 2026 expiries; NSE weekly expiry Thursday → Tuesday from 1 Sep 2025; index freeze limits revised five times in
2026). Hard-coded, they are silently wrong after the next circular, and a backtest using today's lot on past trades
misstates every result. Here each rule is a dated row and the contract master is synced from the broker daily.
Purpose:
  - rule(db, exchange, underlying, field, on): the value in force on a date (the underlying's own row, else the exchange-wide
    '*' row); rules(db): every row; add_rule(): a new dated row, audited (rows are never edited — a correction is a row).
  - contract_spec(db, underlying, expiry, on): lot size, freeze quantity and tick for a contract — the contract master's
    values when it lists the contract, else the dated rules — with where each came from.
  - sync_contracts(): the broker's option and future contracts of an underlying (Upstox GET /v2/option/contract), upserted.
  - underlyings(), expiries(), underlying_of(symbol): the chains COREI knows and how a chart symbol maps to one.
Must never: invent a rule or a contract (unknown is returned as unknown); edit or delete a rule; send anything to a broker.
Dependencies: config_store (audit), trading.brokers.Upstox (read-only GET). Consumers: oc_api, fno.chain, fno.guards,
trading.risk (F&O pre-trade checks), trading.execution_intel (OC input group).
Architectural position: reference data under Stages 1–5 for Indian derivatives.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException

from .. import config_store as store

# Chart / instrument symbols that name an index underlying (the contract master's underlying_symbol on the right).
ALIASES = {'NIFTY 50': 'NIFTY', 'NIFTY50': 'NIFTY', 'NIFTY': 'NIFTY', 'NIFTY BANK': 'BANKNIFTY', 'BANKNIFTY': 'BANKNIFTY', 'NIFTYBANK': 'BANKNIFTY',
           'FINNIFTY': 'FINNIFTY', 'NIFTY FIN SERVICE': 'FINNIFTY', 'MIDCPNIFTY': 'MIDCPNIFTY', 'NIFTY MID SELECT': 'MIDCPNIFTY',
           'NIFTYNXT50': 'NIFTYNXT50', 'NIFTY NEXT 50': 'NIFTYNXT50', 'SENSEX': 'SENSEX', 'BSE SENSEX': 'SENSEX', 'BANKEX': 'BANKEX'}
# The Upstox instrument key of each index underlying (for the chain and the contract master).
INDEX_KEYS = {'NIFTY': 'NSE_INDEX|Nifty 50', 'BANKNIFTY': 'NSE_INDEX|Nifty Bank', 'FINNIFTY': 'NSE_INDEX|Nifty Fin Service',
              'MIDCPNIFTY': 'NSE_INDEX|NIFTY MID SELECT', 'NIFTYNXT50': 'NSE_INDEX|Nifty Next 50', 'SENSEX': 'BSE_INDEX|SENSEX', 'BANKEX': 'BSE_INDEX|BANKEX'}
FIELDS = ('LOT_SIZE', 'FREEZE_QTY', 'WEEKLY_EXPIRY_DOW', 'MONTHLY_EXPIRY_DOW', 'STRIKE_STEP', 'TICK_SIZE')


def exchange_of(underlying: str) -> str:
    return 'BSE' if underlying in ('SENSEX', 'BANKEX') else 'NSE'


def rule(db, exchange: str, underlying: str, field: str, on: date) -> dict | None:
    r = db.execute("""SELECT value, effective_from, source, underlying FROM fno_rules WHERE exchange=%s AND field=%s AND underlying IN (%s, '*')
                      AND effective_from <= %s ORDER BY (underlying = '*'), effective_from DESC LIMIT 1""", (exchange, field, underlying, on)).fetchone()
    return dict(r) if r else None


def rules(db, underlying: str | None = None) -> list[dict]:
    q = 'SELECT * FROM fno_rules' + (" WHERE underlying IN (%s, '*')" if underlying else '') + ' ORDER BY exchange, underlying, field, effective_from'
    return [dict(r) for r in db.execute(q, (underlying,) if underlying else ()).fetchall()]


def add_rule(actor: str, data: dict) -> dict:
    if data['field'] not in FIELDS:
        raise HTTPException(422, f"field must be one of {', '.join(FIELDS)}")
    val = str(data['value']).strip()
    try:
        d = Decimal(val)
    except Exception:  # noqa: BLE001
        raise HTTPException(422, 'value must be a number') from None
    if d <= 0 or (data['field'].endswith('_DOW') and not (1 <= d <= 7 and d == int(d))):
        raise HTTPException(422, 'value must be positive; a weekday is 1 (Monday) … 7 (Sunday)')
    row = {'id': uuid4(), 'exchange': data['exchange'], 'underlying': data['underlying'].upper(), 'field': data['field'], 'value': val,
           'effective_from': data['effective_from'], 'source': data['source'].strip(), 'note': (data.get('note') or '').strip(), 'created_by': actor}
    with store.transaction() as db:
        if db.execute('SELECT 1 FROM fno_rules WHERE exchange=%s AND underlying=%s AND field=%s AND effective_from=%s',
                      (row['exchange'], row['underlying'], row['field'], row['effective_from'])).fetchone():
            raise HTTPException(409, 'A rule for this underlying, field and date exists; add a correcting row with another date, or ask an administrator.')
        db.execute("""INSERT INTO fno_rules(id, exchange, underlying, field, value, effective_from, source, note, created_by)
                      VALUES (%(id)s,%(exchange)s,%(underlying)s,%(field)s,%(value)s,%(effective_from)s,%(source)s,%(note)s,%(created_by)s)""", row)
        store.audit(db, actor, 'FNO_RULE_ADDED', 'fno_rules', row['id'], None, row, row['source'])
    return {**row, 'id': str(row['id'])}


def contract_spec(db, underlying: str, expiry: date | None, on: date) -> dict:
    """Lot, freeze quantity and tick of an underlying's contract expiring on `expiry` (else its nearest), with sources."""
    c = db.execute("""SELECT lot_size, freeze_qty, tick_size, expiry, seen_on FROM fno_contracts WHERE underlying=%s AND (%s::date IS NULL OR expiry=%s)
                      ORDER BY expiry, seen_on DESC LIMIT 1""", (underlying, expiry, expiry)).fetchone()
    ex = exchange_of(underlying)
    lot = rule(db, ex, underlying, 'LOT_SIZE', expiry or on)
    frz = rule(db, ex, underlying, 'FREEZE_QTY', on)
    out = {'underlying': underlying, 'exchange': ex, 'expiry': expiry}
    if c:
        n = lambda v: None if v is None else v.normalize() + 0   # noqa: E731 - 65.0000 → 65 (the +0 avoids 6.5E+1)
        out.update(lot_size=n(c['lot_size']), lot_from=f"contract master ({c['seen_on']})", freeze_qty=n(c['freeze_qty']),
                   freeze_from=f"contract master ({c['seen_on']})" if c['freeze_qty'] is not None else None, tick_size=c['tick_size'])
    else:
        out.update(lot_size=Decimal(lot['value']) if lot else None, lot_from=f"rule from {lot['effective_from']} ({lot['source']})" if lot else None,
                   freeze_qty=None, freeze_from=None, tick_size=None)
    if out['freeze_qty'] is None and frz:
        out.update(freeze_qty=Decimal(frz['value']), freeze_from=f"rule from {frz['effective_from']} ({frz['source']})")
    if c and lot and Decimal(lot['value']) != c['lot_size']:
        out['note'] = f"The dated rule says {lot['value']}; the contract master lists {c['lot_size']} — the master wins for this contract."
    return out


def underlying_of(db, symbol: str | None, instrument: dict | None = None) -> str | None:
    """The option-chain underlying a chart or desk symbol stands for (an index alias, the instrument's own underlying field,
    or an underlying the contract master lists under that name)."""
    if instrument and instrument.get('underlying'):
        return str(instrument['underlying']).upper()
    s = (symbol or '').upper().strip()
    if not s:
        return None
    if s in ALIASES:
        return ALIASES[s]
    r = db.execute('SELECT 1 FROM fno_contracts WHERE underlying=%s LIMIT 1', (s,)).fetchone()
    return s if r else None


def underlyings(db) -> list[dict]:
    rows = db.execute("""SELECT underlying, min(underlying_key) AS key, min(expiry) FILTER (WHERE expiry >= current_date) AS next_expiry,
                                count(*) AS contracts, max(seen_on) AS seen_on FROM fno_contracts GROUP BY underlying ORDER BY underlying""").fetchall()
    have = {r['underlying'] for r in rows}
    out = [dict(r) for r in rows]
    out += [{'underlying': u, 'key': k, 'next_expiry': None, 'contracts': 0, 'seen_on': None} for u, k in INDEX_KEYS.items() if u not in have]
    return out


def expiries(db, underlying: str, on: date) -> list[dict]:
    rows = db.execute("""SELECT expiry, bool_or(weekly) AS weekly, count(*) FILTER (WHERE instrument_type <> 'FUT') AS options,
                                count(*) FILTER (WHERE instrument_type = 'FUT') AS futures FROM fno_contracts
                         WHERE underlying=%s AND expiry >= %s GROUP BY expiry ORDER BY expiry""", (underlying, on)).fetchall()
    return [{**dict(r), 'days': (r['expiry'] - on).days} for r in rows]


def parse_contracts(items: list[dict], source: str, seen_on: date) -> list[dict]:
    """Upstox option-contract / BOD-instrument entries → fno_contracts rows (expiry as YYYY-MM-DD or epoch milliseconds).
    Upstox gives tick_size in paise for F&O (5 = ₹0.05); it is stored in rupees."""
    out = []
    for x in items or []:
        kind = str(x.get('instrument_type') or '').upper()
        if kind not in ('CE', 'PE', 'FUT') or not x.get('instrument_key') or not x.get('expiry'):
            continue
        e = x['expiry']
        exp = datetime.fromtimestamp(int(e) / 1000, timezone.utc).date() if isinstance(e, (int, float)) else date.fromisoformat(str(e)[:10])
        tick = x.get('tick_size')
        out.append({'instrument_key': x['instrument_key'], 'source': source, 'exchange': x.get('exchange') or '', 'segment': x.get('segment') or '',
                    'underlying': str(x.get('underlying_symbol') or x.get('asset_symbol') or x.get('name') or '').upper(),
                    'underlying_key': x.get('underlying_key') or x.get('asset_key') or '', 'underlying_type': x.get('underlying_type') or '',
                    'instrument_type': kind, 'expiry': exp, 'strike': Decimal(str(x['strike_price'])) if kind != 'FUT' and x.get('strike_price') is not None else None,
                    'lot_size': Decimal(str(x.get('lot_size') or x.get('minimum_lot') or 0)),
                    'freeze_qty': Decimal(str(x['freeze_quantity'])) if x.get('freeze_quantity') is not None else None,
                    'tick_size': (Decimal(str(tick)) / 100) if tick is not None else None, 'trading_symbol': x.get('trading_symbol') or '',
                    'weekly': bool(x.get('weekly')), 'seen_on': seen_on})
    return [r for r in out if r['underlying'] and r['lot_size'] > 0]


def store_contracts(db, rows: list[dict]) -> int:
    with db.cursor() as cur:
        cur.executemany("""INSERT INTO fno_contracts(instrument_key, source, exchange, segment, underlying, underlying_key, underlying_type, instrument_type,
                                  expiry, strike, lot_size, freeze_qty, tick_size, trading_symbol, weekly, seen_on, synced_at)
                           VALUES (%(instrument_key)s,%(source)s,%(exchange)s,%(segment)s,%(underlying)s,%(underlying_key)s,%(underlying_type)s,%(instrument_type)s,
                                   %(expiry)s,%(strike)s,%(lot_size)s,%(freeze_qty)s,%(tick_size)s,%(trading_symbol)s,%(weekly)s,%(seen_on)s, now())
                           ON CONFLICT (instrument_key) DO UPDATE SET lot_size=EXCLUDED.lot_size, freeze_qty=EXCLUDED.freeze_qty, tick_size=EXCLUDED.tick_size,
                             trading_symbol=EXCLUDED.trading_symbol, weekly=EXCLUDED.weekly, seen_on=EXCLUDED.seen_on, synced_at=now()""", rows)
    return len(rows)


def sync_contracts(actor: str, account_id, underlying: str, fetch=None) -> dict:
    """The broker's contracts of one underlying (Upstox GET /v2/option/contract and futures from the same list), upserted."""
    from ..trading import brokers
    key = INDEX_KEYS.get(underlying)
    with store.transaction('read') as db:
        if not key:
            r = db.execute('SELECT underlying_key FROM fno_contracts WHERE underlying=%s LIMIT 1', (underlying,)).fetchone()
            key = r['underlying_key'] if r else None
    if not key:
        raise HTTPException(422, f'No instrument key is known for {underlying}; it is synced once an index key or a listed contract exists.')
    if fetch is None:
        try:
            client = brokers.Upstox(account_id, actor, 'option contracts')
        except brokers.NotSent as e:
            raise HTTPException(409, str(e)) from None
        fetch = lambda path, params: client.call('GET', path, params)   # noqa: E731
    try:
        items = fetch('/v2/option/contract', {'instrument_key': key})
    except Exception as e:  # noqa: BLE001 - the broker said no: say why
        raise HTTPException(502, f'The broker did not list contracts: {e}') from None
    today = datetime.now(timezone.utc).date()
    rows = parse_contracts(items if isinstance(items, list) else [], 'UPSTOX', today)
    with store.transaction() as db:
        n = store_contracts(db, rows)
        store.audit(db, actor, 'FNO_CONTRACTS_SYNCED', 'fno_contracts', underlying, None, {'underlying': underlying, 'contracts': n, 'key': key}, 'contract master')
    return {'underlying': underlying, 'contracts': n, 'expiries': len({r['expiry'] for r in rows})}
