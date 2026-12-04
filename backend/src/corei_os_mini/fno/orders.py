"""Options baskets through risk and the order engine — release 0.95.0.

Why it exists: a selection (one call or put) or a plan (a spread, a condor) is several option legs. Each leg must go
through the same order engine and risk checks as every other order — never around them — with the Indian F&O rules a
trader would otherwise apply by hand: buy legs before sell legs, slices under the exchange's freeze quantity, a margin
check before anything reaches the broker, and a clear answer when one leg fails after another filled.
Purpose: `register` (an option contract from the contract master as a COREI instrument with the account's Upstox key);
`publish_quotes` (each option-chain read's bid/ask for registered contracts into md_latest, so paper fills, working
orders and protective stops have a price); `preview` (legs, slices, limit prices, premium, margin, the checks); `place`
(all legs and slices in one transaction: every slice passes risk or nothing is placed); `status` and `unwind` (close the
filled legs of a basket that did not complete).
Rules: quantity = lots × lot size; slices of at most the largest whole-lot quantity below the freeze quantity; buy legs
first, then sell legs (margin benefit); marketable LIMIT IOC at the ask (buy) or bid (sell) ± a buffer of ticks from the
read, never a market order; protective stop and target on a single-leg selection; the chain read must be no older than the
trading quote-age limit; BROKER needs the broker's margin (final margin after benefit) within the available margin.
Must never: bypass risk or the order engine, send anything itself (the dispatcher sends BROKER orders after this
transaction commits), resend an order whose outcome is unknown (unwind only closes filled quantity, through flatten),
enable live trading (BROKER follows the account's own environment and the existing four-eyes rule), or use binary float
for a price, quantity or rupee amount.
Dependencies: trading.oms, trading.risk, trading.brokers (margin, funds), config_store, fno.chain.
Consumers: oc_api (/api/oc/basket*, /api/oc/baskets*), fno.scheduler (publish_quotes after each read), the Options desk.
Architectural position: Stage 7 front for F&O; the order engine stays the single owner of order state.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from decimal import ROUND_DOWN, Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .exits import ExitPlanIn
from .. import config_store as store

TICKS = Decimal('0.05')


class LegIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    strike: Decimal = Field(gt=0, max_digits=20, decimal_places=4)
    kind: Literal['CE', 'PE']
    side: Literal['BUY', 'SELL']
    lots: int = Field(ge=1, le=500)


class BasketIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    mode: Literal['PAPER', 'BROKER'] = 'PAPER'
    underlying: str = Field(pattern=r'^[A-Z0-9]{2,20}$')
    expiry: date
    legs: list[LegIn] = Field(min_length=1, max_length=8)
    buffer_ticks: int = Field(4, ge=0, le=100)          # limit = ask + buffer (buy) / bid − buffer (sell)
    stop_loss: Decimal | None = Field(None, gt=0, max_digits=20, decimal_places=4)    # single-leg selection only (premium)
    take_profit: Decimal | None = Field(None, gt=0, max_digits=20, decimal_places=4)
    plan_id: UUID | None = None
    ticket_key: str = Field(min_length=8, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    reason: str = Field(default='', max_length=500)
    exit_plan: ExitPlanIn | None = None   # 1.1.0: stop / target / trailing / time exit on the basket's net value, enforced by fno.exits


def _n(x: Decimal) -> str:
    return f'{x.normalize():f}'


def _d(v) -> Decimal | None:
    return None if v is None or v == '' else Decimal(str(v))


def _q(v: Decimal, tick: Decimal, up: bool) -> Decimal:
    """Round a price to the tick, up for a buy limit and down for a sell limit (never past the intended side)."""
    n = (v / tick).to_integral_value(rounding='ROUND_CEILING' if up else ROUND_DOWN)
    return max(n * tick, tick)


def instrument_symbol(underlying: str, expiry: date, strike: Decimal, kind: str) -> str:
    """COREI's symbol for an option: NIFTY261208C26050 (fits the registry's 32 characters and its alphabet)."""
    k = f'{strike.normalize():f}'
    return f"{underlying}{expiry:%y%m%d}{kind[0]}{k}"[:32]


def _contract(db, underlying: str, expiry: date, strike: Decimal, kind: str) -> dict:
    r = db.execute("""SELECT * FROM fno_contracts WHERE underlying=%s AND expiry=%s AND instrument_type=%s AND strike=%s
                      ORDER BY seen_on DESC LIMIT 1""", (underlying, expiry, kind, strike)).fetchone()
    if not r:
        raise HTTPException(409, f'{underlying} {expiry} {strike.normalize():f} {kind} is not in the contract master: sync contracts (Input › Broker).')
    return dict(r)


def register(db, c: dict, account_id, actor: str) -> str:
    """The contract as a COREI instrument (asset class OPTION, its market's session, lot, tick, expiry, strike) and the
    account connection's mapping to its Upstox key. Idempotent; a new instrument or mapping is audited."""
    sym = instrument_symbol(c['underlying'], c['expiry'], c['strike'], c['instrument_type'])
    market = 'BSE_FO' if str(c['segment']).startswith('BSE') or str(c['exchange']) in ('BSE', 'BFO') else 'NSE_FO'
    row = db.execute('SELECT id FROM cfg_instruments WHERE symbol=%s', (sym,)).fetchone()
    tick = c['tick_size'] or TICKS
    if row:
        iid = str(row['id'])
    else:
        iid = str(uuid4())
        lot = c['lot_size']
        db.execute("""INSERT INTO cfg_instruments(id, symbol, name, asset_class, base_currency, quote_currency, price_precision, quantity_precision,
                                                  tick_size, min_quantity, quantity_step, contract_size, contract_unit, exchange, market,
                                                  lot_size, expiry, strike, option_type, underlying)
                      VALUES (%s,%s,%s,'OPTION','INR','INR',2,0,%s,%s,%s,1,'unit',%s,%s,%s,%s,%s,%s,%s)""",
                   (iid, sym, (c['trading_symbol'] or sym)[:120], tick, lot, lot, 'BFO' if market == 'BSE_FO' else 'NFO', market,
                    lot, c['expiry'], c['strike'], c['instrument_type'], c['underlying']))
        store.audit(db, actor, 'REGISTER_OPTION_INSTRUMENT', 'instrument', iid, None, {'symbol': sym, 'instrument_key': c['instrument_key']},
                    'options basket')
    conn = db.execute('SELECT connection_id FROM cfg_accounts WHERE id=%s', (str(account_id),)).fetchone()
    if not conn:
        raise HTTPException(404, 'Account not found.')
    m = db.execute('''SELECT id, broker_symbol FROM cfg_symbol_mappings WHERE connection_id=%s AND instrument_id=%s
                      AND account_id IS NULL AND account_group_id IS NULL''', (conn['connection_id'], iid)).fetchone()
    if not m:
        other = db.execute('''SELECT instrument_id FROM cfg_symbol_mappings WHERE connection_id=%s AND broker_symbol=%s
                              AND account_id IS NULL AND account_group_id IS NULL''', (conn['connection_id'], c['instrument_key'])).fetchone()
        if other:   # uniqueness is per scope (expression indexes, 014/054): checked here, never guessed by ON CONFLICT
            raise HTTPException(409, f"{c['instrument_key']} is already mapped to another instrument on this connection: check Setup › Symbols.")
        mid = str(uuid4())
        db.execute("""INSERT INTO cfg_symbol_mappings(id, connection_id, instrument_id, broker_symbol, usage) VALUES (%s,%s,%s,%s,'BOTH')""",
                   (mid, conn['connection_id'], iid, c['instrument_key']))
        store.audit(db, actor, 'MAP_OPTION_SYMBOL', 'symbol_mapping', mid, None, {'instrument_id': iid, 'broker_symbol': c['instrument_key']}, 'options basket')
    elif m['broker_symbol'] != c['instrument_key']:
        raise HTTPException(409, f"{sym} is mapped to {m['broker_symbol']} on this connection, not {c['instrument_key']}: check Setup › Symbols.")
    return iid


def publish_quotes(db, snap: dict, account_id) -> int:
    """Bid/ask of every registered contract in this read into md_latest under the account (source time = the read's time),
    so the order engine's quote, paper matching and protective stops see option prices. Returns rows written."""
    keys = {r['broker_symbol']: r for r in db.execute(
        """SELECT m.broker_symbol, i.strike, i.option_type FROM cfg_symbol_mappings m JOIN cfg_instruments i ON i.id=m.instrument_id
           JOIN cfg_accounts a ON a.connection_id=m.connection_id
           WHERE a.id=%s AND i.asset_class='OPTION' AND i.underlying=%s AND i.expiry=%s AND m.status='ACTIVE'""",
        (str(account_id), snap['underlying'], snap['expiry'])).fetchall()}
    if not keys:
        return 0
    by = {}
    for x in snap.get('rows') or []:
        for kind in ('ce', 'pe'):
            s = x.get(kind) or {}
            if s.get('key'):
                by[s['key']] = s
    n = 0
    seq = int(snap['taken_at'].timestamp() * 1000)
    for key in keys:
        s = by.get(key)
        if not s or not (_d(s.get('bid')) or 0) > 0 or not (_d(s.get('ask')) or 0) > 0:
            continue
        db.execute("""INSERT INTO md_latest(account_id, broker_symbol, bid, ask, last, source_time, received_at, seq) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                      ON CONFLICT (account_id, broker_symbol) DO UPDATE SET bid=EXCLUDED.bid, ask=EXCLUDED.ask, last=EXCLUDED.last,
                          source_time=EXCLUDED.source_time, received_at=EXCLUDED.received_at, seq=EXCLUDED.seq
                      WHERE md_latest.source_time IS NULL OR md_latest.source_time <= EXCLUDED.source_time""",
                   (str(account_id), key, s['bid'], s['ask'], s.get('ltp'), snap['taken_at'], snap['taken_at'], seq))
        n += 1
    return n


def _slices(qty: Decimal, lot: Decimal, freeze: Decimal | None) -> list[Decimal]:
    """Whole-lot slices strictly below the freeze quantity (an order at or above it is frozen by the exchange)."""
    if not freeze or qty < freeze:
        return [qty]
    per = ((freeze - 1) / lot).to_integral_value(rounding=ROUND_DOWN) * lot
    if per <= 0:
        raise HTTPException(409, f'Freeze quantity {freeze} is below one lot ({lot}).')
    out, left = [], qty
    while left > 0:
        out.append(min(per, left))
        left -= out[-1]
    return out


def _build(db, data: BasketIn, now: datetime) -> dict:
    from . import chain
    snap = chain.latest(db, data.underlying, data.expiry)
    if not snap or not snap.get('rows'):
        raise HTTPException(409, f'No stored {data.underlying} {data.expiry} chain read with prices: read the chain first.')
    limit_s = int((db.execute('SELECT max_quote_age_seconds FROM tr_settings WHERE id').fetchone() or {}).get('max_quote_age_seconds') or 60)
    age = (now - snap['taken_at']).total_seconds()
    rows = {(Decimal(str(x['strike'])), k.upper()): x[k] for x in snap['rows'] for k in ('ce', 'pe') if x.get(k)}
    legs = sorted(enumerate(data.legs), key=lambda t: (t[1].side != 'BUY', t[0]))   # buy legs first: the margin benefit is there before the sell
    out, premium, problems = [], Decimal(0), []
    for n, (i, leg) in enumerate(legs):
        c = _contract(db, data.underlying, data.expiry, leg.strike, leg.kind)
        s = rows.get((leg.strike, leg.kind)) or {}
        bid, ask = _d(s.get('bid')), _d(s.get('ask'))
        tick = c['tick_size'] or TICKS
        if not bid or not ask:
            problems.append(f'{leg.strike.normalize():f} {leg.kind}: no bid/ask in the read')
            limit = None
        else:
            limit = _q(ask + tick * data.buffer_ticks, tick, True) if leg.side == 'BUY' else _q(max(bid - tick * data.buffer_ticks, tick), tick, False)
        qty = c['lot_size'] * leg.lots
        sl = _slices(qty, c['lot_size'], c['freeze_qty'])
        if limit:
            premium += (limit if leg.side == 'BUY' else -limit) * qty
        out.append({'n': n, 'asked_as': i, 'strike': f'{leg.strike.normalize():f}', 'kind': leg.kind, 'side': leg.side, 'lots': leg.lots,
                    'lot_size': _n(c['lot_size']), 'quantity': _n(qty), 'freeze_qty': None if c['freeze_qty'] is None else _n(c['freeze_qty']),
                    'slices': [_n(x) for x in sl], 'bid': None if bid is None else str(bid), 'ask': None if ask is None else str(ask),
                    'limit_price': None if limit is None else str(limit), 'instrument_key': c['instrument_key'], 'contract': c})
    if age > limit_s:
        problems.append(f'STALE_READ: the chain read is {int(age)} s old (limit {limit_s} s): read it again')
    single = len(data.legs) == 1
    if (data.stop_loss or data.take_profit) and not single:
        problems.append('Stop and target on the premium apply to a single call or put only.')
    if single and out[0]['limit_price']:
        px, short = Decimal(out[0]['limit_price']), data.legs[0].side == 'SELL'   # 0.97.0: a sold leg's stop is above, its target below
        if data.stop_loss and (data.stop_loss <= px if short else data.stop_loss >= px):
            problems.append(f'The stop must be {"above" if short else "below"} the entry.')
        if data.take_profit and (data.take_profit >= px if short else data.take_profit <= px):
            problems.append(f'The target must be {"below" if short else "above"} the entry.')
    xp = data.exit_plan   # 1.1.0: the basket's exit plan must agree with what it is (bought or sold) and its levels with each other
    if xp:
        if xp.debit != (premium >= 0):
            problems.append(f'The exit plan says {"debit" if xp.debit else "credit"} but this basket is a {"debit" if premium >= 0 else "credit"}.')
        if xp.stop_value is not None and xp.target_value is not None and (xp.stop_value >= xp.target_value if xp.debit else xp.stop_value <= xp.target_value):
            problems.append('The exit plan\'s stop must be ' + ('below the target (value of a debit).' if xp.debit else 'above the target (cost to close a credit).'))
    return {'snapshot_id': str(snap['id']), 'taken_at': snap['taken_at'], 'read_age_s': int(age), 'quote_age_limit_s': limit_s, 'legs': out,
            'net_premium': str(premium), 'premium_side': 'DEBIT' if premium >= 0 else 'CREDIT', 'problems': problems, 'snap': snap,
            'orders': sum(len(x['slices']) for x in out)}


def _margin(data: BasketIn, built: dict, product: str, fetch=None) -> dict:
    """Upstox's margin for the whole basket (final margin after benefit) against the available margin. Fail closed."""
    if fetch is None:
        from ..trading import brokers
        try:
            up = brokers.Upstox(data.account_id, 'margin check', 'Check the margin of an options basket')
        except brokers.NotSent as e:
            return {'ok': False, 'reason': f'MARGIN_UNKNOWN: {e}'}
        fetch = lambda method, path, body=None: up.call(method, path, body=body) if body is not None else up.call(method, path)   # noqa: E731
    try:
        m = fetch('POST', '/v2/charges/margin', {'instruments': [
            {'instrument_key': x['instrument_key'], 'quantity': int(Decimal(x['quantity'])), 'transaction_type': x['side'], 'product': product,
             'price': float(x['limit_price'] or 0)} for x in built['legs']]})
        f = fetch('GET', '/v2/user/get-funds-and-margin?segment=SEC')
        need, have = _d((m or {}).get('final_margin')), _d(((f or {}).get('equity') or {}).get('available_margin'))
    except Exception as e:  # noqa: BLE001 - no answer is not a yes
        return {'ok': False, 'reason': f'MARGIN_UNKNOWN: {str(getattr(e, "detail", e))[:200]}'}
    if need is None or have is None:
        return {'ok': False, 'reason': 'MARGIN_UNKNOWN: the broker did not return the margin or the funds'}
    return {'ok': need <= have, 'required': str(need), 'available': str(have),
            'reason': None if need <= have else f'MARGIN_SHORT: needs ₹{need}, ₹{have} available'}


def _public(built: dict) -> dict:
    return {k: v for k, v in built.items() if k != 'snap'} | {'legs': [{k: v for k, v in x.items() if k != 'contract'} for x in built['legs']]}


def preview(actor: str, data: BasketIn, now: datetime | None = None, margin_fetch=None) -> dict:
    now = now or datetime.now(timezone.utc)
    with store.transaction('read') as db:
        built = _build(db, data, now)
        product = (db.execute('SELECT upstox_product FROM tr_settings WHERE id').fetchone() or {}).get('upstox_product') or 'D'
    out = _public(built)
    if data.mode == 'BROKER':
        out['margin'] = _margin(data, built, product, margin_fetch)
        if not out['margin']['ok']:
            out['problems'] = out['problems'] + [out['margin']['reason']]
    out['can_place'] = not out['problems']
    return out


def place(actor: str, data: BasketIn, now: datetime | None = None, margin_fetch=None) -> dict:
    """Every leg and slice in one transaction through oms.place (risk for each): all pass, or nothing is placed."""
    from ..trading import oms, risk
    now = now or datetime.now(timezone.utc)
    with store.transaction('write') as db:
        db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (f'fno-basket:{data.ticket_key}',))
        prior = db.execute('SELECT * FROM fno_baskets WHERE ticket_key=%s', (data.ticket_key,)).fetchone()
        if prior:
            return {**status_of(db, dict(prior)), 'duplicate': True}
    pv = preview(actor, data, now, margin_fetch)
    if pv['problems']:
        raise HTTPException(409, {'message': 'The basket was not placed.', 'problems': pv['problems']})
    bid = uuid4()
    with store.transaction('write') as db:
        db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (f'fno-basket:{data.ticket_key}',))
        if db.execute('SELECT 1 FROM fno_baskets WHERE ticket_key=%s', (data.ticket_key,)).fetchone():
            raise HTTPException(409, 'This basket was placed a moment ago.')
        built = _build(db, data, now)
        risk.lock_book(db, data.account_id, data.mode)
        ids, rejected = [], []
        origin = {'kind': 'FNO_BASKET', 'basket_id': str(bid), 'plan_id': str(data.plan_id) if data.plan_id else None,
                  'snapshot_id': built['snapshot_id'], 'underlying': data.underlying, 'expiry': str(data.expiry)}
        for leg in built['legs']:
            iid = register(db, leg['contract'], data.account_id, actor)
            leg['instrument_id'] = iid
        publish_quotes(db, built['snap'], data.account_id)   # the read's prices are the quote the order engine and risk see
        for leg in built['legs']:
            for k, qty in enumerate(leg['slices']):
                o = oms.place(db, account_id=data.account_id, instrument_id=leg['instrument_id'], side=leg['side'], quantity=Decimal(qty),
                              order_type='LIMIT', limit_price=Decimal(leg['limit_price']), time_in_force='IOC', mode=data.mode,
                              seed=f"fno-basket:{data.ticket_key}:{leg['n']}:{k}", actor=actor, source='MANUAL', at=now,
                              stop_loss=data.stop_loss, take_profit=data.take_profit, ticket_origin={**origin, 'leg': leg['n'], 'slice': k})
                store.audit(db, actor, 'PLACE_ORDER', 'order', o['id'], None, o, data.reason or f'options basket {bid}')
                ids.append(o['id'])
                if o['state'] == 'REJECTED':
                    rejected.append(f"{leg['side']} {leg['strike']} {leg['kind']} slice {k + 1}: {'; '.join(_reasons(o.get('reasons')))}")
        if rejected:
            # all or nothing at admission: a risk refusal of any slice rolls the whole basket back (nothing was sent)
            raise _Rollback(rejected)
        req = {**_public(built), 'request': json.loads(data.model_dump_json())}
        db.execute("""INSERT INTO fno_baskets(id, ticket_key, account_id, mode, underlying, expiry, plan_id, snapshot_id, request, order_ids, created_by, exit_plan)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                   (bid, data.ticket_key, str(data.account_id), data.mode, data.underlying, data.expiry,
                    str(data.plan_id) if data.plan_id else None, built['snapshot_id'], store.Jsonb(json.loads(json.dumps(req, default=str))),
                    [UUID(str(x)) for x in ids], actor, store.Jsonb(json.loads(data.exit_plan.model_dump_json())) if data.exit_plan else None))
        store.audit(db, actor, 'PLACE_FNO_BASKET', 'fno_basket', bid, None, {'orders': len(ids), 'mode': data.mode, 'legs': len(data.legs)}, data.reason)
        out = status_of(db, dict(db.execute('SELECT * FROM fno_baskets WHERE id=%s', (bid,)).fetchone()))
    if data.mode == 'BROKER':
        from ..trading import execution
        execution.dispatch_soon()
    return out


def _reasons(r) -> list[str]:
    """oms_orders.reasons comes back as a list (JSONB) or, from older paths, as JSON text."""
    if isinstance(r, str):
        try:
            r = json.loads(r)
        except ValueError:
            return [r]
    return [str(x) for x in (r or [])]


class _Rollback(HTTPException):
    def __init__(self, reasons: list[str]):
        super().__init__(409, {'message': 'Risk refused a leg: nothing was placed.', 'problems': reasons})


def status_of(db, b: dict) -> dict:
    """The basket and each order's state; COMPLETE, WORKING, INCOMPLETE (a leg failed or did not fill while another
    filled: unwind is offered) or FAILED (nothing filled)."""
    rows = {str(r['id']): dict(r) for r in db.execute(
        'SELECT id, state, side, quantity, filled_qty, avg_fill_price, instrument_id, broker_symbol, reasons FROM oms_orders WHERE id = ANY(%s)',
        (b['order_ids'],)).fetchall()}
    orders = [rows[str(i)] for i in b['order_ids'] if str(i) in rows]
    filled = [o for o in orders if Decimal(str(o['filled_qty'] or 0)) > 0]
    open_ = [o for o in orders if o['state'] in ('APPROVED', 'SUBMITTED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING', 'UNKNOWN')]
    short = [o for o in orders if o['state'] in ('REJECTED', 'CANCELLED', 'EXPIRED') or (o['state'] == 'FILLED' and Decimal(str(o['filled_qty'])) < Decimal(str(o['quantity'])))]
    state = 'WORKING' if open_ else 'COMPLETE' if all(o['state'] == 'FILLED' for o in orders) else 'INCOMPLETE' if filled else 'FAILED'
    return {'id': str(b['id']), 'mode': b['mode'], 'account_id': str(b['account_id']), 'underlying': b['underlying'], 'expiry': b['expiry'],
            'plan_id': str(b['plan_id']) if b.get('plan_id') else None, 'created_at': b['created_at'], 'created_by': b['created_by'], 'state': state,
            'request': b['request'], 'orders': [{**o, 'id': str(o['id']), 'instrument_id': str(o['instrument_id'])} for o in orders],
            'short_legs': [str(o['id']) for o in short], 'can_unwind': state == 'INCOMPLETE', **_exit_view(db, b)}


def _exit_view(db, b: dict) -> dict:
    """1.1.0: the basket's exit plan, whether it fired, and its net value on the newest read (the level the plan watches)."""
    from . import exits
    x = db.execute('SELECT why, net_value, peak_value, created_at, order_ids FROM fno_basket_exits WHERE basket_id=%s', (str(b['id']),)).fetchone()
    out = {'exit_plan': b.get('exit_plan'), 'exit': None if not x else {**dict(x), 'order_ids': [str(i) for i in x['order_ids']]}, 'value_now': None}
    if b.get('exit_plan') and not x:
        snap = db.execute('SELECT taken_at, rows FROM oc_snapshots WHERE underlying=%s AND expiry=%s ORDER BY taken_at DESC LIMIT 1', (b['underlying'], b['expiry'])).fetchone()
        legs = exits._legs(b)
        v = exits.value_of(legs, snap['rows'] or []) if snap and legs else None
        out['value_now'] = None if v is None else str((v if b['exit_plan'].get('debit') else -v).quantize(Decimal('0.05')))
    return out


