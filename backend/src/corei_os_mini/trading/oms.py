"""Order engine (Stage 7 · Execution intelligence): the single owner of order state.

Why it exists: an order must never be sent twice, never be lost, and always say what happened to it. One module
owns the state machine; everything else asks it.
Purpose: place an order (idempotent client order ID, risk check, adapter), move it through its states with an
append-only event per change, record fills and hand them to the portfolio in the same transaction, cancel, expire,
match working paper limit orders against live prices, and resolve an order whose outcome is UNKNOWN.
States: NEW → APPROVED | REJECTED; APPROVED → SUBMITTED → ACKNOWLEDGED → PARTIALLY_FILLED → FILLED;
ACKNOWLEDGED/PARTIALLY_FILLED → CANCEL_PENDING → CANCELLED; → EXPIRED; SUBMITTED/ACKNOWLEDGED/CANCEL_PENDING →
UNKNOWN (no answer from the broker) → resolved by a query or an operator, never by sending again.
ACKNOWLEDGED/PARTIALLY_FILLED → REPLACE_PENDING (an amendment of a real order, FIX OrdStatus E) → back to
ACKNOWLEDGED/PARTIALLY_FILLED with the new terms (accepted) or the old ones (refused). While pending, the order keeps
its original terms (fills arrive on them), the requested terms wait in pending_replace, and nothing else is amended
or cancelled; with no answer it is looked up or resolved by an operator, never amended again blindly.
Adapters: PAPER (fills at the live bid/ask plus slippage in ticks; limit and stop orders when the price trades
through). BROKER orders stop at APPROVED here (held for a second person when four-eyes applies) and the dispatcher
(trading.execution) sends them outside this transaction, so SUBMITTED is on record before anything leaves COREI.
Must never: bypass risk, re-send an order whose outcome is unknown, change an event, or use floating point for a
price or quantity.
Dependencies: trading.common, trading.risk, trading.portfolio, config_store. Consumers: trading.signals (intents),
trading.runtime (matching, expiry), trading_api (tickets, cancel, resolve).
Architectural position: Stage 7, after risk.
"""
from __future__ import annotations

import functools
import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import config_store as store
from ..md import markets
from ..access import context as _access
from . import legs as _legs, portfolio, risk
from .common import D, ZERO, deployments, instrument, pinned_quote, quantize, quote, require_trading_account, settings, trading_symbol

OPEN = ('APPROVED', 'SUBMITTED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING', 'UNKNOWN')
TRANSITIONS = {
    'NEW': {'APPROVED', 'REJECTED'},
    'APPROVED': {'SUBMITTED', 'REJECTED'},
    'SUBMITTED': {'ACKNOWLEDGED', 'REJECTED', 'FILLED', 'PARTIALLY_FILLED', 'UNKNOWN', 'CANCELLED', 'EXPIRED'},
    'ACKNOWLEDGED': {'PARTIALLY_FILLED', 'FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING', 'EXPIRED', 'UNKNOWN', 'CANCELLED'},
    'PARTIALLY_FILLED': {'PARTIALLY_FILLED', 'FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING', 'EXPIRED', 'UNKNOWN', 'CANCELLED'},
    # Fills during a pending amendment keep it pending (FIX precedence); the broker's answer returns it to working.
    'REPLACE_PENDING': {'REPLACE_PENDING', 'ACKNOWLEDGED', 'PARTIALLY_FILLED', 'FILLED', 'CANCELLED', 'EXPIRED', 'REJECTED'},
    'CANCEL_PENDING': {'CANCELLED', 'FILLED', 'PARTIALLY_FILLED', 'UNKNOWN', 'ACKNOWLEDGED', 'EXPIRED'},
    'UNKNOWN': {'FILLED', 'PARTIALLY_FILLED', 'CANCELLED', 'REJECTED', 'ACKNOWLEDGED', 'EXPIRED'},
}


def _engine(fn):
    """1.48.0 (AC-01): the order engine acts for the whole organisation. A member limited to named accounts places an
    order only after require_trading_account allowed that account; from there the risk check adds up the organisation's
    other books and a fill may place a follower's order, so the member's row limit is lifted for the call and put back."""
    @functools.wraps(fn)
    def inner(db, *args, **kwargs):
        with _access.engine(db):
            return fn(db, *args, **kwargs)
    return inner


OUTCOME_WORDS = {'REFUSED': 'refused by the risk check', 'HELD': 'held for a second person', 'ACCEPTED': 'accepted, waiting to be sent',
                 'SENT': 'sent and working', 'PARTIAL': 'partly filled', 'FILLED': 'filled', 'UNKNOWN': 'outcome unknown: being looked up',
                 'ENDED': 'ended without a fill'}


def outcome(order: dict) -> dict:
    """The one word for what became of an order, the same at every place a person starts one (1.48.0, EX-05):
    REFUSED, HELD, ACCEPTED, SENT, PARTIAL, FILLED, UNKNOWN or ENDED, with its plain text and the order to open."""
    s = order.get('state')
    word = ('REFUSED' if s == 'REJECTED' else 'HELD' if s == 'APPROVED' and order.get('hold_for_approval') else 'ACCEPTED' if s in ('NEW', 'APPROVED')
            else 'SENT' if s in ('SUBMITTED', 'ACKNOWLEDGED', 'CANCEL_PENDING', 'REPLACE_PENDING') else 'PARTIAL' if s == 'PARTIALLY_FILLED'
            else 'FILLED' if s == 'FILLED' else 'UNKNOWN' if s == 'UNKNOWN' else 'ENDED')
    reasons = order.get('reasons')
    if isinstance(reasons, str):
        try:
            reasons = json.loads(reasons)
        except ValueError:
            reasons = [reasons]
    return {'word': word, 'text': OUTCOME_WORDS[word], 'order_id': str(order['id']) if order.get('id') else None, 'state': s,
            'client_order_id': order.get('client_order_id'), 'reasons': list(reasons or []) if word == 'REFUSED' else []}


def outcomes(orders: list[dict]) -> dict:
    """A batch in one truthful line: how many of each word, and never "placed" when every order was refused."""
    each = [outcome(o) for o in orders]
    count: dict[str, int] = {}
    for x in each:
        count[x['word']] = count.get(x['word'], 0) + 1
    order = ('FILLED', 'PARTIAL', 'SENT', 'ACCEPTED', 'HELD', 'UNKNOWN', 'REFUSED', 'ENDED')
    text = ' · '.join(f"{count[w]} {OUTCOME_WORDS[w]}" for w in order if count.get(w))
    return {'orders': each, 'count': count, 'text': text or 'no order',
            'all_refused': bool(each) and count.get('REFUSED', 0) == len(each)}


def client_order_id(seed: str) -> str:
    """Stable ID from what the order is for (an intent, or a ticket's own key): the same seed is the same order."""
    return 'C' + hashlib.sha256(seed.encode()).hexdigest()[:31].upper()


def _move(db, order: dict, to: str, actor: str, detail: dict | None = None, **fields) -> dict:
    if to not in TRANSITIONS.get(order['state'], set()):
        raise HTTPException(409, f"An order in {order['state']} cannot become {to}.")
    if order['state'] == 'REPLACE_PENDING' and to != 'REPLACE_PENDING' and 'pending_replace' not in fields:
        fields['pending_replace'] = None   # the order closed while its amendment waited: the amendment is moot
        detail = {**(detail or {}), 'replace': 'ABANDONED: the order closed first'}
    sets = ', '.join([f'{k}=%s' for k in fields] + ['state=%s', 'version=version+1', 'updated_at=now()'])
    row = db.execute(f'UPDATE oms_orders SET {sets} WHERE id=%s RETURNING *', (*fields.values(), to, str(order['id']))).fetchone()
    db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,%s,%s,%s,%s)',
               (str(order['id']), order['state'], to, json.dumps(detail or {}, default=str), actor))
    return dict(row)


