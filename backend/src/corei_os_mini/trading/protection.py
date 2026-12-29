"""The stop after TP1 (release 1.48.0, DEC-213; audit EX-02).

Why it exists: when the first target of a two-target plan was reached, the cockpit raised an alert from a bar's high or
low and told the person to move the second entry's stop "in Execution › Orders", an action that only exists for a working
order. Nothing was moved, and a bar touching a price was treated as an exit.
Purpose: after the first entry of a plan is completely closed by take-profit FILLS (linked exit fills, never a price),
move the stop of each entry that is still open to the agreed basis, once: where COREI holds the stop itself (paper, and
brokers whose stops COREI watches) it is written through the legs; a working broker order is amended through the order
engine's existing amendment; where neither applies the step is a visible manual task. Every outcome is its own state:
APPLIED, MANUAL_REQUIRED, REJECTED, UNKNOWN, then MANUAL_DONE or LEFT_AS_IS by a person, or NOT_NEEDED.
Responsibilities: run (called by the cockpit loop), the basis price, the list for screens, the person's resolution.
Must never: send or amend anything at a broker except through oms.modify; act twice for one plan and entry (the table's
unique key); treat a bar or a quote as a fill; move a stop to a worse place than it has; hide a refused or unanswered
amendment; use binary floating point.
Dependencies: config_store, trading.legs, trading.oms (modify), trading.cockpit (plan history), trading.truth (settings).
Consumers: trading.cockpit.tick, cockpit_api. Architectural position: cockpit, above the order engine.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from . import legs as _legs
from .common import D, instrument, require_trading_account

log = logging.getLogger('corei.protection')
STEP = 'TP1_STOP'
OPEN_STATES = ('MANUAL_REQUIRED', 'REJECTED', 'UNKNOWN')
EVENT = {'APPLIED': 'STOP_MOVED', 'MANUAL_REQUIRED': 'STOP_MANUAL', 'REJECTED': 'STOP_REFUSED', 'UNKNOWN': 'STOP_UNKNOWN',
         'MANUAL_DONE': 'STOP_CONFIRMED', 'LEFT_AS_IS': 'STOP_LEFT'}


def _txt(v) -> str | None:
    return None if v is None else format(D(v).normalize(), 'f')


def basis_price(db, leg: dict, basis: str) -> Decimal:
    """The price the remaining stop moves to. ENTRY: the entry's own average fill price. ENTRY_PLUS_COSTS: that price
    moved in the profitable direction by the entry's recorded cost per unit, counted twice (the exit is expected to cost
    the same). Rounded to the instrument's tick so the stop never sits on the losing side of the basis."""
    ins = instrument(db, leg['instrument_id']) or {}
    tick = D(ins.get('tick_size')) or Decimal('0.00001')
    price = D(leg['entry_price'])
    long = leg['side'] == 'BUY'
    if basis == 'ENTRY_PLUS_COSTS':
        paid = D(db.execute('SELECT COALESCE(sum(commission), 0) AS c FROM oms_fills WHERE order_id=%s', (str(leg['order_id']),)).fetchone()['c'])
        units = D(leg['quantity']) * (D(ins.get('contract_size')) or Decimal(1))
        per_unit = (paid * 2 / units) if units else Decimal(0)
        price = price + per_unit if long else price - per_unit
    steps = (price / tick).to_integral_value(rounding=ROUND_CEILING if long else ROUND_FLOOR)
    return steps * tick


def _broker_holds_stop(db, leg: dict) -> bool:
    """True when the broker itself keeps the stop of a filled position (MT5): COREI cannot change it by writing its own
    record. Paper, and brokers whose stops COREI watches, are amended through the legs."""
    if leg['mode'] == 'PAPER':
        return False
    from . import brokers
    return brokers.capability(db, leg['account_id']).get('wanted') == 'MT5_BRIDGE'


