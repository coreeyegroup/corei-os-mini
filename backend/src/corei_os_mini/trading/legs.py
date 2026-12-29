"""Protection legs (release 1.48.0, DEC-213; audit EX-04 and EX-02).

Why it exists: a position kept one stop and one target, set by the order that opened it. A plan with two targets places
two orders into one position; the second order's target was lost and the paper worker closed the whole position at the
first target. Paper results for two-target plans were therefore wrong, and nothing recorded which exit fill belonged to
which entry, so "TP1 was filled" could not be told apart from "a bar touched TP1".
Purpose: one leg per order that opens or adds to a position while protection is in play, with what is left of it and its
own stop and target; every fill that opened or reduced a leg, with the reason of an exit (take-profit, stop-loss, the
broker's own exit, an ordinary close) and whether the fill named the leg; the stop of a leg amended with its history.
Responsibilities: on_fill (called by the order engine for every fill, in the fill's transaction); open_legs; exits;
amend_stop; listing for screens.
Must never: place, change or cancel an order (the order engine does); decide that a target was reached from a price
(only fills count here); change a position's quantity (the portfolio module owns it); use binary floating point.
Dependencies: config_store (audit), trading.common. Consumers: trading.oms (fills, the paper protective worker),
trading.posttrade (broker exits name their opening order), trading.protection (the stop after TP1), trading_api.
Architectural position: order engine, beside the position; legs follow fills and never lead them.
"""
from __future__ import annotations

import json
from decimal import Decimal
from uuid import uuid4

from .. import config_store as store
from .common import D, ZERO

NIL = '00000000-0000-0000-0000-000000000000'
REASONS = ('TAKE_PROFIT', 'STOP_LOSS', 'BROKER', 'CLOSE')


def _origin(order: dict) -> dict:
    o = order.get('ticket_origin')
    if isinstance(o, str):
        try:
            o = json.loads(o)
        except ValueError:
            o = None
    return o if isinstance(o, dict) else {}


def _key(row: dict) -> tuple:
    return (str(row['account_id']), str(row['instrument_id']), row['mode'], str(row.get('deployment_id') or NIL))


def open_legs(db, account_id, instrument_id, mode: str, deployment_id=None, lock: bool = False) -> list[dict]:
    """What is still open of each entry, oldest first."""
    rows = db.execute('SELECT * FROM oms_protection_legs WHERE account_id=%s AND instrument_id=%s AND mode=%s '
                      'AND COALESCE(deployment_id, %s::uuid)=%s::uuid AND remaining > 0 ORDER BY opened_at, id' + (' FOR UPDATE' if lock else ''),
                      (str(account_id), str(instrument_id), mode, NIL, str(deployment_id or NIL))).fetchall()
    return [dict(r) for r in rows]


def exit_reason(order: dict) -> str:
    """Why a reducing fill happened, from the order that made it: a protective order names its reason; anything else is
    an ordinary close."""
    o = _origin(order)
    reason = str(o.get('reason') or '').upper()
    if o.get('kind') == 'PROTECT' and reason in REASONS:
        return reason
    return 'BROKER' if order.get('source') == 'PROTECT' and order.get('adapter') == 'BROKER_SIDE' else 'CLOSE'