@_engine
def _fill(db, order: dict, qty: Decimal, price: Decimal, q: dict | None, actor: str, at: datetime, deal_id: str | None = None,
          detail: dict | None = None, *, copy_to_followers: bool = True) -> dict:
    """One fill: the position in the same transaction, then the order's state. A broker deal is applied once (its ticket)."""
    ins = instrument(db, order['instrument_id'])
    if deal_id is not None and db.execute('SELECT 1 FROM oms_fills WHERE account_id=%s AND broker_deal_id=%s',
                                          (str(order['account_id']), str(deal_id))).fetchone():
        return order
    arrival = (D(order['decision_ask']) if order['side'] == 'BUY' else D(order['decision_bid'])) if order.get('decision_bid') is not None else None
    ref = (q['ask'] if order['side'] == 'BUY' else q['bid']) if q else arrival
    slip = ((price - ref) if order['side'] == 'BUY' else (ref - price)) if ref is not None else None
    latency = int((at - order['submitted_at']).total_seconds() * 1000) if order.get('submitted_at') else None
    # 1.40.5: latency_ms is a 32-bit column (about 24.8 days). A limit order filled later than that, or a fill stamped
    # before the order was sent (clock skew), failed the whole fill write with "integer out of range"; such a value is
    # not a latency, so it is left empty and the fill is recorded.
    if latency is not None and not 0 <= latency <= 2_147_483_647:
        latency = None
    fill = {'id': uuid4(), 'order_id': order['id'], 'deployment_id': order.get('deployment_id'), 'account_id': order['account_id'],
            'instrument_id': order['instrument_id'], 'side': order['side'], 'quantity': qty, 'price': price, 'mode': order['mode'], 'at': at,
            'stop_loss': order.get('stop_loss'), 'take_profit': order.get('take_profit')}
    if order['mode'] == 'PAPER':   # a paper account's costs (commission per lot, % of value, minimum), in quote currency
        from . import paper
        fill['commission'] = paper.commission(db, order['account_id'], ins, qty, price)
    realised = portfolio.apply_fill(db, fill)
    db.execute('INSERT INTO oms_fills(id, order_id, deployment_id, account_id, instrument_id, side, quantity, price, quote_bid, quote_ask, slippage, '
               'realised_pnl, currency, mode, at, broker_deal_id, latency_ms, arrival_price, commission) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
               (fill['id'], str(order['id']), str(order['deployment_id']) if order.get('deployment_id') else None, str(order['account_id']),
                str(order['instrument_id']), order['side'], qty, price, q and q['bid'], q and q['ask'], slip, realised,
                ins.get('quote_currency') or 'USD', order['mode'], at, str(deal_id) if deal_id is not None else None, latency, arrival,
                fill.get('commission') or Decimal(0)))
    _legs.on_fill(db, order, fill)   # 1.48.0 (EX-04): which entry this fill opened or reduced, and why
    filled = D(order['filled_qty']) + qty
    if filled > D(order['quantity']):
        # The broker reports more than the order asked for. The exposure is real, so it is booked (never dropped), and
        # the excess stays an open break with its evidence in this same transaction until a person reviews it.
        excess = filled - D(order['quantity'])
        db.execute("INSERT INTO pt_breaks(id, account_id, kind, key, instrument_id, corei_value, broker_value, difference, detail) "
                   "VALUES (%s,%s,'ORDER_STATE',%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                   (uuid4(), str(order['account_id']), f"overfill:{order['id']}:{deal_id or fill['id']}", str(order['instrument_id']),
                    format(D(order['quantity']).normalize(), 'f'), format(filled.normalize(), 'f'), format(excess.normalize(), 'f'),
                    json.dumps({'note': 'fills above the order quantity', 'order_id': str(order['id']), 'deal': deal_id, 'fill_id': str(fill['id'])})))
        _alert(db, 'CRITICAL', 'Fill above the order quantity', f"Order {order['client_order_id']}: ordered {order['quantity']}, filled {filled}.",
               {'order_id': order['id'], 'account_id': order['account_id']})
    avg = price if not D(order['filled_qty']) else (D(order['avg_fill_price']) * D(order['filled_qty']) + price * qty) / filled
    to = 'FILLED' if filled >= D(order['quantity']) else 'REPLACE_PENDING' if order['state'] == 'REPLACE_PENDING' else 'PARTIALLY_FILLED'
    out = _move(db, order, to, actor, {'fill_qty': str(qty), 'price': str(price), 'slippage': str(slip) if slip is not None else None,
                                       'fill_quote': q,
                                       'realised_pnl': str(realised), 'deal': deal_id, **(detail or {})}, filled_qty=filled,
                avg_fill_price=quantize(avg, D(ins.get('tick_size')) / 1000), **({'completed_at': at} if to == 'FILLED' else {}))
    if not copy_to_followers:
        return out
    try:
        from . import copytrade
        copytrade.on_fill(db, out, fill)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - a follower's problem never undoes the master's fill; copytrade alerts itself
        pass
    return out


def _paper_price(db, order: dict, q: dict) -> Decimal:
    ins = instrument(db, order['instrument_id'])
    tick = D(ins.get('tick_size')) or Decimal('0.00001')
    from . import paper
    own = paper.slippage_ticks(db, order['account_id'])
    slip = tick * int(own if own is not None else (settings(db).get('paper_slippage_ticks') or 0))
    return (q['ask'] + slip) if order['side'] == 'BUY' else (q['bid'] - slip)


def _expiry(db, ins: dict, tif: str, at: datetime, q: dict | None) -> datetime | None:
    if tif != 'DAY':
        return None
    market = markets.market_for(ins.get('market'), q['broker_symbol'] if q else '', '', ins.get('asset_class') or '')
    nxt = markets.next_change(market, at) if market else None
    if nxt and nxt['event'] == 'closes':
        return datetime.fromisoformat(nxt['at'])
    return at + timedelta(hours=24)