def _tp1(db, d: dict) -> tuple[dict | None, list[dict], list[dict]]:
    """(first entry, its take-profit exit fills, entries still open) for a placed plan with more than one entry."""
    orders = [str(o) for o in d.get('orders') or []]
    if len(orders) < 2:
        return None, [], []
    first = _legs.of_order(db, orders[0])
    if not first:
        return None, [], []
    took = [x for x in _legs.exits(db, first['id']) if x['reason'] == 'TAKE_PROFIT']
    rest = [leg for leg in (_legs.of_order(db, o) for o in orders[1:]) if leg and D(leg['remaining']) > 0]
    return first, took, rest


def run(now: datetime | None = None) -> dict:
    """One pass: confirm TP1 from fills, take the step for each remaining entry, follow up unanswered amendments.
    Never raises for one plan: the others still run."""
    now = now or datetime.now(timezone.utc)
    out = {'confirmed': 0, 'applied': 0, 'manual': 0, 'refused': 0, 'unknown': 0, 'errors': []}
    amend: list[dict] = []
    with store.transaction('write') as db:
        from . import truth
        cfg = truth.settings(db)
        rows = db.execute("SELECT d.* FROM cockpit_decisions d WHERE d.state='PLACED' AND cardinality(d.orders) > 1 "
                          "AND d.created_at > now() - interval '60 days' AND (d.outcome IS NULL OR NOT (d.outcome ? 'tp1_filled_at')) "
                          "ORDER BY d.created_at FOR UPDATE OF d SKIP LOCKED").fetchall()
        for d in rows:
            d = dict(d)
            try:
                with db.transaction():
                    amend += _one(db, d, cfg, now, out)
            except Exception as exc:  # noqa: BLE001 - one plan never stops the others
                log.exception('Protection step failed for plan %s', d['id'])
                out['errors'].append(f"{d['id']}: {type(exc).__name__}: {exc}"[:300])
    for job in amend:
        _amend_at_broker(job, out)
    _follow_up(out)
    return out


def _one(db, d: dict, cfg: dict, now: datetime, out: dict) -> list[dict]:
    from . import cockpit
    first, took, rest = _tp1(db, d)
    if not first or not took or D(first['remaining']) > 0:
        return []   # no fill evidence that TP1 is complete: a price reaching the level is an observation, not an exit
    held = db.execute('SELECT COALESCE(sum(quantity), 0) AS q FROM pf_positions WHERE account_id=%s AND instrument_id=%s AND mode=%s',
                      (str(first['account_id']), str(first['instrument_id']), first['mode'])).fetchone()['q']
    evidence = {'entry_order': str(first['order_id']), 'position_quantity_after': _txt(held),   # the position as COREI holds it now
                'open_entries': [{'order_id': str(leg['order_id']), 'remaining': _txt(leg['remaining'])} for leg in rest],
                'fills': [{'fill_id': str(x['fill_id']), 'order_id': str(x['order_id']), 'quantity': _txt(x['quantity']), 'price': _txt(x['price']),
                           'at': x['at'].isoformat(), 'linked': x['linked']} for x in took]}
    db.execute("UPDATE cockpit_decisions SET outcome = COALESCE(outcome, '{}'::jsonb) || %s WHERE id=%s",
               (Jsonb({'tp1_filled_at': took[-1]['at'].isoformat()}), d['id']))
    qty = sum((D(x['quantity']) for x in took), Decimal(0))
    cockpit.event(db, d, 'TP1_FILLED', 'protection', f"TP1 is filled: {_txt(qty)} closed at {', '.join(_txt(x['price']) for x in took)} "
                                                     f"({len(took)} exit fill(s) of the first entry)", detail=evidence, orders=[x['order_id'] for x in took])
    out['confirmed'] += 1
    jobs = []
    basis, policy = cfg.get('tp1_stop_basis') or 'ENTRY', cfg.get('tp1_stop') or 'MOVE'
    for leg in rest:
        to = basis_price(db, leg, basis)
        long = leg['side'] == 'BUY'
        has = leg['stop_loss']
        common = {'decision': d, 'leg': leg, 'basis': basis, 'to': to, 'evidence': evidence}
        if has is not None and ((long and D(has) >= to) or (not long and D(has) <= to)):
            _record(db, state='NOT_NEEDED', reason=f'the stop {_txt(has)} is already at or beyond {_txt(to)}', out=out, **common)
        elif policy == 'ALERT':
            _record(db, state='MANUAL_REQUIRED', reason='Plan settings ask for an alert only (tp1_stop = ALERT): move the stop yourself', out=out, **common)
        elif not _broker_holds_stop(db, leg):
            _legs.amend_stop(db, leg, to, 'protection', f"TP1 filled on plan {d['id']}: stop to {basis.replace('_', ' ').lower()}")
            _record(db, state='APPLIED', reason='written where COREI holds the stop', out=out, **common)
        else:
            order = db.execute('SELECT state FROM oms_orders WHERE id=%s', (str(leg['order_id']),)).fetchone()
            from . import oms
            if order and order['state'] in oms.MODIFIABLE:
                # On record as unanswered before the broker is asked: a stop here leaves a visible UNKNOWN, never a second try.
                step = _record(db, state='UNKNOWN', reason='amendment sent to the broker; no answer yet', out=out, **common)
                jobs.append({'step_id': step, 'order_id': leg['order_id'], 'to': to, 'decision_id': d['id']})
            else:
                _record(db, state='MANUAL_REQUIRED', out=out, **common,
                        reason='the broker holds the stop of a filled position and this connection cannot change it from here: '
                               'move it at the broker, then confirm it here')
    return jobs