def baskets(limit: int = 30) -> list[dict]:
    with store.transaction('read') as db:
        return [status_of(db, dict(b)) for b in db.execute('SELECT * FROM fno_baskets ORDER BY created_at DESC LIMIT %s', (limit,)).fetchall()]


def unwind(actor: str, basket_id: UUID, reason: str) -> dict:
    """Close the filled legs of an incomplete basket through the order engine (risk-checked, idempotent per basket): sold legs are
    bought back first, then bought legs sold. Never resends a leg; an UNKNOWN order must be resolved first."""
    from ..trading import oms
    with store.transaction('read') as db:
        b = db.execute('SELECT * FROM fno_baskets WHERE id=%s', (str(basket_id),)).fetchone()
        if not b:
            raise HTTPException(404, 'Basket not found.')
        st = status_of(db, dict(b))
    if st['state'] != 'INCOMPLETE':
        raise HTTPException(409, f"Only an incomplete basket is unwound (this one is {st['state']}).")
    if any(o['state'] == 'UNKNOWN' for o in st['orders']):
        raise HTTPException(409, 'An order of this basket has an unknown outcome: resolve it first (Execution › Orders).')
    from . import exits
    done = []
    # 1.2.0: only this basket's own filled quantity, sold legs bought back first (flatten closed the whole instrument)
    for iid, own in sorted(exits.basket_net(st).items(), key=lambda kv: kv[1] > 0):
        key = hashlib.sha256(f"unwind:{basket_id}:{iid}".encode()).hexdigest()[:32]
        try:
            o = exits.close_leg(actor, st['account_id'], iid, own, st['mode'], f'flatten:{key}', reason or f'unwind options basket {basket_id}')
            if o:
                done.append({'orders': [o], 'state': o['state']})
        except HTTPException as e:
            done.append({'instrument_id': iid, 'error': e.detail})
    return {'basket_id': str(basket_id), 'closes': done}