def on_fill(db, order: dict, fill: dict) -> None:
    """Keep the legs in step with one fill. Called after the position was updated, in the same transaction.
    Adds to the position: a leg for the order (when it carries a stop or a target, or legs are already open for this
    position, so the count stays whole). Reduces it: the leg the order names first, then the oldest; whatever is left
    after the position reversed opens a leg the other way."""
    qty = D(fill['quantity'])
    pos = db.execute('SELECT quantity FROM pf_positions WHERE account_id=%s AND instrument_id=%s AND mode=%s '
                     'AND COALESCE(deployment_id, %s::uuid)=%s::uuid', (*_key(fill)[:3], NIL, _key(fill)[3])).fetchone()
    after = D(pos['quantity']) if pos else ZERO
    signed = qty if fill['side'] == 'BUY' else -qty
    before = after - signed
    legs = open_legs(db, fill['account_id'], fill['instrument_id'], fill['mode'], fill.get('deployment_id'), lock=True)
    has_levels = order.get('stop_loss') is not None or order.get('take_profit') is not None
    if before == 0 or (before > 0) == (signed > 0):
        if has_levels or legs:
            _open(db, order, fill, qty)
        _show_on_position(db, fill)
        return
    reducing = min(qty, abs(before))
    origin = _origin(order)
    named = next((leg for leg in legs if str(leg['id']) == str(origin.get('leg_id') or '')
                  or str(leg['order_id']) == str(origin.get('opening_order_id') or '')), None)
    reason, left = exit_reason(order), reducing
    for leg in ([named] if named else []) + [leg for leg in legs if leg is not named]:
        if left <= 0:
            break
        take = min(left, D(leg['remaining']))
        _exit(db, leg, order, fill, take, reason, linked=leg is named)
        left -= take
    if after != 0 and (after > 0) != (before > 0):
        for leg in open_legs(db, fill['account_id'], fill['instrument_id'], fill['mode'], fill.get('deployment_id'), lock=True):
            _exit(db, leg, order, fill, D(leg['remaining']), reason, linked=False)   # the position reversed: nothing of the old side is left
        if has_levels:
            _open(db, order, fill, abs(after))
    elif after == 0:
        for leg in open_legs(db, fill['account_id'], fill['instrument_id'], fill['mode'], fill.get('deployment_id'), lock=True):
            _exit(db, leg, order, fill, D(leg['remaining']), reason, linked=False)   # flat: a leg cannot outlive its position
    _show_on_position(db, fill)


def _open(db, order: dict, fill: dict, qty: Decimal) -> None:
    row = db.execute("""INSERT INTO oms_protection_legs(id, account_id, instrument_id, deployment_id, mode, order_id, side, quantity, remaining,
                            entry_price, stop_loss, take_profit, opened_at)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (order_id) DO UPDATE SET
                            entry_price = (oms_protection_legs.entry_price * oms_protection_legs.quantity + EXCLUDED.entry_price * EXCLUDED.quantity)
                                          / (oms_protection_legs.quantity + EXCLUDED.quantity),
                            quantity = oms_protection_legs.quantity + EXCLUDED.quantity,
                            remaining = oms_protection_legs.remaining + EXCLUDED.quantity, closed_at = NULL, updated_at = now()
                        RETURNING id""",
                     (uuid4(), str(fill['account_id']), str(fill['instrument_id']), str(fill['deployment_id']) if fill.get('deployment_id') else None,
                      fill['mode'], str(order['id']), fill['side'], qty, qty, fill['price'], order.get('stop_loss'), order.get('take_profit'),
                      fill['at'])).fetchone()
    db.execute("INSERT INTO oms_protection_leg_fills(leg_id, fill_id, order_id, kind, reason, linked, quantity, price, at) "
               "VALUES (%s,%s,%s,'OPEN','OPEN',true,%s,%s,%s) ON CONFLICT DO NOTHING",
               (row['id'], str(fill['id']), str(order['id']), qty, fill['price'], fill['at']))


def _exit(db, leg: dict, order: dict, fill: dict, qty: Decimal, reason: str, linked: bool) -> None:
    if qty <= 0:
        return
    db.execute('UPDATE oms_protection_legs SET remaining = remaining - %s, closed_at = CASE WHEN remaining - %s = 0 THEN %s ELSE NULL END, '
               'updated_at = now() WHERE id=%s', (qty, qty, fill['at'], leg['id']))
    db.execute("INSERT INTO oms_protection_leg_fills(leg_id, fill_id, order_id, kind, reason, linked, quantity, price, at) "
               "VALUES (%s,%s,%s,'EXIT',%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
               (leg['id'], str(fill['id']), str(order['id']), reason, linked, qty, fill['price'], fill['at']))