def _record(db, *, decision: dict, leg: dict, basis: str, to: Decimal, evidence: dict, state: str, reason: str, out: dict) -> UUID | None:
    row = db.execute("""INSERT INTO cockpit_protection_steps(id, decision_id, step, leg_order_id, account_id, mode, basis, from_stop, to_stop, state, reason, evidence)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (decision_id, step, leg_order_id) DO NOTHING RETURNING id""",
                     (uuid4(), decision['id'], STEP, str(leg['order_id']), str(leg['account_id']), leg['mode'], basis, leg['stop_loss'], to, state,
                      reason[:1000], Jsonb(evidence))).fetchone()
    if not row:
        return None   # this step was taken before (a restart, a repeated callback): once only
    _said(db, decision, leg, state, to, reason, out)
    return row['id']


def _said(db, decision: dict, leg: dict, state: str, to: Decimal, reason: str, out: dict) -> None:
    """The plan's history line, the counter and, for an outcome a person must act on, one alert."""
    from . import cockpit
    key = {'APPLIED': 'applied', 'MANUAL_REQUIRED': 'manual', 'REJECTED': 'refused', 'UNKNOWN': 'unknown'}.get(state)
    if key:
        out[key] += 1
    if state == 'NOT_NEEDED':
        return
    words = {'APPLIED': f"stop of the open entry moved from {_txt(leg['stop_loss']) or 'none'} to {_txt(to)}",
             'MANUAL_REQUIRED': f"move the stop of the open entry to {_txt(to)} by hand",
             'REJECTED': f"the broker refused to move the stop to {_txt(to)}",
             'UNKNOWN': f"the broker has not answered the request to move the stop to {_txt(to)}"}[state]
    cockpit.event(db, decision, EVENT[state], 'protection', f'{words} — {reason}', orders=[leg['order_id']],
                  detail={'leg_order_id': str(leg['order_id']), 'from': _txt(leg['stop_loss']), 'to': _txt(to), 'state': state})
    if state in ('MANUAL_REQUIRED', 'REJECTED'):
        cockpit._alert(db, 'WARNING', f"TP1 filled on {decision.get('broker_symbol')} {decision.get('timeframe')}: {words}",
                       f'{reason}. Signal cockpit › Decisions › Protection shows the step and takes your confirmation.',
                       {'symbol': decision.get('broker_symbol'), 'account_id': leg['account_id']})