@_engine
def place(db, *, account_id, instrument_id, side: str, quantity: Decimal, order_type: str = 'MARKET', limit_price: Decimal | None = None,
          time_in_force: str = 'GTC', mode: str = 'PAPER', deployment: dict | None = None, intent_id=None, seed: str, actor: str,
          source: str = 'MANUAL', flatten: bool = False, at: datetime | None = None, data_source: tuple | None = None,
          stop_price: Decimal | None = None, stop_loss: Decimal | None = None, take_profit: Decimal | None = None,
          routing: dict | None = None, copy_of=None, ticket_origin: dict | None = None, paper_quote: dict | None = None,
          good_till: datetime | None = None) -> dict:
    """Create the order, run the risk check, and (paper) execute — all in the caller's transaction. A BROKER order stops
    at APPROVED: the dispatcher sends it after this transaction commits.
    good_till (1.47.0, EX-07): the order's own end, separate from its time in force — the earlier of the two applies.
    A paper order expires then; a broker order is not sent after it and a working one is cancelled at the broker."""
    at = at or datetime.now(timezone.utc)
    require_trading_account(db, actor, account_id)
    from ..access import people as _people   # 1.35.0: what this person's page allows (live accounts, markets)
    if not flatten:   # closing a position always passes (risk reduction)
        _people.org_may_place(db, account_id)
        _people.person_may_place(db, actor, account_id, instrument_id, quantity=quantity, price=limit_price or stop_price, at=at)
    cid = client_order_id(seed)
    existing = db.execute('SELECT * FROM oms_orders WHERE client_order_id=%s', (cid,)).fetchone()
    if existing:
        return {**store.clean(existing), 'duplicate': True}  # idempotent: never a second order for the same intent or ticket
    ins = instrument(db, instrument_id)
    if not ins:
        raise HTTPException(404, 'Instrument not found.')
    q = paper_quote if paper_quote is not None else quote(db, account_id, instrument_id, data_source)
    tick = D(ins.get('tick_size')) or Decimal('0.00001')
    terms = {'account_id': str(account_id), 'instrument_id': str(instrument_id), 'side': side, 'quantity': quantity,
             'order_type': order_type, 'time_in_force': time_in_force, 'mode': mode, 'reduce_only': flatten,
             **{k: quantize(v, tick) if v else None for k, v in
                {'limit_price': limit_price, 'stop_price': stop_price, 'stop_loss': stop_loss, 'take_profit': take_profit}.items()}}
    order = dict(db.execute("""INSERT INTO oms_orders(id, client_order_id, intent_id, deployment_id, account_id, instrument_id, broker_symbol, side, order_type,
                               time_in_force, quantity, limit_price, mode, reduce_only, state, decision_bid, decision_ask, expires_at, source, created_by,
                               stop_price, stop_loss, take_profit, routing, copy_of, adapter, broker_tag, ticket_origin, decision_quote, submitted_terms)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'NEW',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                            (uuid4(), cid, str(intent_id) if intent_id else None, str(deployment['id']) if deployment else None, str(account_id),
                             str(instrument_id), trading_symbol(db, account_id, instrument_id), side, order_type, time_in_force, quantity,
                             terms['limit_price'], mode, flatten, q and q['bid'], q and q['ask'],
                             min((t for t in (_expiry(db, ins, time_in_force, at, q), good_till) if t), default=None), source, actor, terms['stop_price'],
                             terms['stop_loss'], terms['take_profit'],
                             json.dumps(routing, default=str) if routing else None, str(copy_of) if copy_of else None,
                             'PAPER' if mode == 'PAPER' else None, None if mode == 'PAPER' else cid[:20],
                             json.dumps(ticket_origin) if ticket_origin else None, json.dumps(q, default=str) if q else None,
                             json.dumps(terms, default=str))).fetchone())
    db.execute("INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,NULL,'NEW',%s,%s)",
               (str(order['id']), json.dumps({'quote': {'bid': str(q['bid']), 'ask': str(q['ask']), 'source': q['source']} if q else None}), actor))
    verdict = risk.check(db, order, deployment, at, q, flatten=flatten, phase='PROTECT' if source == 'PROTECT' and mode == 'PAPER' else 'ADMIT')
    if not verdict['approved']:
        order = _move(db, order, 'REJECTED', 'risk', {'reasons': verdict['reasons'], 'inputs': verdict['inputs']}, reasons=json.dumps(verdict['reasons']))
        _alert(db, 'WARNING', f"Order refused: {ins.get('symbol')} {side} {quantity.normalize()}", '; '.join(verdict['reasons'])[:1500],
               {'order_id': order['id'], 'account_id': order['account_id'], 'symbol': ins.get('symbol')})
        return store.clean(order)
    if mode != 'PAPER':
        hold = _four_eyes(db, order, source)
        order = _move(db, order, 'APPROVED', 'risk', {'inputs': verdict['inputs'], 'adapter': verdict['inputs'].get('adapter'),
                                                      'held_for_approval': hold}, adapter=verdict['inputs'].get('adapter'), hold_for_approval=hold)
        if hold:
            _alert(db, 'WARNING', f"Order waits for a second person: {ins.get('symbol')} {side} {quantity.normalize()}",
                   'A LIVE order needs a Risk approver other than the person who placed it (Execution › Orders › Waiting).',
                   {'order_id': order['id'], 'account_id': order['account_id'], 'symbol': ins.get('symbol')})
        return store.clean(order)
    order = _move(db, order, 'APPROVED', 'risk', {'inputs': verdict['inputs']})
    order = _move(db, order, 'SUBMITTED', 'paper', {'adapter': 'PAPER'}, submitted_at=at)
    order = _move(db, order, 'ACKNOWLEDGED', 'paper', {}, acknowledged_at=at)
    if order_type == 'MARKET':
        order = _fill(db, order, quantity, _paper_price(db, order, q), q, 'paper', at)
    else:
        if _triggered(order, q):
            order = _fill(db, order, quantity, _paper_price(db, order, q) if order_type == 'STOP' else (q['ask'] if side == 'BUY' else q['bid']), q, 'paper', at)
        elif time_in_force == 'IOC':
            order = _move(db, order, 'CANCELLED', 'paper', {'reason': 'IOC: not marketable on arrival'})
    return store.clean(order)


def _triggered(order: dict, q: dict) -> bool:
    """A working paper order trades: a limit when the price reaches it, a stop when the price passes it."""
    if order['order_type'] == 'LIMIT':
        limit = D(order['limit_price'])
        return q['ask'] <= limit if order['side'] == 'BUY' else q['bid'] >= limit
    if order['order_type'] == 'STOP':
        stop = D(order['stop_price'])
        return q['ask'] >= stop if order['side'] == 'BUY' else q['bid'] <= stop
    return True


def _four_eyes(db, order: dict, source: str) -> bool:
    """LIVE orders wait for a second person: manual tickets (setting MANUAL) or every order (ALL). Flattens never wait."""
    rule = settings(db).get('live_four_eyes') or 'MANUAL'
    if rule == 'OFF' or source == 'FLATTEN':
        return False
    env = db.execute('SELECT c.environment FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s',
                     (str(order['account_id']),)).fetchone()
    return bool(env) and env['environment'] == 'LIVE' and (rule == 'ALL' or source == 'MANUAL')


def release(actor: str, order_id: UUID, reason: str) -> dict:
    """The second person lets a held LIVE order go to the broker (never the person who placed it)."""
    with store.transaction('write') as db:
        o = db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (order_id,)).fetchone()
        if not o:
            raise HTTPException(404, 'Order not found.')
        o = dict(o)
        require_trading_account(db, actor, o['account_id'])
        if o['state'] != 'APPROVED' or not o['hold_for_approval']:
            raise HTTPException(409, 'This order is not waiting for approval.')
        from .. import platform_mode
        if not platform_mode.second_person_ok(db, o['created_by'], actor):
            raise HTTPException(403, 'Four-eyes: the person who placed the order cannot release it.')
        row = db.execute('UPDATE oms_orders SET hold_for_approval=false, released_by=%s, released_at=now(), version=version+1 WHERE id=%s RETURNING *',
                         (actor, str(order_id))).fetchone()
        db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,%s,%s,%s,%s)',
                   (str(order_id), 'APPROVED', 'APPROVED', json.dumps({'released': True, 'reason': reason}), actor))
        store.audit(db, actor, 'RELEASE_LIVE_ORDER', 'order', order_id, store.clean(o), store.clean(row), reason)
        return store.clean(row)


def _api_order_event(db, actor: str, o: dict) -> None:
    """0.76.0: an integration's order event is queued in the transaction that records the order (outbox), with the
    same stable id the gateway uses — a crash after commit cannot lose it, a retry cannot double it."""
    from ..integration import webhooks
    cl = db.execute("SELECT id FROM int_clients WHERE 'api:' || code = %s", (actor,)).fetchone()
    if not cl:
        return
    event = 'order.rejected' if o.get('state') == 'REJECTED' else 'order.submitted'
    with db.transaction():   # savepoint: a webhook problem never stops an order
        ins = db.execute('SELECT symbol FROM cfg_instruments WHERE id=%s', (str(o['instrument_id']),)).fetchone()
        acc = db.execute('SELECT code FROM cfg_accounts WHERE id=%s', (str(o['account_id']),)).fetchone()
        webhooks.emit(db, event, {'order_id': str(o['id']), 'state': o.get('state'), 'account': acc and acc['code'],
                                  'instrument': ins and ins['symbol'], 'side': o.get('side'), 'quantity': str(o.get('quantity')),
                                  'mode': 'PAPER' if o.get('mode') == 'PAPER' else 'DEMO'},
                      client_id=cl['id'], event_id=webhooks.transition_id(event, str(o['id'])))


def _alert(db, severity: str, title: str, body: str, refs: dict | None = None) -> None:
    try:
        from .. import alerts
        alerts.enqueue(db, 'TRADING', severity, title, body, refs)
    except Exception:  # noqa: BLE001 - never stop an order path for an alert
        pass


def _decision_quote(db, order: dict) -> dict | None:
    if order.get('decision_quote'):
        return order['decision_quote']
    old = db.execute("SELECT inputs->'quote' AS quote FROM risk_decisions WHERE order_id=%s AND approved ORDER BY at LIMIT 1",
                     (order['id'],)).fetchone()
    return old['quote'] if old else None


def _match_blocked(db, order: dict, reasons: list[str], inputs: dict | None = None) -> None:
    prior = db.execute('SELECT detail FROM oms_order_events WHERE order_id=%s ORDER BY id DESC LIMIT 1',
                       (order['id'],)).fetchone()
    if prior and prior['detail'].get('match_blocked') == reasons:
        return
    db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,%s,%s,%s,%s)',
               (order['id'], order['state'], order['state'], json.dumps({'match_blocked': reasons, 'inputs': inputs}, default=str), 'paper'))


def match(db, now: datetime) -> dict:
    """Working paper limit and stop orders: fill when the live price reaches them; expire DAY orders at the market close."""
    filled = expired = 0
    for o in db.execute("SELECT * FROM oms_orders WHERE mode='PAPER' AND state IN ('ACKNOWLEDGED','PARTIALLY_FILLED') "
                        "ORDER BY account_id, created_at, id FOR UPDATE SKIP LOCKED").fetchall():
        o = dict(o)
        if o['expires_at'] and o['expires_at'] <= now:
            _move(db, o, 'EXPIRED', 'paper', {'reason': 'time in force ended'})
            if o.get('source') == 'COCKPIT':   # 1.47.0 (EX-09): the plan's history says what became of its order
                from . import cockpit
                cockpit.order_note(db, o, 'ORDER_ENDED', f"the paper order ended at {o['expires_at']:%d %b %H:%M} UTC without filling")
            expired += 1
            continue
        if o['order_type'] not in ('LIMIT', 'STOP'):
            continue
        dep = next(iter(deployments(db, None, o['deployment_id'])), None) if o['deployment_id'] else None
        if dep and dep['status'] != 'ACTIVE' and not o['reduce_only']:
            _match_blocked(db, o, ['DEPLOYMENT_NOT_ACTIVE: the deployment is paused or inactive'])
            continue
        q = pinned_quote(db, o['account_id'], o['instrument_id'], _decision_quote(db, o), dep)
        if not q:
            _match_blocked(db, o, ['QUOTE_SOURCE_UNAVAILABLE: the original account and symbol must have a valid market quote'])
            continue
        if _triggered(o, q):
            remaining = D(o['quantity']) - D(o['filled_qty'])
            verdict = risk.check(db, {**o, 'quantity': remaining}, dep, now, q, flatten=o['reduce_only'], phase='MATCH')
            if not verdict['approved']:
                _match_blocked(db, o, verdict['reasons'], verdict['inputs'])
                continue
            price = _paper_price(db, o, q) if o['order_type'] == 'STOP' else (q['ask'] if o['side'] == 'BUY' else q['bid'])
            _fill(db, o, remaining, price, q, 'paper', now, detail={'match_risk': verdict['inputs']})
            filled += 1
    return {'filled': filled, 'expired': expired}


def protect(db, now: datetime) -> dict:
    """Protective exits COREI watches itself: every paper position, and real positions on brokers that do not hold the
    stop (Upstox). MT5 holds them at the broker (sent with the order) and its exits are booked from its deals.
    A level touched → a market order that closes for its own book, allowed through a kill switch.
    1.48.0 (EX-04): a position whose entries are tracked as legs is closed leg by leg, each at its own stop and target
    and for its own remaining quantity; a position without legs (opened before 1.48.0) closes whole, as before."""
    from . import brokers
    closed = 0
    rows = db.execute('SELECT p.*, d.strategy_id FROM pf_positions p LEFT JOIN cfg_deployments d ON d.id=p.deployment_id '
                      'WHERE p.quantity <> 0 AND (p.stop_loss IS NOT NULL OR p.take_profit IS NOT NULL) '
                      'ORDER BY p.account_id, p.mode, p.id').fetchall()
    for r in rows:
        paper = r['mode'] == 'PAPER'
        if not paper and brokers.capability(db, r['account_id']).get('wanted') == 'MT5_BRIDGE':
            continue
        dep = next(iter(deployments(db, None, r['deployment_id'])), None) if r['deployment_id'] else None
        if paper:
            risk.lock_book(db, r['account_id'], 'PAPER')
            r = db.execute('SELECT * FROM pf_positions WHERE id=%s AND quantity <> 0 '
                           'AND (stop_loss IS NOT NULL OR take_profit IS NOT NULL)', (r['id'],)).fetchone()
            if not r:
                continue
        long = D(r['quantity']) > 0
        tracked = _legs.open_legs(db, r['account_id'], r['instrument_id'], r['mode'], r['deployment_id'], lock=True)
        units = [{'leg': leg, 'stop': leg['stop_loss'], 'take': leg['take_profit'], 'quantity': D(leg['remaining'])} for leg in tracked
                 if leg['side'] == ('BUY' if long else 'SELL') and (leg['stop_loss'] is not None or leg['take_profit'] is not None)]
        if not tracked:
            units = [{'leg': None, 'stop': r['stop_loss'], 'take': r['take_profit'], 'quantity': abs(D(r['quantity']))}]
        available = abs(D(r['quantity']))
        for unit in units:
            leg = unit['leg']
            if available <= 0:
                break
            if paper:
                if leg:
                    opening = db.execute('SELECT * FROM oms_orders WHERE id=%s', (str(leg['order_id']),)).fetchone()
                else:
                    opening = db.execute("""SELECT o.* FROM oms_fills f JOIN oms_orders o ON o.id=f.order_id
                                           WHERE f.account_id=%s AND f.instrument_id=%s AND f.mode='PAPER'
                                             AND f.deployment_id IS NOT DISTINCT FROM %s AND f.at=%s AND f.side=%s
                                           ORDER BY o.created_at, o.id LIMIT 1""",
                                         (r['account_id'], r['instrument_id'], r['deployment_id'], r['opened_at'], 'BUY' if long else 'SELL')).fetchone()
                q = pinned_quote(db, r['account_id'], r['instrument_id'], _decision_quote(db, opening), dep) if opening else None
            else:
                q = quote(db, r['account_id'], r['instrument_id'])
            if not q:
                continue
            if paper:
                ins = instrument(db, r['instrument_id'])
                market = markets.market_for(ins.get('market'), q['broker_symbol'], '', ins.get('asset_class') or '')
                max_age = int(settings(db).get('max_quote_age_seconds') or 60)
                from . import reference   # 1.26.0 (CR-21): exchange holidays too, not only the weekday session
                if not reference.is_open(db, market, now, r['instrument_id']) or risk.paper_quote_problem(db, q, now, max_age):
                    continue
            px = q['bid'] if long else q['ask']
            hit = why = None
            # The stop is checked first: when one price satisfies both, the cautious reading is the loss.
            if unit['stop'] is not None and ((long and px <= D(unit['stop'])) or (not long and px >= D(unit['stop']))):
                hit, why = f"stop-loss {D(unit['stop']).normalize()} touched at {px}", 'STOP_LOSS'
            elif unit['take'] is not None and ((long and px >= D(unit['take'])) or (not long and px <= D(unit['take']))):
                hit, why = f"take-profit {D(unit['take']).normalize()} touched at {px}", 'TAKE_PROFIT'
            if not hit:
                continue
            if db.execute('SELECT 1 FROM oms_orders WHERE account_id=%s AND instrument_id=%s AND deployment_id IS NOT DISTINCT FROM %s '
                          'AND mode=%s AND state = ANY(%s)' + (' AND reduce_only' if paper else ''),
                          (r['account_id'], r['instrument_id'], r['deployment_id'], r['mode'], list(OPEN))).fetchone():
                break  # a close is already on its way
            quantity = min(unit['quantity'], available)
            seed = (f"protect:leg:{leg['id']}:{now:%Y%m%d%H%M}" if leg else
                    f"protect:{r['id']}:{r['opened_at'].isoformat() if r['opened_at'] else ''}:{now:%Y%m%d%H%M}")
            origin = {'kind': 'PROTECT', 'reason': why, **({'leg_id': str(leg['id']), 'opening_order_id': str(leg['order_id'])} if leg else {})}
            o = place(db, account_id=r['account_id'], instrument_id=r['instrument_id'], side='SELL' if long else 'BUY', quantity=quantity,
                      mode=r['mode'], deployment=dep, seed=seed, actor='protect', source='PROTECT', flatten=True, at=now,
                      paper_quote=q if paper else None, ticket_origin=origin)
            if not o.get('duplicate'):
                db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,%s,%s,%s,%s)',
                           (str(o['id']), o['state'], o['state'], json.dumps({'reason': hit, **({'leg_id': str(leg['id'])} if leg else {})}), 'protect'))
                if o['state'] != 'REJECTED':
                    closed += 1
                    available -= D(o.get('filled_qty') or 0) if paper else quantity
    return {'protective_exits': closed}


def cancel(actor: str, order_id: UUID, reason: str) -> dict:
    with store.transaction('write') as db:
        o = db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (order_id,)).fetchone()
        if not o:
            raise HTTPException(404, 'Order not found.')
        o = dict(o)
        require_trading_account(db, actor, o['account_id'])
        if o['state'] == 'APPROVED' and o['mode'] == 'BROKER':  # not sent yet (or held for approval): nothing at the broker
            row = db.execute("UPDATE oms_orders SET state='CANCELLED', hold_for_approval=false, version=version+1, updated_at=now() WHERE id=%s RETURNING *",
                             (str(order_id),)).fetchone()
            db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,%s,%s,%s,%s)',
                       (str(order_id), 'APPROVED', 'CANCELLED', json.dumps({'reason': reason, 'sent': False}), actor))
            store.audit(db, actor, 'CANCEL_ORDER', 'order', order_id, store.clean(o), store.clean(row), reason)
            return store.clean(row)
        if o['state'] == 'REPLACE_PENDING':
            raise HTTPException(409, 'An amendment of this order is waiting for the broker: cancel it once that is known (or resolve the amendment).')
        if o['state'] not in ('ACKNOWLEDGED', 'PARTIALLY_FILLED') and not (o['state'] == 'SUBMITTED' and o['mode'] == 'PAPER'):
            raise HTTPException(409, f"A {o['state'].lower().replace('_', ' ')} order cannot be cancelled"
                                + (' now: its outcome at the broker is not known yet.' if o['state'] in ('SUBMITTED', 'UNKNOWN') else '.'))
        if o['state'] == 'SUBMITTED':
            return store.clean(_move(db, o, 'CANCELLED', actor, {'reason': reason}))
        o = _move(db, o, 'CANCEL_PENDING', actor, {'reason': reason})
        store.audit(db, actor, 'CANCEL_ORDER', 'order', order_id, None, store.clean(o), reason)
        if o['mode'] == 'PAPER':
            o = _move(db, o, 'CANCELLED', 'paper', {'reason': reason})
            return store.clean(o)
    from . import execution  # outside the transaction: CANCEL_PENDING is on record before the broker is asked
    return execution.cancel_at_broker(actor, order_id)


class ModifyIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    limit_price: Decimal | None = Field(None, gt=0, max_digits=38, decimal_places=12)
    stop_price: Decimal | None = Field(None, gt=0, max_digits=38, decimal_places=12)
    stop_loss: Decimal | None = Field(None, ge=0, max_digits=38, decimal_places=12)     # 0 removes it
    take_profit: Decimal | None = Field(None, ge=0, max_digits=38, decimal_places=12)
    quantity: Decimal | None = Field(None, gt=0, max_digits=38, decimal_places=12)      # paper only; smaller, never below what is filled
    reason: str = Field(min_length=5, max_length=500)


MODIFIABLE = ('ACKNOWLEDGED', 'PARTIALLY_FILLED')


def _modified(db, o: dict, changes: dict, actor: str, reason: str, at_broker: dict | None = None) -> dict:
    """Write the new terms and an event (the state is unchanged: the same order, amended)."""
    sets = ', '.join([f'{k}=%s' for k in changes] + ['version=version+1', 'updated_at=now()'])
    row = dict(db.execute(f'UPDATE oms_orders SET {sets} WHERE id=%s RETURNING *', (*changes.values(), str(o['id']))).fetchone())
    txt = lambda v: None if v is None else format(D(v).normalize(), 'f')  # noqa: E731 - exact, as people write it
    detail = {'modified': {k: [txt(o.get(k)), txt(v)] for k, v in changes.items()}, 'reason': reason}
    if at_broker:
        detail['broker'] = at_broker
    db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,%s,%s,%s,%s)',
               (str(o['id']), o['state'], o['state'], json.dumps(detail, default=str), actor))
    store.audit(db, actor, 'MODIFY_ORDER', 'order', o['id'], store.clean(o), store.clean(row), reason)
    return row


def modify(actor: str, order_id: UUID, data: ModifyIn) -> dict:
    """Amend a working order: its limit or stop price, its stop-loss / take-profit, and (paper) a smaller quantity.
    New prices pass the pre-trade check before a broker amendment. Upstox accepts price-only amendments
    for working limit or stop-market orders. The local terms change after the broker accepts."""
    changes: dict = {}
    with store.transaction('write') as db:
        o = db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (str(order_id),)).fetchone()
        if not o:
            raise HTTPException(404, 'Order not found.')
        o = dict(o)
        require_trading_account(db, actor, o['account_id'])
        if o['state'] not in MODIFIABLE:
            raise HTTPException(409, f"Only a working order can be amended; this one is {o['state'].lower().replace('_', ' ')}.")
        ins = instrument(db, o['instrument_id'])
        tick = D(ins.get('tick_size')) or Decimal('0.00001')
        if data.limit_price is not None:
            if o['order_type'] != 'LIMIT':
                raise HTTPException(422, 'Only a limit order has a limit price.')
            changes['limit_price'] = quantize(data.limit_price, tick)
        if data.stop_price is not None:
            if o['order_type'] != 'STOP':
                raise HTTPException(422, 'Only a stop order has a stop price.')
            changes['stop_price'] = quantize(data.stop_price, tick)
        for k in ('stop_loss', 'take_profit'):
            v = getattr(data, k)
            if v is not None:
                changes[k] = None if v == 0 else quantize(v, tick)
        if data.quantity is not None:
            if o['mode'] != 'PAPER':
                raise HTTPException(409, 'The quantity of a real order is changed by cancelling it and placing a new one.')
            q, problem = risk.lot(db, o['instrument_id'], data.quantity)
            if problem:
                raise HTTPException(422, problem)
            if q >= D(o['quantity']):
                raise HTTPException(422, 'An amendment can only make the order smaller; place a new order for more.')
            if q <= D(o['filled_qty']):
                raise HTTPException(422, f"{q.normalize()} is not above what is already filled ({D(o['filled_qty']).normalize()}).")
            changes['quantity'] = q
        if not changes:
            raise HTTPException(422, 'Nothing to change.')
        if 'limit_price' in changes or 'stop_price' in changes:
            q = quote(db, o['account_id'], o['instrument_id'])
            probe = {**o, **changes, 'quantity': D(o['quantity']) - D(o['filled_qty'])}
            verdict = risk.check(db, probe, None, datetime.now(timezone.utc), q, flatten=bool(o.get('reduce_only')))
            bad = [r for r in verdict['reasons'] if r.startswith(('MAX_PRICE_DEVIATION_PCT', 'KILL_SWITCH', 'MAX_ORDER_VALUE', 'NO_PRICE'))]
            if bad:
                raise HTTPException(409, 'The new price is refused: ' + '; '.join(bad))
        if o['mode'] == 'PAPER':
            row = _modified(db, o, changes, actor, data.reason)
            return store.clean(row)
        if not o.get('broker_order_id'):
            raise HTTPException(409, 'Look the order up at the broker before amending it.')
        if o.get('adapter') == 'UPSTOX' and set(changes) - {'limit_price', 'stop_price'}:
            raise HTTPException(422, 'Upstox amendments on this ticket change the working limit or trigger price.')
        pend = {'changes': {k: _txt(v) for k, v in changes.items()}, 'reason': data.reason, 'requested_by': actor,
                'requested_at': datetime.now(timezone.utc).isoformat()}
        # REPLACE_PENDING is on record before the broker is asked; the broker call happens outside this transaction.
        o = _move(db, o, 'REPLACE_PENDING', actor, {'replace_requested': pend['changes'], 'reason': data.reason},
                  pending_replace=json.dumps(pend))
        store.audit(db, actor, 'REQUEST_MODIFY_ORDER', 'order', order_id, None, store.clean(o), data.reason)
    return _replace_at_broker(actor, order_id, o, changes)


def _txt(v) -> str | None:
    return None if v is None else format(D(v).normalize(), 'f')


def close_replace(db, o: dict, applied: bool, actor: str, detail: dict | None = None) -> dict:
    """End a pending amendment (the caller holds the order's row lock): applied → the requested terms become the
    order's terms; not applied → the order keeps its terms. Either way it is working again."""
    if o['state'] != 'REPLACE_PENDING':
        return o
    pend = o.get('pending_replace') or {}
    if isinstance(pend, str):
        pend = json.loads(pend)
    changes = {k: None if v is None else D(v) for k, v in (pend.get('changes') or {}).items()} if applied else {}
    back = 'PARTIALLY_FILLED' if D(o['filled_qty']) > 0 else 'ACKNOWLEDGED'
    out = _move(db, o, back, actor, {'replace': 'APPLIED' if applied else 'NOT_APPLIED', 'changes': pend.get('changes'), **(detail or {})},
                pending_replace=None, **changes)
    store.audit(db, actor, 'MODIFY_ORDER' if applied else 'MODIFY_ORDER_NOT_APPLIED', 'order', o['id'], store.clean(o), store.clean(out),
                str((detail or {}).get('reason') or pend.get('reason') or '')[:500])
    return out


def _replace_at_broker(actor: str, order_id, o: dict, changes: dict) -> dict:
    """After REPLACE_PENDING is committed: ask the broker. Accepted → new terms; refused or not sent → old terms;
    no answer → stays REPLACE_PENDING, looked up by the background sync or resolved by an operator."""
    from . import brokers
    try:
        brokers.throttle(o['account_id'], wait_up_to=2.0, exchange=brokers.exchange_of(o), action='MODIFY')
        from . import adapters
        try:
            at_broker: dict = adapters.get(o.get('adapter') or 'MT5_BRIDGE').modify(o, changes, actor)   # the adapter contract (S-1.1)
        except adapters.Unsupported as exc:
            raise brokers.Refused(str(exc)) from None
    except (brokers.NotSent, brokers.Refused) as exc:
        with store.transaction('write') as db:
            cur = dict(db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (str(order_id),)).fetchone())
            close_replace(db, cur, False, actor, {'refused': str(exc)[:300]})
        raise HTTPException(409, f'The broker did not amend the order: {exc}') from None
    except brokers.Lost:
        with store.transaction('write') as db:
            db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,%s,%s,%s,%s)',
                       (str(order_id), 'REPLACE_PENDING', 'REPLACE_PENDING',
                        json.dumps({'modify_unanswered': {k: _txt(v) for k, v in changes.items()}}), actor))
        raise HTTPException(504, 'No answer from the broker: the amendment may or may not have been made. The order stays '
                                 'REPLACE_PENDING and is looked up; it is not amended or cancelled again until that is known.') from None
    with store.transaction('write') as db:
        cur = dict(db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (str(order_id),)).fetchone())
        if cur['state'] == 'REPLACE_PENDING':
            return store.clean(close_replace(db, cur, True, actor, {'broker': at_broker}))
        db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,%s,%s,%s,%s)',
                   (str(order_id), cur['state'], cur['state'], json.dumps({'replace_accepted_after_close': at_broker}, default=str), actor))
        return store.clean(cur)