def _show_on_position(db, fill: dict) -> None:
    """The position row shows one stop and one target: those of its oldest open leg that has any, so every screen that
    reads the position stays true while legs exist. Without open legs the position keeps what the portfolio wrote."""
    legs = [leg for leg in open_legs(db, fill['account_id'], fill['instrument_id'], fill['mode'], fill.get('deployment_id'))
            if leg['stop_loss'] is not None or leg['take_profit'] is not None]
    if legs:
        db.execute('UPDATE pf_positions SET stop_loss=%s, take_profit=%s WHERE account_id=%s AND instrument_id=%s AND mode=%s '
                   'AND COALESCE(deployment_id, %s::uuid)=%s::uuid AND quantity <> 0',
                   (legs[0]['stop_loss'], legs[0]['take_profit'], *_key(fill)[:3], NIL, _key(fill)[3]))


def exits(db, leg_id) -> list[dict]:
    return [dict(r) for r in db.execute("SELECT * FROM oms_protection_leg_fills WHERE leg_id=%s AND kind='EXIT' ORDER BY id", (str(leg_id),)).fetchall()]


def of_order(db, order_id) -> dict | None:
    row = db.execute('SELECT * FROM oms_protection_legs WHERE order_id=%s', (str(order_id),)).fetchone()
    return dict(row) if row else None


def amend_stop(db, leg: dict, stop_loss: Decimal | None, actor: str, reason: str) -> dict:
    """Write a leg's new stop where COREI itself holds the protection (paper, and brokers whose stops COREI watches),
    with an order event on the opening order and an audit record. The caller decided that this is allowed."""
    row = dict(db.execute('UPDATE oms_protection_legs SET stop_loss=%s, updated_at=now() WHERE id=%s RETURNING *', (stop_loss, leg['id'])).fetchone())
    txt = lambda v: None if v is None else format(D(v).normalize(), 'f')  # noqa: E731 - exact, as people write it
    db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) '
               'SELECT id, state, state, %s, %s FROM oms_orders WHERE id=%s',
               (json.dumps({'protection': {'stop_loss': [txt(leg['stop_loss']), txt(stop_loss)]}, 'reason': reason, 'leg_id': str(leg['id'])}),
                actor, str(leg['order_id'])))
    store.audit(db, actor, 'AMEND_PROTECTION', 'order', leg['order_id'], {'stop_loss': txt(leg['stop_loss'])}, {'stop_loss': txt(stop_loss)}, reason)
    _show_on_position(db, row)
    return row


def listing(db, account_id=None, open_only: bool = True, limit: int = 500) -> list[dict]:
    """Legs for screens: with the instrument, the opening order's reference and the exits so far."""
    rows = db.execute(f"""SELECT l.*, i.symbol, o.client_order_id, o.source, o.ticket_origin,
                                 COALESCE((SELECT jsonb_agg(jsonb_build_object('reason', f.reason, 'quantity', f.quantity::text, 'price', f.price::text,
                                                                               'at', f.at, 'order_id', f.order_id, 'linked', f.linked) ORDER BY f.id)
                                             FROM oms_protection_leg_fills f WHERE f.leg_id = l.id AND f.kind = 'EXIT'), '[]'::jsonb) AS exits
                            FROM oms_protection_legs l JOIN oms_orders o ON o.id = l.order_id LEFT JOIN cfg_instruments i ON i.id = l.instrument_id
                           WHERE (%s::uuid IS NULL OR l.account_id = %s::uuid) {'AND l.remaining > 0' if open_only else ''}
                           ORDER BY l.opened_at DESC, l.id LIMIT %s""", (account_id and str(account_id), account_id and str(account_id), limit)).fetchall()
    return [store.clean(r) for r in rows]
