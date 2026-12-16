"""Enforced exits for options baskets: stop, target, trailing stop and time exit on the position's net value (release 1.1.0).

Why it exists: a stop written on a ticket is a wish; most option losses come from exits not taken. A spread or a condor
has no single price a broker stop order could watch — its value is the sum of its legs. COREI therefore watches the net
value of every basket that carries an exit plan on each chain read and closes all its open legs through the order engine
and risk (short legs bought back first) the first time a level is reached.
Purpose: `ExitPlanIn` (the plan, stored with the basket), `set_plan`, `value_of` (net value of a basket on one read),
`evaluate` (which rule fires, from stored reads since the basket — peaks for the trailing stop come from those reads, so
the check needs no state and replays exactly), `check_all` (the scheduler's pass), `close` (fire it: flatten, record once,
alert).
Responsibilities: debit and credit structures (a debit's value rises in profit; a credit's cost to close falls), the
read's own time for the time exit (market event time), one exit per basket (fno_basket_exits primary key).
Must never: send a broker order unless the operator set enforce_at_broker on that basket (paper baskets are enforced by
default), resend an order whose outcome is unknown (flatten goes through the order engine, which holds UNKNOWN), close a
basket twice, or act on a read older than the basket.
Dependencies: config_store, fno.orders (status_of), trading.oms (flatten), alerts (TRADING event).
Consumers: fno.scheduler (after each read), oc_api (/api/oc/baskets/{id}/exit-plan, /close), the cockpit's ticket and orders.
Architectural position: F&O position management on top of the order engine.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from .. import config_store as store
from . import option_math as om

log = logging.getLogger(__name__)


class ExitPlanIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    debit: bool                                                       # True: the basket was bought (value rises in profit)
    entry_value: Decimal | None = Field(None, gt=0, max_digits=20, decimal_places=4)   # net premium per unit at entry
    stop_value: Decimal | None = Field(None, gt=0, max_digits=20, decimal_places=4)    # debit: exit at or below; credit: cost to close at or above
    target_value: Decimal | None = Field(None, gt=0, max_digits=20, decimal_places=4)  # debit: at or above; credit: cost to close at or below
    trail_pct: Decimal | None = Field(None, ge=1, le=90)             # give back this % of the best value (debit) / cost (credit) since entry
    exit_after_min: int | None = Field(None, ge=1, le=375)            # time stop from the basket's creation
    exit_at: time | None = None                                       # IST clock time
    enforce_at_broker: bool = False                                   # broker baskets are only closed by COREI when this is on


def _mid(s: dict | None) -> Decimal | None:
    if not s:
        return None
    b, a, l_ = (s.get(k) for k in ('bid', 'ask', 'ltp'))
    try:
        b, a, l_ = (None if v in (None, '') else Decimal(str(v)) for v in (b, a, l_))
    except ArithmeticError:
        return None
    return (a + b) / 2 if b and a and a >= b > 0 else l_


def _k(v) -> str:
    return format(Decimal(str(v)).normalize(), 'f')   # 26000 → '26000', 26062.5 stays (never '2.6E+4')


def _legs(st: dict) -> list[dict]:
    """The basket's legs with their total quantity (slices summed) from its request."""
    out: dict[tuple, dict] = {}
    for x in (st.get('request') or {}).get('legs') or []:
        k = (_k(x['strike']), x['kind'], x['side'])
        out.setdefault(k, {'strike': k[0], 'kind': x['kind'], 'side': x['side'], 'qty': Decimal(0), 'instrument_id': x.get('instrument_id')})
        out[k]['qty'] += Decimal(str(x['quantity']))
    return list(out.values())


def value_of(legs: list[dict], rows: list[dict]) -> Decimal | None:
    """Net value per unit of the structure on one read: Σ (+mid for a bought leg, −mid for a sold one) × its quantity share."""
    by = {(_k(r['strike']), k.upper()): r.get(k) for r in rows for k in ('ce', 'pe')}
    base = min(x['qty'] for x in legs)
    v = Decimal(0)
    for x in legs:
        m = _mid(by.get((x['strike'], x['kind'])))
        if m is None:
            return None
        v += (m if x['side'] == 'BUY' else -m) * x['qty'] / base
    return v