Evidence = Literal['BROKER_LOOKUP', 'BROKER_STATEMENT', 'BROKER_TERMINAL', 'BROKER_CONFIRMATION', 'NONE']
EVIDENCE_WORDS = {'BROKER_LOOKUP': "COREI's own look-up at the broker", 'BROKER_STATEMENT': "the broker's statement or trade history",
                  'BROKER_TERMINAL': "the broker's terminal or order book, read by a person", 'BROKER_CONFIRMATION': "the broker's written confirmation",
                  'NONE': 'no broker evidence could be obtained'}


class _Evidence(BaseModel):
    """1.48.0 (EX-06): what a person saw at the broker before closing an uncertain order by hand, or why nothing could
    be seen. A reason alone no longer closes it."""
    evidence: Evidence
    observed: str | None = Field(default=None, max_length=1000)             # what was seen: where, when, which order, deal or ticket
    no_evidence_reason: str | None = Field(default=None, max_length=1000)   # evidence = NONE: why none could be obtained


def check_evidence(data: _Evidence, needs_deal: bool = False, deal_id: str | None = None) -> None:
    """The rule itself, for every place a person closes an uncertain order or leg by hand."""
    if data.evidence == 'NONE':
        if len((data.no_evidence_reason or '').strip()) < 10:
            raise HTTPException(422, 'Without broker evidence, say why none could be obtained (at least 10 characters), for example '
                                     '"the broker\'s terminal was unreachable; support confirmed by phone, no reference given".')
    else:
        if len((data.observed or '').strip()) < 5:
            raise HTTPException(422, 'Say what you saw at the broker: where you looked, when, and the order, deal or ticket you found or did not find.')
        if needs_deal and not (deal_id or '').strip():
            raise HTTPException(422, "A fill with broker evidence needs the broker's deal or trade number, so a later report of the same fill is not counted twice.")