def _set(step_id, state: str, reason: str, out: dict | None = None, resolution: dict | None = None, actor: str | None = None) -> dict | None:
    with store.transaction('write') as db:
        s = db.execute('SELECT * FROM cockpit_protection_steps WHERE id=%s FOR UPDATE', (str(step_id),)).fetchone()
        if not s or s['state'] == state:
            return None
        row = dict(db.execute('UPDATE cockpit_protection_steps SET state=%s, reason=%s, updated_at=now(), resolution=COALESCE(%s, resolution), '
                              'resolved_by=COALESCE(%s, resolved_by), resolved_at=CASE WHEN %s::text IS NULL THEN resolved_at ELSE now() END '
                              'WHERE id=%s RETURNING *', (state, reason[:1000], Jsonb(resolution) if resolution else None, actor, actor, str(step_id))).fetchone())
        d = dict(db.execute('SELECT * FROM cockpit_decisions WHERE id=%s', (row['decision_id'],)).fetchone())
        leg = _legs.of_order(db, row['leg_order_id'])
        if state == 'APPLIED' and leg:
            _legs.amend_stop(db, leg, row['to_stop'], actor or 'protection', 'the broker confirmed the amended stop')   # COREI's record follows the broker
        shown = {'order_id': row['leg_order_id'], 'account_id': row['account_id'], 'stop_loss': row['from_stop']}
        _said(db, d, shown, state, D(row['to_stop']), reason, out if out is not None else {'applied': 0, 'manual': 0, 'refused': 0, 'unknown': 0})
        return row


UNSUPPORTED = ('no broker amendments', ' amends ', 'amendments on this ticket', 'only a working order')


def _amend_at_broker(job: dict, out: dict) -> None:
    """Ask the order engine to amend the working order's stop (its existing amendment, nothing else). The answer decides
    the step: accepted → APPLIED; refused → REJECTED; this broker or order cannot be amended → MANUAL_REQUIRED; no
    answer → stays UNKNOWN and is read again by _follow_up. Never asked twice."""
    from . import oms
    try:
        o = oms.modify('protect', UUID(str(job['order_id'])), oms.ModifyIn(stop_loss=job['to'], reason=f"TP1 filled on plan {job['decision_id']}: protect the open entry"))
    except HTTPException as exc:
        text = str(exc.detail)
        if exc.status_code not in (409, 422):
            log.warning('Amendment for step %s was not answered: %s', job['step_id'], text)
            return   # 504 and the like: the broker may or may not have done it
        out['unknown'] -= 1
        if any(word in f' {text.lower()} ' for word in UNSUPPORTED):
            _set(job['step_id'], 'MANUAL_REQUIRED', f'this order cannot be amended from here ({text}): move the stop at the broker, then confirm it here', out)
        else:
            _set(job['step_id'], 'REJECTED', text, out)
        return
    except Exception as exc:  # noqa: BLE001 - not answered: stays UNKNOWN and visible
        log.warning('Amendment for step %s was not answered: %s', job['step_id'], exc)
        return
    if o.get('state') == 'REPLACE_PENDING':
        return
    out['unknown'] -= 1
    if o.get('stop_loss') is not None and D(o['stop_loss']) == D(job['to']):
        _set(job['step_id'], 'APPLIED', 'the broker accepted the amended stop', out)
    else:
        _set(job['step_id'], 'REJECTED', 'the order engine did not apply the new stop', out)


def _follow_up(out: dict) -> None:
    """Steps left UNKNOWN: once the order engine has closed the unanswered amendment, the order's own stop tells the result."""
    with store.transaction('read') as db:
        steps = [dict(r) for r in db.execute("SELECT s.id, s.to_stop, o.state, o.stop_loss FROM cockpit_protection_steps s JOIN oms_orders o ON o.id=s.leg_order_id "
                                             "WHERE s.state='UNKNOWN' AND s.updated_at < now() - interval '5 seconds'").fetchall()]
    for s in steps:
        if s['state'] == 'REPLACE_PENDING':
            continue
        if s['stop_loss'] is not None and D(s['stop_loss']) == D(s['to_stop']):
            _set(s['id'], 'APPLIED', 'the look-up found the amended stop working at the broker', out)
        else:
            _set(s['id'], 'REJECTED', 'the look-up found the old stop still working: the amendment was not applied', out)