def evaluate(plan: dict, legs: list[dict], reads: list[dict], created_at: datetime) -> dict:
    # created_at: the market time the basket was priced at (its read's time)
    """Which exit fires on the newest read (reads oldest first, all after the basket). `level` is the value watched:
    the structure's value for a debit, its cost to close for a credit."""
    p = ExitPlanIn(**plan)
    seen = []
    for r in reads:
        v = value_of(legs, r['rows'] or [])
        if v is not None:
            seen.append((r['taken_at'], v if p.debit else -v))
    if not seen:
        return {'fire': None, 'level': None, 'why': 'no read since the basket prices every leg'}
    at, lvl = seen[-1]
    best = max(x for _, x in seen) if p.debit else min(x for _, x in seen)
    ent = p.entry_value
    fire = None
    if p.stop_value is not None and (lvl <= p.stop_value if p.debit else lvl >= p.stop_value):
        fire = 'STOP'
    elif p.target_value is not None and (lvl >= p.target_value if p.debit else lvl <= p.target_value):
        fire = 'TARGET'
    elif p.trail_pct is not None and ent is not None and (best > ent if p.debit else best < ent):
        k = p.trail_pct / 100
        if (lvl <= best * (1 - k)) if p.debit else (lvl >= best * (1 + k)):
            fire = 'TRAIL'
    if fire is None:
        ti = at.astimezone(om.IST)
        if (p.exit_after_min and at >= created_at + timedelta(minutes=p.exit_after_min)) or (p.exit_at and ti.time() >= p.exit_at):
            fire = 'TIME'
    return {'fire': fire, 'level': lvl, 'best': best, 'at': at, 'reads': len(seen), 'debit': p.debit}


def set_plan(actor: str, basket_id: UUID, plan: ExitPlanIn, reason: str) -> dict:
    with store.transaction() as db:
        b = db.execute('SELECT id, mode, exit_plan FROM fno_baskets WHERE id=%s FOR UPDATE', (str(basket_id),)).fetchone()
        if not b:
            raise HTTPException(404, 'Basket not found.')
        if db.execute('SELECT 1 FROM fno_basket_exits WHERE basket_id=%s', (str(basket_id),)).fetchone():
            raise HTTPException(409, 'This basket has already been closed by its exit plan.')
        after = json.loads(plan.model_dump_json())
        db.execute('UPDATE fno_baskets SET exit_plan=%s WHERE id=%s', (Jsonb(after), str(basket_id)))
        store.audit(db, actor, 'FNO_EXIT_PLAN_SET', 'fno_basket', basket_id, {'exit_plan': b['exit_plan']}, {'exit_plan': after, 'mode': b['mode']}, reason)
    return after


def basket_net(st: dict) -> dict[str, Decimal]:
    """The basket's own filled quantity per instrument (+ bought, − sold)."""
    net: dict[str, Decimal] = {}
    for o in st['orders']:
        q = Decimal(str(o.get('filled_qty') or 0))
        if q:
            net[str(o['instrument_id'])] = net.get(str(o['instrument_id']), Decimal(0)) + (q if o['side'] == 'BUY' else -q)
    return {k: v for k, v in net.items() if v}


def close_leg(actor: str, account_id, instrument_id: str, own: Decimal, mode: str, seed: str, reason: str) -> dict | None:
    """1.2.0: close this basket's own quantity of one instrument — never another basket's or a strategy's position in the
    same contract (flatten would close the whole instrument). Through the order engine and risk, idempotent by `seed`."""
    from ..trading import oms
    with store.transaction('write') as db:
        pos = Decimal(str(db.execute('SELECT coalesce(sum(quantity), 0) AS q FROM pf_positions WHERE account_id=%s AND instrument_id=%s AND mode=%s',
                                     (str(account_id), instrument_id, mode)).fetchone()['q']))
        if pos == 0 or (pos > 0) != (own > 0):
            return None
        qty = min(abs(own), abs(pos))
        o = oms.place(db, account_id=account_id, instrument_id=UUID(instrument_id), side='SELL' if own > 0 else 'BUY', quantity=qty, mode=mode,
                      seed=seed, actor=actor, source='FLATTEN', flatten=True)
        store.audit(db, actor, 'FLATTEN_POSITION', 'order', o['id'], None, o, reason)
    if mode == 'BROKER':
        from ..trading import execution
        execution.dispatch_soon()
    return o


def _open_orders(db, st: dict) -> list[tuple[str, Decimal]]:
    ids = sorted({o['instrument_id'] for o in st['orders']})
    if not ids:
        return []
    rows = db.execute('SELECT instrument_id, sum(quantity) AS q FROM pf_positions WHERE account_id=%s AND instrument_id = ANY(%s) AND mode=%s GROUP BY instrument_id HAVING sum(quantity) <> 0',
                      (str(st['account_id']), ids, st['mode'])).fetchall()
    return sorted(((str(r['instrument_id']), Decimal(str(r['q']))) for r in rows), key=lambda t: t[1] > 0)   # short legs first