def _evidence(db, o: dict, data: _Evidence, needs_deal: bool, deal_id: str | None) -> dict:
    """Check the evidence a person gives and return what COREI itself knew when they decided."""
    check_evidence(data, needs_deal, deal_id)
    last = db.execute('SELECT at, actor, detail FROM oms_order_events WHERE order_id=%s ORDER BY id DESC LIMIT 1', (str(o['id']),)).fetchone()
    return {'checks': o.get('checks') or 0, 'broker_order_id': o.get('broker_order_id'), 'broker_tag': o.get('broker_tag'),
            'last_event': {'at': last['at'].isoformat(), 'actor': last['actor'], 'detail': last['detail']} if last else None}


def _resolution(db, o: dict, actor: str, kind: str, outcome_word: str, reason: str, data: _Evidence, observed: dict, lookup: dict) -> int:
    row = db.execute("""INSERT INTO oms_order_resolutions(order_id, account_id, actor, kind, outcome, reason, evidence, observed, no_evidence_reason, lookup)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                     (str(o['id']), str(o['account_id']), actor, kind, outcome_word, reason, data.evidence,
                      json.dumps({'text': (data.observed or '').strip() or None, **observed}, default=str),
                      (data.no_evidence_reason or '').strip() or None, json.dumps(lookup, default=str))).fetchone()
    return row['id']


class ResolveReplaceIn(_Evidence):
    model_config = ConfigDict(extra='forbid')
    outcome: Literal['APPLIED', 'NOT_APPLIED']
    reason: str = Field(min_length=5, max_length=500)


def resolve_replace(actor: str, order_id: UUID, data: ResolveReplaceIn) -> dict:
    """An amendment with no answer: an operator states what the broker holds, with what they saw there or why nothing
    could be seen (1.48.0), audited."""
    with store.transaction('write') as db:
        o = db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (str(order_id),)).fetchone()
        if not o:
            raise HTTPException(404, 'Order not found.')
        o = dict(o)
        require_trading_account(db, actor, o['account_id'])
        if o['state'] != 'REPLACE_PENDING':
            raise HTTPException(409, 'Only an order with an amendment waiting for the broker is resolved this way.')
        lookup = _evidence(db, o, data, False, None)
        rid = _resolution(db, o, actor, 'REPLACE', data.outcome, data.reason, data, {}, lookup)
        return store.clean(close_replace(db, o, data.outcome == 'APPLIED', actor,
                                         {'resolved_by_operator': True, 'reason': data.reason, 'evidence': data.evidence, 'resolution_id': rid}))


class ResolveIn(_Evidence):
    model_config = ConfigDict(extra='forbid')
    outcome: Literal['FILLED', 'NOT_FILLED']
    price: Decimal | None = Field(default=None, gt=0, max_digits=38, decimal_places=12)
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=38, decimal_places=12)
    reason: str = Field(min_length=5, max_length=500)
    broker_deal_id: str | None = Field(default=None, max_length=64)


def resolve(actor: str, order_id: UUID, data: ResolveIn) -> dict:
    """An order in UNKNOWN: an operator states what the broker did, with what they saw at the broker or why nothing could
    be seen (1.48.0, EX-06), audited. Never re-sent. A fill the broker reports later is booked on this same order."""
    with store.transaction('write') as db:
        o = db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (order_id,)).fetchone()
        if not o:
            raise HTTPException(404, 'Order not found.')
        o = dict(o)
        require_trading_account(db, actor, o['account_id'])
        if o['state'] != 'UNKNOWN':
            raise HTTPException(409, 'Only an order whose outcome is unknown is resolved this way.')
        lookup = _evidence(db, o, data, data.outcome == 'FILLED', data.broker_deal_id)
        store.audit(db, actor, 'RESOLVE_UNKNOWN_ORDER', 'order', order_id, store.clean(o), data.model_dump(mode='json'), data.reason)
        if data.outcome == 'NOT_FILLED':
            rid = _resolution(db, o, actor, 'ORDER', 'NOT_FILLED', data.reason, data, {}, lookup)
            return store.clean(_move(db, o, 'CANCELLED', actor, {'resolved': 'not filled', 'reason': data.reason, 'evidence': data.evidence,
                                                                 'resolution_id': rid}))
        if not data.price:
            raise HTTPException(422, 'A filled outcome needs the fill price the broker reports.')
        remaining = D(o['quantity']) - D(o['filled_qty'])
        qty = data.quantity if data.quantity is not None else remaining
        if qty <= 0:
            raise HTTPException(422, f'Resolution quantity must be positive and at most the remaining {remaining.normalize()}.')
        if qty > remaining:
            raise HTTPException(422, f'The stated fill ({qty}) is more than the order has left ({remaining}). '
                                     'If the broker really filled more, record what remains here and raise the excess as a break.')
        rid = _resolution(db, o, actor, 'ORDER', 'FILLED', data.reason, data, {'deal_id': data.broker_deal_id, 'quantity': str(qty), 'price': str(data.price)}, lookup)
        return store.clean(_fill(db, o, qty, data.price, None, actor, datetime.now(timezone.utc), deal_id=data.broker_deal_id,
                                 detail={'resolved_by_person': True, 'evidence': data.evidence, 'resolution_id': rid}))


LATE = ('CANCELLED', 'EXPIRED', 'REJECTED')


def late_fill(db, o: dict, qty: Decimal, price: Decimal, deal_id: str, at: datetime, actor: str = 'broker') -> dict | None:
    """A fill the broker reports for an order COREI had already closed (a person resolved it as not filled, or it was
    cancelled or expired while the answer was lost). The fill is real, so it is booked on that same order: never a new
    order, never a resend. The order's outcome is uncertain again for one step (UNKNOWN), then filled or partly filled;
    the earlier conclusion stays on record, the correction is added beside it, and a critical alert names both."""
    if o['state'] not in LATE or o['mode'] != 'BROKER':
        return None
    if db.execute('SELECT 1 FROM oms_fills WHERE account_id=%s AND broker_deal_id=%s', (str(o['account_id']), str(deal_id))).fetchone():
        return None
    remaining = D(o['quantity']) - D(o['filled_qty'])
    take = min(qty, remaining)
    if take <= 0:
        return None
    was = o['state']
    earlier = db.execute("SELECT id, actor, at, outcome FROM oms_order_resolutions WHERE order_id=%s AND kind='ORDER' ORDER BY id DESC LIMIT 1", (str(o['id']),)).fetchone()
    row = dict(db.execute("UPDATE oms_orders SET state='UNKNOWN', completed_at=NULL, version=version+1, updated_at=now() WHERE id=%s RETURNING *",
                          (str(o['id']),)).fetchone())
    db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,%s,%s,%s,%s)',
               (str(o['id']), was, 'UNKNOWN', json.dumps({'late_fill': {'deal': str(deal_id), 'quantity': str(qty), 'price': str(price), 'at': at.isoformat()},
                                                           'was': was, 'earlier_resolution': earlier and earlier['id']}), actor))
    db.execute("""INSERT INTO oms_order_resolutions(order_id, account_id, actor, kind, outcome, reason, evidence, observed, lookup)
                  VALUES (%s,%s,%s,'ORDER','LATE_FILL',%s,'BROKER_STATEMENT',%s,%s)""",
               (str(o['id']), str(o['account_id']), actor,
                f"the broker reported a fill after this order was closed as {was.lower()}" + (f" by {earlier['actor']}" if earlier else ''),
                json.dumps({'deal_id': str(deal_id), 'quantity': str(take), 'price': str(price), 'at': at.isoformat()}),
                json.dumps({'corrects_resolution': earlier and earlier['id']})))
    out = _fill(db, row, take, price, None, actor, at, deal_id=str(deal_id), detail={'late_fill': True, 'was': was})
    _alert(db, 'CRITICAL', f"Late fill on an order closed as {was.lower()}",
           f"Order {o['client_order_id']}: the broker reports {take.normalize()} filled at {price} (deal {deal_id})"
           + (f", after {earlier['actor']} resolved it as {earlier['outcome'].replace('_', ' ').lower()}" if earlier else '')
           + '. It is booked on the same order; nothing was sent again. Check the position and its protection.',
           {'order_id': o['id'], 'account_id': o['account_id']})
    store.audit(db, actor, 'LATE_FILL', 'order', o['id'], {'state': was}, {'state': out['state'], 'deal': str(deal_id), 'quantity': str(take)},
                'fill reported by the broker after the order was closed')
    return out


Money = Field(default=None, gt=0, max_digits=38, decimal_places=12)


class EvaluationOrigin(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['EI_EVALUATION']
    evaluation_id: UUID


class ScanOrigin(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['RESEARCH_SCAN']
    run_id: UUID
    instrument: str = Field(min_length=1, max_length=64)
    strategy: str = Field(min_length=1, max_length=64)
    result_fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')


class TicketIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID | None = None                     # one account, or a routing choice among route_accounts
    route: Literal['NONE', 'BEST_PRICE', 'LOWEST_COST', 'PRIORITY', 'SPLIT_EQUAL'] = 'NONE'
    route_accounts: list[UUID] = Field(default_factory=list, max_length=20)
    instrument_id: UUID
    side: Literal['BUY', 'SELL']
    quantity: Decimal = Field(gt=0, max_digits=38, decimal_places=12)
    order_type: Literal['MARKET', 'LIMIT', 'STOP'] = 'MARKET'
    limit_price: Decimal | None = Money
    stop_price: Decimal | None = Money
    stop_loss: Decimal | None = Money
    take_profit: Decimal | None = Money
    time_in_force: Literal['GTC', 'DAY', 'IOC'] = 'GTC'
    mode: Literal['PAPER', 'BROKER'] = 'PAPER'
    ticket_key: str = Field(min_length=8, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')  # the screen's own key: a double click is one order
    reason: str = Field(default='', max_length=500)
    origin: Annotated[EvaluationOrigin | ScanOrigin, Field(discriminator='kind')] | None = None


def _origin(db, actor: str, source: EvaluationOrigin | ScanOrigin | None) -> dict | None:
    if source is None:
        return None
    if isinstance(source, EvaluationOrigin):
        row = db.execute('SELECT evaluated_at, evidence FROM ei_evaluations WHERE id=%s AND operator=%s',
                         (source.evaluation_id, actor)).fetchone()
        if not row:
            raise HTTPException(404, 'Execution Intelligence evaluation not found.')
        evidence = {k: row['evidence'].get(k) for k in ('instrument_id', 'symbol', 'account_id', 'timeframe', 'bar_time',
                                                       'input_fingerprint', 'decision', 'score', 'holds', 'plan')}
        return {**source.model_dump(mode='json'), 'evaluated_at': row['evaluated_at'].isoformat(), **evidence}
    from ..strategy_scan_runs import result_fingerprint
    row = db.execute('SELECT r.detail FROM studio_scan_results r JOIN studio_scan_runs s ON s.id=r.run_id '
                     'WHERE r.run_id=%s AND r.instrument=%s AND r.strategy=%s AND s.operator=%s',
                     (source.run_id, source.instrument, source.strategy, actor)).fetchone()
    if not row:
        raise HTTPException(404, 'Research scan result not found.')
    evidence = row['detail']
    if result_fingerprint(evidence) != source.result_fingerprint:
        raise HTTPException(409, 'This research result changed. Refresh the scan and review the current result before placing an order.')
    return {**source.model_dump(mode='json'), 'result': evidence}


PRICE_FIELDS = ('limit_price', 'stop_price', 'stop_loss', 'take_profit')


def _ticket_request(data: TicketIn) -> dict:
    request = data.model_dump(mode='json', exclude={'ticket_key'})
    for field in ('quantity', *PRICE_FIELDS):
        value = getattr(data, field)
        if value is not None:
            fixed = format(value, 'f')
            request[field] = fixed.rstrip('0').rstrip('.') if '.' in fixed else fixed
    if data.route == 'NONE':
        request['route_accounts'] = []
    else:
        accounts = (data.route_accounts or ([data.account_id] if data.account_id else []))
        request['route_accounts'] = list(dict.fromkeys(map(str, accounts)))
        request['account_id'] = None
    return request


TICKET_CONFLICT = 'This ticket key was already used for different terms. Retry the original request or use a new ticket key.'


def _legacy_ticket(db, actor: str, data: TicketIn, existing: dict) -> list[dict]:
    """The original audit row records the admitted terms of orders predating the immutable ticket request."""
    if existing['created_by'] != actor or existing['source'] != 'MANUAL' or data.origin is not None:
        raise HTTPException(409, TICKET_CONFLICT)
    batch = [existing]
    if (existing.get('routing') or {}).get('rule') == 'SPLIT_EQUAL':
        ids = [client_order_id(f'ticket:{data.ticket_key}:{n}') for n in range(1, 20)]
        rest = db.execute('SELECT * FROM oms_orders WHERE client_order_id = ANY(%s)', (ids,)).fetchall()
        by_key = {row['client_order_id']: row for row in rest}
        batch.extend(by_key[cid] for cid in ids if cid in by_key)
    if any(row['created_by'] != actor or row['source'] != 'MANUAL' for row in batch):
        raise HTTPException(409, TICKET_CONFLICT)
    audit = db.execute("SELECT entity_id, after_state, reason FROM cfg_audit_log WHERE action='PLACE_ORDER' AND entity='order' "
                       "AND entity_id = ANY(%s)", ([str(row['id']) for row in batch],)).fetchall()
    by_order = {row['entity_id']: row for row in audit}
    if len(by_order) != len(batch) or any(not row['after_state'] for row in audit):
        raise HTTPException(409, 'The original terms of this older ticket cannot be verified. Inspect the existing order before opening a new ticket.')
    first = by_order[str(existing['id'])]
    before = first['after_state']
    routed = before.get('routing') or {}
    original = {k: before.get(k) for k in ('account_id', 'instrument_id', 'side', 'order_type', 'mode', 'time_in_force', *PRICE_FIELDS)}
    original.update(route=routed.get('rule', 'NONE'), route_accounts=[c['account_id'] for c in routed.get('candidates', [])],
                    quantity=sum(D(row['after_state']['quantity']) for row in audit), reason=first['reason'], ticket_key=data.ticket_key)
    try:
        original_request = _ticket_request(TicketIn.model_validate(original))
    except ValidationError:
        raise HTTPException(409, 'The original terms of this older ticket cannot be verified.') from None
    ins = instrument(db, data.instrument_id)
    if not ins:
        raise HTTPException(409, TICKET_CONFLICT)
    tick = D(ins.get('tick_size')) or Decimal('0.00001')
    rounded = data.model_copy(update={k: quantize(getattr(data, k), tick) for k in PRICE_FIELDS if getattr(data, k) is not None})
    if original_request not in (_ticket_request(data), _ticket_request(rounded)):
        raise HTTPException(409, TICKET_CONFLICT)
    return _duplicate_orders(batch)


def _duplicate_orders(rows) -> list[dict]:
    return [{**store.clean(row), 'duplicate': True} for row in rows]


def _receive_ticket(db, actor: str, data: TicketIn) -> list[dict]:
    cid = client_order_id(f'ticket:{data.ticket_key}')
    # Hold the key through routing, risk and all leg writes. A waiter sees the committed request and never reroutes.
    db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (f'oms-ticket:{cid}',))
    request = _ticket_request(data)
    prior = db.execute('SELECT * FROM oms_ticket_requests WHERE first_client_order_id=%s', (cid,)).fetchone()
    if prior:
        if prior['actor'] != actor or prior['request'] != request:
            raise HTTPException(409, TICKET_CONFLICT)
        rows = db.execute('SELECT * FROM oms_orders WHERE id = ANY(%s) ORDER BY array_position(%s, id)',
                          (prior['order_ids'], prior['order_ids'])).fetchall()
        return _duplicate_orders(rows)
    existing = db.execute('SELECT * FROM oms_orders WHERE client_order_id=%s', (cid,)).fetchone()
    if existing:
        return _legacy_ticket(db, actor, data, existing)
    if data.order_type == 'LIMIT' and not data.limit_price:
        raise HTTPException(422, 'A limit order needs a limit price.')
    if data.order_type == 'STOP' and not data.stop_price:
        raise HTTPException(422, 'A stop order needs a stop price.')
    origin = _origin(db, actor, data.origin)
    if data.route == 'NONE':
        if not data.account_id:
            raise HTTPException(422, 'Choose an account, or a routing rule and the accounts it may use.')
        legs = [(data.account_id, data.quantity, None)]
    else:
        from . import routing
        legs = routing.choose(db, data.route, request['route_accounts'], data.instrument_id, data.side, data.quantity, data.mode)
    # Split requests can overlap other split requests. Lock books in a consistent order before admitting the legs.
    for account_id in sorted({str(leg[0]) for leg in legs}):
        risk.lock_book(db, account_id, data.mode)
    out = []
    for n, (account_id, qty, decision) in enumerate(legs):
        o = place(db, account_id=account_id, instrument_id=data.instrument_id, side=data.side, quantity=qty, order_type=data.order_type,
                  limit_price=data.limit_price, stop_price=data.stop_price, stop_loss=data.stop_loss, take_profit=data.take_profit,
                  time_in_force=data.time_in_force, mode=data.mode, seed=f'ticket:{data.ticket_key}' + (f':{n}' if n else ''), actor=actor,
                  routing=decision, ticket_origin=origin)
        store.audit(db, actor, 'PLACE_ORDER', 'order', o['id'], None, o, data.reason)
        if actor.startswith('api:'):
            _api_order_event(db, actor, o)
        out.append(o)
    db.execute('INSERT INTO oms_ticket_requests(first_client_order_id, actor, request, order_ids) VALUES (%s,%s,%s,%s)',
               (cid, actor, json.dumps(request), [UUID(row['id']) for row in out]))
    return out


def ticket(actor: str, data: TicketIn) -> dict:
    """An operator's order. With routing, COREI picks the account (or splits across them) and records why."""
    with store.transaction('write') as db:
        out = _receive_ticket(db, actor, data)
    if data.mode == 'BROKER':
        from . import execution
        execution.dispatch_soon()
    if data.route != 'SPLIT_EQUAL':
        # 1.48.0 (EX-05): the same outcome words as every other place an order is started
        return {**(out[0] if len(out) == 1 else {**out[0], 'legs': out}), 'outcome': outcomes(out)}
    routed = sum((D(row['quantity']) for row in out), ZERO)
    filled = ZERO
    overfilled = ZERO
    working = ZERO
    uncertain = ZERO
    for row in out:
        quantity = D(row['quantity'])
        actual = D(row['filled_qty'])
        filled += min(actual, quantity)
        overfilled += max(actual - quantity, ZERO)
        remaining = max(quantity - actual, ZERO)
        if row['state'] in ('UNKNOWN', 'CANCEL_PENDING'):
            uncertain += remaining
        elif row['state'] in OPEN:
            working += remaining
    return {**out[0], 'legs': out, 'outcome': outcomes(out), 'route_progress': {
        'requested_quantity': str(data.quantity), 'routed_quantity': str(routed), 'filled_quantity': str(filled),
        'working_quantity': str(working), 'uncertain_quantity': str(uncertain), 'unrouted_quantity': str(data.quantity - routed),
        'overfilled_quantity': str(overfilled),
        'closed_unfilled_quantity': str(routed - filled - working - uncertain),
    }}


def flatten(actor: str, account_id: UUID, instrument_id: UUID, reason: str, key: str,
            mode: Literal['PAPER', 'BROKER'] | None = None) -> dict:
    """Request closes for an account and instrument, optionally limited to one execution mode."""
    mode_filter = ' AND p.mode=%s' if mode else ''
    args = [str(account_id), str(instrument_id)]
    if mode:
        args.append(mode)
    with store.transaction('write') as db:
        rows = db.execute('SELECT p.*, d.strategy_id FROM pf_positions p LEFT JOIN cfg_deployments d ON d.id=p.deployment_id '
                          'WHERE p.account_id=%s AND p.instrument_id=%s AND p.quantity <> 0' + mode_filter
                          + ' ORDER BY p.deployment_id NULLS FIRST', args).fetchall()
        if not rows:
            raise HTTPException(409, 'There is no open position to close.')
        out = []
        for r in rows:
            qty = D(r['quantity'])
            dep = {'id': r['deployment_id'], 'strategy_id': r['strategy_id']} if r['deployment_id'] else None
            o = place(db, account_id=account_id, instrument_id=instrument_id, side='SELL' if qty > 0 else 'BUY', quantity=abs(qty), mode=r['mode'],
                      deployment=dep, seed=f"flatten:{key}:{r['id']}", actor=actor, source='FLATTEN', flatten=True)
            store.audit(db, actor, 'FLATTEN_POSITION', 'order', o['id'], None, o, reason)
            out.append(o)
    if any(o.get('mode') == 'BROKER' for o in out):
        from . import execution
        execution.dispatch_soon()
    return {'orders': out, 'state': 'FILLED' if all(o['state'] == 'FILLED' for o in out) else 'PARTLY'}


def orders(db, state: str | None = None, account_id=None, limit: int = 300, open_only: bool = False) -> list[dict]:
    where, args = ['TRUE'], []
    if state:
        where.append('o.state=%s'); args.append(state)
    if open_only:
        where.append('o.state = ANY(%s)'); args.append(list(OPEN))
    if account_id:
        where.append('o.account_id=%s'); args.append(str(account_id))
    rows = db.execute(f"""SELECT o.*, a.code AS account_code, i.symbol, s.code AS strategy_code FROM oms_orders o
                          JOIN cfg_accounts a ON a.id=o.account_id JOIN cfg_instruments i ON i.id=o.instrument_id
                          LEFT JOIN cfg_deployments d ON d.id=o.deployment_id LEFT JOIN cfg_strategies s ON s.id=d.strategy_id
                          WHERE {' AND '.join(where)} ORDER BY o.created_at DESC LIMIT %s""", [*args, limit]).fetchall()
    return [store.clean(r) for r in rows]


def order_detail(db, order_id: UUID) -> dict:
    o = db.execute('SELECT o.*, a.code AS account_code, i.symbol FROM oms_orders o JOIN cfg_accounts a ON a.id=o.account_id '
                   'JOIN cfg_instruments i ON i.id=o.instrument_id WHERE o.id=%s', (order_id,)).fetchone()
    if not o:
        raise HTTPException(404, 'Order not found.')
    events = db.execute('SELECT * FROM oms_order_events WHERE order_id=%s ORDER BY id', (order_id,)).fetchall()
    fills = db.execute('SELECT * FROM oms_fills WHERE order_id=%s ORDER BY at', (order_id,)).fetchall()
    decision = db.execute('SELECT * FROM risk_decisions WHERE order_id=%s ORDER BY at DESC LIMIT 1', (order_id,)).fetchone()
    return {**store.clean(o), 'events': [store.clean(e) for e in events], 'fills': [store.clean(f) for f in fills], 'risk': store.clean(decision)}