# ---------- screens ----------

def listing(db, open_only: bool = True, decision_id=None, limit: int = 200) -> list[dict]:
    rows = db.execute(f"""SELECT s.*, d.broker_symbol, d.timeframe, d.side, o.client_order_id, o.quantity, l.remaining, l.stop_loss AS stop_now, l.entry_price
                            FROM cockpit_protection_steps s JOIN cockpit_decisions d ON d.id=s.decision_id JOIN oms_orders o ON o.id=s.leg_order_id
                            LEFT JOIN oms_protection_legs l ON l.order_id=s.leg_order_id
                           WHERE (%s::uuid IS NULL OR s.decision_id=%s::uuid) {"AND s.state = ANY(%s)" if open_only else "AND %s::text[] IS NOT NULL"}
                           ORDER BY s.created_at DESC LIMIT %s""",
                      (decision_id and str(decision_id), decision_id and str(decision_id), list(OPEN_STATES), limit)).fetchall()
    return [store.clean(r) for r in rows]


class ResolveIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    outcome: str = Field(pattern=r'^(MOVED|LEFT)$')
    observed_stop: Decimal | None = Field(None, gt=0, max_digits=38, decimal_places=12)   # MOVED: the stop now seen at the broker
    reason: str = Field(min_length=5, max_length=500)


def resolve(actor: str, step_id: UUID, data: ResolveIn) -> dict:
    """A person closes a step that could not be done from here: the stop was moved at the broker (with the stop they now
    see there), or it is left as it is (with the reason). Needs the right to trade the account. Audited."""
    if data.outcome == 'MOVED' and data.observed_stop is None:
        raise HTTPException(422, 'Give the stop price you now see at the broker.')
    with store.transaction('write') as db:
        s = db.execute('SELECT * FROM cockpit_protection_steps WHERE id=%s FOR UPDATE', (str(step_id),)).fetchone()
        if not s:
            raise HTTPException(404, 'Protection step not found.')
        s = dict(s)
        require_trading_account(db, actor, s['account_id'])
        if s['state'] not in OPEN_STATES:
            raise HTTPException(409, f"This step is already {s['state'].replace('_', ' ').lower()}.")
        state = 'MANUAL_DONE' if data.outcome == 'MOVED' else 'LEFT_AS_IS'
        resolution = {'outcome': data.outcome, 'observed_stop': _txt(data.observed_stop), 'reason': data.reason, 'was': s['state']}
        row = dict(db.execute('UPDATE cockpit_protection_steps SET state=%s, resolution=%s, resolved_by=%s, resolved_at=now(), updated_at=now() '
                              'WHERE id=%s RETURNING *', (state, Jsonb(resolution), actor, str(step_id))).fetchone())
        leg = _legs.of_order(db, s['leg_order_id'])
        if state == 'MANUAL_DONE' and leg:
            _legs.amend_stop(db, leg, data.observed_stop, actor, f'moved at the broker by a person: {data.reason}')   # COREI's record follows the broker
        from . import cockpit
        d = dict(db.execute('SELECT * FROM cockpit_decisions WHERE id=%s', (s['decision_id'],)).fetchone())
        cockpit.event(db, d, EVENT[state], actor, data.reason + (f' — stop now {_txt(data.observed_stop)} at the broker' if data.observed_stop else ''),
                      orders=[s['leg_order_id']], detail=resolution)
        store.audit(db, actor, 'RESOLVE_PROTECTION', 'protection_step', step_id, store.clean(s), store.clean(row), data.reason)
        return store.clean(row)