def close(basket_id: UUID, why: str, actor: str, detail: dict) -> dict:
    """Close every open leg of the basket through flatten (risk-checked, idempotent per basket and leg) and record it once."""
    from . import orders
    from .. import alerts
    with store.transaction('read') as db:
        b = db.execute('SELECT * FROM fno_baskets WHERE id=%s', (str(basket_id),)).fetchone()
        if not b:
            raise HTTPException(404, 'Basket not found.')
        if db.execute('SELECT 1 FROM fno_basket_exits WHERE basket_id=%s', (str(basket_id),)).fetchone():
            raise HTTPException(409, 'This basket was already closed.')
        st = orders.status_of(db, dict(b))
        if any(o['state'] == 'UNKNOWN' for o in st['orders']):
            raise HTTPException(409, 'An order of this basket has an unknown outcome: resolve it first (Execution › Orders).')
        legs = _open_orders(db, st)
        own = basket_net(st)
    legs = [(iid, q) for iid, q in legs if iid in own]
    if not legs:
        raise HTTPException(409, 'No open leg to close.')
    done = []
    for iid, _q in legs:
        # one attempt per read (or per minute for a manual close): a rejected attempt is retried with a new key, never resent within one
        attempt = str(detail.get('at') or datetime.now().strftime('%Y%m%d%H%M'))
        key = hashlib.sha256(f'basket-exit:{basket_id}:{iid}:{attempt}'.encode()).hexdigest()[:32]
        try:
            o = close_leg(actor, st['account_id'], iid, own[iid], st['mode'], f'basket-exit:{key}', f'{why.lower()} exit of options basket {basket_id}')
            if o is None:
                continue
            if o.get('state') == 'REJECTED':   # e.g. MARKET_CLOSED, kill switch: the leg is still open
                detail = {**detail, 'errors': [*detail.get('errors', []), f'{iid}: rejected — {"; ".join(o.get("reasons") or [])}']}
            else:
                done.append(o['id'])
        except HTTPException as e:
            detail = {**detail, 'errors': [*detail.get('errors', []), f'{iid}: {e.detail}']}
    if detail.get('errors'):
        # 1.2.0: an exit is recorded only when every open leg has a close order working or filled; otherwise nothing is
        # recorded and the next read tries again (found when risk rejected a close after the market closed)
        raise HTTPException(409, {'message': f'{why.lower()} exit not completed — will retry on the next read', 'errors': detail['errors'], 'orders': [str(x) for x in done]})
    with store.transaction() as db:
        db.execute("""INSERT INTO fno_basket_exits(basket_id, why, net_value, peak_value, detail, order_ids, actor) VALUES (%s,%s,%s,%s,%s,%s,%s)
                      ON CONFLICT DO NOTHING""",
                   (str(basket_id), why, detail.get('level'), detail.get('best'), Jsonb(json.loads(json.dumps(detail, default=str))), done, actor))
        store.audit(db, actor, 'FNO_BASKET_EXIT', 'fno_basket', basket_id, None, {'why': why, 'orders': [str(x) for x in done]}, detail.get('reason', why))
        alerts.enqueue(db, 'TRADING', 'WARNING' if why in ('STOP', 'TRAIL') else 'INFO',
                       f"Options basket {b['underlying']} {b['expiry']}: {why.lower()} exit",
                       f"{len(done)} close order(s) ({st['mode'].lower()}); value {detail.get('level')} (best {detail.get('best')}).",
                       {'basket': str(basket_id)})
    return {'basket_id': str(basket_id), 'why': why, 'orders': [str(x) for x in done], 'errors': detail.get('errors', [])}


def check_all(underlying: str | None = None, expiry=None) -> list[dict]:
    """The scheduler's pass after a read: every basket with an exit plan, not closed, created in the last 7 days."""
    from . import orders
    fired = []
    with store.transaction('read') as db:
        bs = db.execute("""SELECT b.* FROM fno_baskets b LEFT JOIN fno_basket_exits x ON x.basket_id=b.id
                           WHERE b.exit_plan IS NOT NULL AND x.basket_id IS NULL AND b.created_at > now() - interval '7 days'
                             AND (%s::text IS NULL OR b.underlying=%s) AND (%s::date IS NULL OR b.expiry=%s)""",
                        (underlying, underlying, expiry, expiry)).fetchall()
        todo = []
        for b in bs:
            plan = b['exit_plan'] or {}
            if b['mode'] == 'BROKER' and not plan.get('enforce_at_broker'):
                continue
            st = orders.status_of(db, dict(b))
            if not _open_orders(db, st):
                continue
            legs = _legs(dict(b))
            if not legs:
                continue
            # shortcut: re-reads every stored read since the basket (stateless, replayable); a stored running peak if baskets live for weeks
            # market time: from the read the basket was priced on (not the machine clock of its creation)
            t0 = db.execute('SELECT taken_at FROM oc_snapshots WHERE id=%s', (b['snapshot_id'],)).fetchone()
            t0 = t0['taken_at'] if t0 else b['created_at']
            reads = db.execute('SELECT taken_at, rows FROM oc_snapshots WHERE underlying=%s AND expiry=%s AND taken_at >= %s AND tenant_id=%s ORDER BY taken_at',
                               (b['underlying'], b['expiry'], t0, str(b['tenant_id']))).fetchall()   # 1.42.0: the basket's organisation's reads
            ev = evaluate(plan, legs, [dict(r) for r in reads], t0)
            if ev['fire']:
                todo.append((b['id'], ev))
    for bid, ev in todo:
        try:
            fired.append(close(bid, ev['fire'], 'exits', {k: v for k, v in ev.items() if k != 'fire'}))
        except HTTPException as e:
            log.warning('Basket %s exit %s not done: %s', bid, ev['fire'], e.detail)
    return fired
