"""Options structure runs on paper (1.31.0, SI-20/U4): a multi-leg structure opened, adjusted and closed as one run, with
the leg order, the stop on an unknown leg and the Greeks limits that keep a hedged structure hedged.

Why it exists: 1.30.0 previewed structures but could not run one. Tradetron runs a structure as sets with entry, repair
(adjust) and exit; Sensibull and Navia show Greeks and margin before any leg is placed and place all legs together. The
risk nobody shows is the half-filled structure: the hedge does not fill and a short option stands naked.
Purpose: greeks(legs, forward, vol) (finite differences on Black-76: delta per point, vega per vol point, theta per day,
Decimal); open_run(actor, data) — hedges (bought legs) first, then shorts; an UNKNOWN leg halts the run and nothing
after it is sent; resolve_leg(); adjust(actor, run, action) — shift the structure, close a leg or add one, refused when
the result breaks the Greeks limits; mark(); close(); runs().
1.32.0 (SI-20): execution OMS sends each leg as an order ticket through the order engine (paper accounts, or a real broker
account when Strategy settings › studio.options_live is on and a Risk approver opens it), legs resolved to the instrument
master's option contracts; a trigger arms a structure on a run's target (LONG / SHORT / ANY) and closes it when the target
turns away (the strategy monitor checks every minute).
Must never: send to a broker without options_live and a Risk approver; resend a leg whose outcome is UNKNOWN (a person
resolves it); open a short leg before its hedge; send the next leg while one is working, rejected or unknown; use float
for money.
Dependencies: stratintel.options (preview), riskintel.span (Black-76, market, SPAN). Consumers: studio_api.
Architectural position: Stage 4/5 boundary, options execution on paper.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from ..riskintel import span
from ..stratintel import options

C2, C4 = Decimal('0.01'), Decimal('0.0001')
ONE_PT, ONE_VOL = Decimal(1), Decimal('0.01')


class Limits(BaseModel):
    model_config = ConfigDict(extra='forbid')
    max_abs_delta: Decimal | None = Field(None, ge=0)      # net delta in underlying units (lots × lot size × leg delta)
    max_abs_vega: Decimal | None = Field(None, ge=0)       # money per 1 vol point
    min_theta: Decimal | None = None                        # money per day (e.g. ≥ 0 for a credit structure)
    max_loss: Decimal | None = Field(None, gt=0)           # stop the run when the marked loss reaches this


class Trigger(BaseModel):
    model_config = ConfigDict(extra='forbid')
    deployment_id: UUID
    on: Literal['LONG', 'SHORT', 'ANY'] = 'ANY'
    close_when_target_changes: bool = True


class RunIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    preview: options.PreviewIn
    limits: Limits = Field(default_factory=Limits)
    mode: Literal['PAPER', 'LIVE'] = 'PAPER'
    execution: Literal['MODEL', 'OMS'] = 'MODEL'        # MODEL: paper fills at the model price; OMS: real order tickets (paper or broker account)
    account_id: UUID | None = None                      # OMS: the account the legs are sent to
    trigger: Trigger | None = None                      # arm now, open when the run's target turns to the side
    strategy_version_id: UUID | None = None
    spread_pct: Decimal = Field(Decimal('0.5'), ge=0, le=20, description='Paper fill: model price ± this % (buy pays up, sell receives less)')
    unknown_leg: int | None = Field(None, ge=0, le=20, description='Drill: treat this leg (in sending order) as UNKNOWN')
    reason: str = Field(min_length=5, max_length=500)


class AdjustIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['SHIFT', 'CLOSE_LEG', 'ADD_LEG']
    steps: int = Field(0, ge=-50, le=50)                     # SHIFT: strike steps (all legs move together)
    leg: int | None = Field(None, ge=0, le=20)               # CLOSE_LEG
    new_leg: options.LegIn | None = None                     # ADD_LEG
    reason: str = Field(min_length=5, max_length=500)


def _j(x):
    return json.loads(json.dumps(x, default=str))


def _price(kind: str, f: Decimal, k: Decimal | None, days: int, vol: Decimal) -> Decimal:
    if kind == 'FUT':
        return f
    now = datetime.now(timezone.utc)
    return span.black76(kind, f, k, span.years(now, (now + timedelta(days=days)).date()), vol)


def greeks(legs: list[dict], f: Decimal, vol: Decimal, lot_size: Decimal) -> dict:
    """Net delta (underlying units), gamma, vega (money per 1 vol point) and theta (money per day) of the open legs."""
    d = g = v = th = Decimal(0)
    for leg in legs:
        if leg.get('status') != 'FILLED':
            continue
        q = Decimal(leg['lots']) * lot_size
        kind, k, days = leg['kind'], Decimal(leg['strike']) if leg.get('strike') else None, int(leg['expiry_days'])
        if kind == 'FUT':
            d += q
            continue
        up, dn, mid = _price(kind, f + ONE_PT, k, days, vol), _price(kind, f - ONE_PT, k, days, vol), _price(kind, f, k, days, vol)
        d += q * (up - dn) / 2
        g += q * (up - 2 * mid + dn)
        v += q * (_price(kind, f, k, days, vol + ONE_VOL) - mid)
        th += q * (_price(kind, f, k, max(days - 1, 0), vol) - mid) if days > 0 else Decimal(0)
    return {'delta': str(d.quantize(C4)), 'gamma': str(g.quantize(C4)), 'vega': str(v.quantize(C2)), 'theta': str(th.quantize(C2))}


def _breaches(gr: dict, lim: dict) -> list[str]:
    out = []
    if lim.get('max_abs_delta') not in (None, '') and abs(Decimal(gr['delta'])) > Decimal(str(lim['max_abs_delta'])):
        out.append(f"net delta {gr['delta']} beyond ±{lim['max_abs_delta']}")
    if lim.get('max_abs_vega') not in (None, '') and abs(Decimal(gr['vega'])) > Decimal(str(lim['max_abs_vega'])):
        out.append(f"net vega {gr['vega']} beyond ±{lim['max_abs_vega']}")
    if lim.get('min_theta') not in (None, '') and Decimal(gr['theta']) < Decimal(str(lim['min_theta'])):
        out.append(f"net theta {gr['theta']} below {lim['min_theta']}")
    return out


def _fill(leg: dict, spread_pct: Decimal) -> Decimal:
    p = Decimal(leg['price'])
    adj = p * spread_pct / 100
    return (p + adj if leg['lots'] > 0 else p - adj).quantize(C2)


def _send(legs: list[dict], spread_pct: Decimal, unknown_at: int | None, events: list) -> str:
    """Hedges (bought legs) first, then shorts. An UNKNOWN leg stops the sending; nothing after it goes out."""
    order = sorted((i for i in range(len(legs)) if legs[i].get('status') == 'PENDING'), key=lambda i: (legs[i]['lots'] < 0, i))
    for n, i in enumerate(order):
        leg = legs[i]
        if unknown_at is not None and n == unknown_at:
            leg['status'] = 'UNKNOWN'
            events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'LEG_UNKNOWN', 'leg': i,
                           'detail': 'outcome unknown: the run is halted, later legs are not sent, and this leg is never re-sent; resolve it'})
            for j in order[n + 1:]:
                legs[j]['status'] = 'NOT_SENT'
            return 'HALTED'
        leg['status'], leg['filled_price'] = 'FILLED', str(_fill(leg, spread_pct))
        events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'LEG_FILLED', 'leg': i, 'side': 'BUY' if leg['lots'] > 0 else 'SELL',
                       'price': leg['filled_price']})
    return 'OPEN'


def _market(db, und: str, pv: dict) -> tuple[Decimal, Decimal]:
    f, iv, _src = span._market(db, und)
    f = Decimal(str(pv.get('forward'))) if pv.get('forward') else f
    if f is None:
        raise HTTPException(409, f'No forward price for {und}: give one.')
    p = span._param(db, und)
    vol = Decimal(str(pv['vol_pct'])) / 100 if pv.get('vol_pct') else (iv or Decimal(p['default_vol_pct']) / 100)
    return f, vol


def _check_live(db, data: RunIn, roles: frozenset) -> None:
    from ..stratintel import settings as sis
    if data.mode != 'LIVE':
        if data.execution == 'OMS':
            acc = db.execute('SELECT id FROM cfg_accounts WHERE id=%s', (str(data.account_id),)).fetchone() if data.account_id else None
            if not acc:
                raise HTTPException(422, 'OMS execution needs the account the legs are sent to.')
        return
    if not sis.get(db)['studio'].get('options_live'):
        raise HTTPException(409, 'Live structures are off (Strategy intelligence settings › studio.options_live): structures run on paper first.')
    if 'RISK_APPROVER' not in roles:
        raise HTTPException(403, 'Opening a live structure needs the Risk approver role.')
    if data.execution != 'OMS' or not data.account_id:
        raise HTTPException(422, 'A live structure is sent through the order engine: choose OMS execution and the broker account.')


def open_run(actor: str, data: RunIn, roles: frozenset = frozenset()) -> dict:
    with store.transaction('write') as db:
        _check_live(db, data, roles)
    if data.trigger:
        return _arm(actor, data)
    if data.execution == 'OMS':
        return _open_oms(actor, data)
    with store.transaction('write') as db:
        pv = options.preview(db, data.preview)
        legs = [{'kind': x['kind'], 'strike': x['strike'], 'lots': x['lots'], 'expiry_days': x['expiry_days'], 'price': x['price'], 'status': 'PENDING'}
                for x in pv['legs']]
        f, vol = Decimal(pv['forward']), Decimal(pv['vol_pct']) / 100
        lim = data.limits.model_dump(mode='json')
        planned = greeks([{**x, 'status': 'FILLED'} for x in legs], f, vol, data.preview.lot_size)
        problems = _breaches(planned, lim)
        if problems:
            raise HTTPException(409, 'The structure breaks its Greeks limits before it is opened: ' + '; '.join(problems))
        events = [{'at': datetime.now(timezone.utc).isoformat(), 'event': 'PLANNED', 'detail': f"{pv['structure']} {len(legs)} legs, margin {pv['margin']['total']}"}]
        status = _send(legs, data.spread_pct, data.unknown_leg, events)
        gr = greeks(legs, f, vol, data.preview.lot_size)
        row = db.execute("""INSERT INTO si_structure_runs(id, strategy_version_id, underlying, mode, status, structure, legs, limits, greeks, events, reason, created_by)
                            VALUES (%s,%s,%s,'PAPER',%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                         (uuid4(), str(data.strategy_version_id) if data.strategy_version_id else None, data.preview.underlying, status, data.preview.structure,
                          Jsonb(_j(legs)), Jsonb(_j({**lim, 'lot_size': str(data.preview.lot_size), 'spread_pct': str(data.spread_pct),
                                                     'strike_step': str(data.preview.strike_step), 'preview': data.preview.model_dump(mode='json')})),
                          Jsonb(gr), Jsonb(events), data.reason, actor)).fetchone()
        store.audit(db, actor, 'OPEN_STRUCTURE_RUN', 'si_structure_run', row['id'], None, store.clean(dict(row)), data.reason)
        return store.clean(row)


def _load(db, run_id) -> dict:
    r = db.execute('SELECT * FROM si_structure_runs WHERE id=%s FOR UPDATE', (str(run_id),)).fetchone()
    if not r:
        raise HTTPException(404, 'Structure run not found.')
    return dict(r)


def resolve_leg(actor: str, run_id: UUID, leg: int, outcome: Literal['FILLED', 'NOT_FILLED'], price: Decimal | None, reason: str,
                evidence: dict | None = None) -> dict:
    """A person resolves an UNKNOWN leg (from the broker's order book or a call). FILLED continues the sending; NOT_FILLED
    leaves the run HALTED (re-sending is a new decision, never automatic)."""
    with store.transaction('write') as db:
        r = _load(db, run_id)
        legs, events = r['legs'], r['events']
        if leg >= len(legs) or legs[leg]['status'] not in ('UNKNOWN', 'WORKING'):
            raise HTTPException(409, 'That leg is not unknown or working.')
        lim = r['limits']
        legs[leg]['status'] = outcome
        if outcome == 'FILLED':
            legs[leg]['filled_price'] = str(price if price is not None else _fill(legs[leg], Decimal(lim['spread_pct'])))
        events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'LEG_RESOLVED', 'leg': leg, 'outcome': outcome, 'by': actor, 'reason': reason,
                       **(evidence or {})})   # 1.48.0 (EX-06): what was seen at the broker, or why nothing could be
        status = 'HALTED'
        if outcome == 'FILLED':
            for x in legs:
                if x['status'] == 'NOT_SENT':
                    x['status'] = 'PENDING'
            if r['execution'] == 'OMS':   # the remaining legs go through the order engine (new keys: nothing is re-sent)
                n = sum(1 for e in events if e.get('event') == 'LEG_RESOLVED')
                status = _send_oms(actor, r['id'], legs, r['underlying'], r['account_id'], r['mode'], Decimal(lim['lot_size']), events, n)
            else:
                status = _send(legs, Decimal(lim['spread_pct']), None, events)
        f, vol = _market(db, r['underlying'], lim['preview'])
        row = db.execute('UPDATE si_structure_runs SET legs=%s, events=%s, status=%s, greeks=%s, updated_at=now() WHERE id=%s RETURNING *',
                         (Jsonb(legs), Jsonb(events), status, Jsonb(greeks(legs, f, vol, Decimal(lim['lot_size']))), str(run_id))).fetchone()
        store.audit(db, actor, 'RESOLVE_STRUCTURE_LEG', 'si_structure_run', run_id, None, store.clean(dict(row)), reason)
        return store.clean(row)


def adjust(actor: str, run_id: UUID, data: AdjustIn) -> dict:
    with store.transaction('write') as db:
        r = _load(db, run_id)
        if r['status'] != 'OPEN':
            raise HTTPException(409, f"The run is {r['status']}: adjust only an open structure (resolve or close it first).")
        lim, legs, events = r['limits'], [dict(x) for x in r['legs']], list(r['events'])
        f, vol = _market(db, r['underlying'], lim['preview'])
        step = Decimal(lim['strike_step'])
        closing = []
        if data.action == 'SHIFT':
            new = []
            for x in legs:
                if x['status'] != 'FILLED':
                    continue
                closing.append(x)
                k = Decimal(x['strike']) + step * data.steps if x.get('strike') else None
                new.append({**x, 'strike': str(k) if k else None, 'price': str(_price(x['kind'], f, k, int(x['expiry_days']), vol).quantize(C2)),
                            'status': 'PENDING', 'filled_price': None})
            proposed = new
        elif data.action == 'CLOSE_LEG':
            if data.leg is None or data.leg >= len(legs) or legs[data.leg]['status'] != 'FILLED':
                raise HTTPException(422, 'Choose a filled leg to close.')
            closing = [legs[data.leg]]
            proposed = [x for i, x in enumerate(legs) if i != data.leg and x['status'] == 'FILLED']
        else:
            if not data.new_leg:
                raise HTTPException(422, 'Give the leg to add.')
            nl = data.new_leg
            proposed = [x for x in legs if x['status'] == 'FILLED'] + [{'kind': nl.kind, 'strike': str(nl.strike) if nl.strike else None, 'lots': nl.lots,
                                                                        'expiry_days': nl.expiry_days, 'status': 'PENDING',
                                                                        'price': str(_price(nl.kind, f, nl.strike, nl.expiry_days, vol).quantize(C2))}]
        after = greeks([{**x, 'status': 'FILLED'} for x in proposed], f, vol, Decimal(lim['lot_size']))
        problems = _breaches(after, lim)
        if problems:
            raise HTTPException(409, 'Adjustment refused: it breaks the Greeks limits: ' + '; '.join(problems))
        realised = Decimal(0)
        for x in closing:   # close at the current model price, paying the spread
            now_p = _price(x['kind'], f, Decimal(x['strike']) if x.get('strike') else None, int(x['expiry_days']), vol)
            exit_p = now_p * (1 - Decimal(lim['spread_pct']) / 100) if x['lots'] > 0 else now_p * (1 + Decimal(lim['spread_pct']) / 100)
            realised += (exit_p - Decimal(x['filled_price'])) * x['lots'] * Decimal(lim['lot_size'])
            x['status'] = 'CLOSED'
            events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'LEG_CLOSED', 'strike': x.get('strike'), 'kind': x['kind'],
                           'price': str(exit_p.quantize(C2))})
        sending = [x for x in proposed if x['status'] == 'PENDING']
        all_legs = legs + sending   # closed legs stay on the record; new legs are sent hedges first
        status = _send(all_legs, Decimal(lim['spread_pct']), None, events) if sending else 'OPEN'
        events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'ADJUSTED', 'action': data.action, 'by': actor, 'reason': data.reason})
        row = db.execute('UPDATE si_structure_runs SET legs=%s, events=%s, status=%s, greeks=%s, pnl=pnl+%s, updated_at=now() WHERE id=%s RETURNING *',
                         (Jsonb(_j(all_legs)), Jsonb(_j(events)), status, Jsonb(greeks(all_legs, f, vol, Decimal(lim['lot_size']))),
                          realised.quantize(C2), str(run_id))).fetchone()
        store.audit(db, actor, 'ADJUST_STRUCTURE_RUN', 'si_structure_run', run_id, None, store.clean(dict(row)), data.reason)
        return store.clean(row)


def mark(db, r: dict) -> dict:
    """Open P&L at the current forward and volatility, the Greeks, and the max-loss stop."""
    lim = r['limits']
    f, vol = _market(db, r['underlying'], lim['preview'])
    unreal = Decimal(0)
    for x in r['legs']:
        if x['status'] == 'FILLED':
            now_p = _price(x['kind'], f, Decimal(x['strike']) if x.get('strike') else None, int(x['expiry_days']), vol)
            unreal += (now_p - Decimal(x['filled_price'])) * x['lots'] * Decimal(lim['lot_size'])
    total = Decimal(r['pnl']) + unreal
    stop = lim.get('max_loss') not in (None, '') and total <= -Decimal(str(lim['max_loss']))
    return {'forward': str(f), 'vol_pct': str((vol * 100).quantize(C2)), 'realised': str(Decimal(r['pnl']).quantize(C2)),
            'unrealised': str(unreal.quantize(C2)), 'total': str(total.quantize(C2)), 'greeks': greeks(r['legs'], f, vol, Decimal(lim['lot_size'])),
            'max_loss_hit': bool(stop), 'breaches': _breaches(greeks(r['legs'], f, vol, Decimal(lim['lot_size'])), lim)}


def _close_oms(actor: str, r: dict, reason: str) -> dict:
    """Close an order-engine structure: buy back the shorts first, then sell the hedges (it stays hedged while closing).
    A closing order that does not fill halts the close; nothing is re-sent."""
    from ..trading import oms
    legs, events = [dict(x) for x in r['legs']], list(r['events'])
    realised, status = Decimal(r['pnl']), 'CLOSED'
    for i in sorted((i for i in range(len(legs)) if legs[i]['status'] == 'FILLED'), key=lambda i: (legs[i]['lots'] > 0, i)):
        leg = legs[i]
        try:
            o = oms.ticket(actor, oms.TicketIn(account_id=r['account_id'], instrument_id=leg['instrument_id'], side='SELL' if leg['lots'] > 0 else 'BUY',
                                               quantity=Decimal(leg['quantity']), mode='BROKER' if r['mode'] == 'LIVE' else 'PAPER',
                                               ticket_key=f"st{str(r['id'])[:8]}c{i}", reason=f'close structure leg {i}: {reason}'[:500]))
        except HTTPException as exc:
            o = {'state': 'REJECTED', 'reasons': [str(exc.detail)]}
        if o.get('state') != 'FILLED':
            leg['close_status'] = o.get('state') or 'UNKNOWN'
            events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'CLOSE_HALTED', 'leg': i, 'detail': f"closing order {leg['close_status']}"})
            status = 'HALTED'
            break
        px = Decimal(str(o.get('avg_fill_price')))
        realised += (px - Decimal(leg['filled_price'])) * Decimal(leg['lots']) * (Decimal(leg['quantity']) / abs(Decimal(leg['lots'])))
        leg['status'], leg['exit_price'] = 'CLOSED', str(px.quantize(C2))
        events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'LEG_CLOSED', 'leg': i, 'price': leg['exit_price'], 'order_id': str(o.get('id'))})
    events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'CLOSED' if status == 'CLOSED' else 'CLOSING_HALTED', 'by': actor, 'reason': reason})
    with store.transaction('write') as db:
        row = db.execute('UPDATE si_structure_runs SET legs=%s, events=%s, status=%s, pnl=%s, updated_at=now() WHERE id=%s RETURNING *',
                         (Jsonb(_j(legs)), Jsonb(_j(events)), status, realised.quantize(C2), str(r['id']))).fetchone()
        store.audit(db, actor, 'CLOSE_STRUCTURE_RUN', 'si_structure_run', r['id'], None, store.clean(dict(row)), reason)
        return store.clean(row)


def close(actor: str, run_id: UUID, reason: str) -> dict:
    with store.transaction('read') as db:
        r0 = db.execute('SELECT * FROM si_structure_runs WHERE id=%s', (str(run_id),)).fetchone()
    if r0 and r0['execution'] == 'OMS' and r0['status'] in ('OPEN', 'HALTED'):
        if any(x['status'] in ('UNKNOWN', 'WORKING') for x in r0['legs']):
            raise HTTPException(409, 'A leg is unknown or still working: resolve it before closing.')
        return _close_oms(actor, dict(r0), reason)
    if r0 and r0['status'] == 'ARMED':
        with store.transaction('write') as db:
            row = db.execute("UPDATE si_structure_runs SET status='CLOSED', events = events || %s::jsonb, updated_at=now() WHERE id=%s RETURNING *",
                             (Jsonb([{'at': datetime.now(timezone.utc).isoformat(), 'event': 'DISARMED', 'by': actor, 'reason': reason}]), str(run_id))).fetchone()
            store.audit(db, actor, 'CLOSE_STRUCTURE_RUN', 'si_structure_run', run_id, None, store.clean(dict(row)), reason)
            return store.clean(row)
    with store.transaction('write') as db:
        r = _load(db, run_id)
        if r['status'] == 'CLOSED':
            raise HTTPException(409, 'Already closed.')
        if any(x['status'] == 'UNKNOWN' for x in r['legs']):
            raise HTTPException(409, 'A leg is UNKNOWN: resolve it before closing (its outcome decides what there is to close).')
        m = mark(db, r)
        legs = [{**x, 'status': 'CLOSED'} if x['status'] == 'FILLED' else x for x in r['legs']]
        events = r['events'] + [{'at': datetime.now(timezone.utc).isoformat(), 'event': 'CLOSED', 'by': actor, 'reason': reason, 'pnl': m['total']}]
        row = db.execute("UPDATE si_structure_runs SET legs=%s, events=%s, status='CLOSED', pnl=%s, updated_at=now() WHERE id=%s RETURNING *",
                         (Jsonb(legs), Jsonb(events), Decimal(m['total']), str(run_id))).fetchone()
        store.audit(db, actor, 'CLOSE_STRUCTURE_RUN', 'si_structure_run', run_id, None, store.clean(dict(row)), reason)
        return store.clean(row)


def runs(db) -> list[dict]:
    out = []
    for r in db.execute('SELECT * FROM si_structure_runs ORDER BY created_at DESC LIMIT 100').fetchall():
        x = store.clean(r)
        if r['status'] in ('OPEN', 'HALTED'):
            try:
                x['mark'] = mark(db, dict(r))
            except HTTPException as exc:
                x['mark'] = {'problem': exc.detail}
        out.append(x)
    return out


# ---------- 1.32.0: order-engine legs, triggers ----------

def _plan(db, data: RunIn) -> tuple[dict, list[dict], Decimal, Decimal, dict]:
    pv = options.preview(db, data.preview)
    legs = [{'kind': x['kind'], 'strike': x['strike'], 'lots': x['lots'], 'expiry_days': x['expiry_days'], 'price': x['price'], 'status': 'PENDING'}
            for x in pv['legs']]
    f, vol = Decimal(pv['forward']), Decimal(pv['vol_pct']) / 100
    lim = data.limits.model_dump(mode='json')
    problems = _breaches(greeks([{**x, 'status': 'FILLED'} for x in legs], f, vol, data.preview.lot_size), lim)
    if problems:
        raise HTTPException(409, 'The structure breaks its Greeks limits before it is opened: ' + '; '.join(problems))
    return pv, legs, f, vol, lim


def _limits_blob(data: RunIn, lim: dict) -> dict:
    return {**lim, 'lot_size': str(data.preview.lot_size), 'spread_pct': str(data.spread_pct), 'strike_step': str(data.preview.strike_step),
            'preview': data.preview.model_dump(mode='json')}


def _arm(actor: str, data: RunIn) -> dict:
    with store.transaction('write') as db:
        dep = db.execute('SELECT id, status FROM cfg_deployments WHERE id=%s', (str(data.trigger.deployment_id),)).fetchone()
        if not dep:
            raise HTTPException(404, 'The trigger run was not found.')
        pv, legs, f, vol, lim = _plan(db, data)   # validated now; priced again when it opens
        req = data.model_dump(mode='json')
        req['trigger'] = None
        row = db.execute("""INSERT INTO si_structure_runs(id, strategy_version_id, underlying, mode, status, structure, legs, limits, events, reason, created_by,
                            execution, account_id, trigger, request) VALUES (%s,%s,%s,%s,'ARMED',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                         (uuid4(), str(data.strategy_version_id) if data.strategy_version_id else None, data.preview.underlying, data.mode,
                          data.preview.structure, Jsonb(_j(legs)), Jsonb(_j(_limits_blob(data, lim))),
                          Jsonb([{'at': datetime.now(timezone.utc).isoformat(), 'event': 'ARMED', 'detail': f"opens when run {data.trigger.deployment_id} turns {data.trigger.on}"}]),
                          data.reason, actor, data.execution, str(data.account_id) if data.account_id else None,
                          Jsonb(data.trigger.model_dump(mode='json')), Jsonb(req))).fetchone()
        store.audit(db, actor, 'ARM_STRUCTURE_RUN', 'si_structure_run', row['id'], None, store.clean(dict(row)), data.reason)
        return store.clean(row)


def _contract(db, und: str, leg: dict) -> dict | None:
    """The option (or future) contract a leg points at: same underlying, type and strike, expiry nearest the leg's days."""
    target = datetime.now(timezone.utc).date() + timedelta(days=int(leg['expiry_days']))
    if leg['kind'] == 'FUT':
        return db.execute("""SELECT id, symbol, lot_size FROM cfg_instruments WHERE underlying=%s AND asset_class='FUTURE' AND expiry >= current_date
                             ORDER BY abs(expiry - %s::date), expiry LIMIT 1""", (und, target)).fetchone()
    return db.execute("""SELECT id, symbol, lot_size FROM cfg_instruments WHERE underlying=%s AND asset_class='OPTION' AND option_type=%s AND strike=%s
                         AND expiry >= current_date ORDER BY abs(expiry - %s::date), expiry LIMIT 1""", (und, leg['kind'], Decimal(str(leg['strike'])), target)).fetchone()


def _send_oms(actor: str, run_id, legs: list[dict], und: str, account_id, mode: str, lot_size: Decimal, events: list, n: int) -> str:
    """Hedges first; each leg one ticket (idempotent key); stop at the first leg that is not FILLED."""
    from ..trading import oms
    order = sorted((i for i in range(len(legs)) if legs[i].get('status') == 'PENDING'), key=lambda i: (legs[i]['lots'] < 0, i))
    for k, i in enumerate(order):
        leg = legs[i]
        with store.transaction('read') as db:
            ins = _contract(db, und, leg)
        if not ins:
            leg['status'] = 'REJECTED'
            events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'LEG_REJECTED', 'leg': i,
                           'detail': f"no {leg['kind']} {leg.get('strike') or ''} contract of {und} in the instrument master"})
            for j in order[k + 1:]:
                legs[j]['status'] = 'NOT_SENT'
            return 'HALTED'
        qty = Decimal(abs(leg['lots'])) * (Decimal(str(ins['lot_size'])) if ins.get('lot_size') else lot_size)
        try:
            o = oms.ticket(actor, oms.TicketIn(account_id=account_id, instrument_id=ins['id'], side='BUY' if leg['lots'] > 0 else 'SELL', quantity=qty,
                                               mode='BROKER' if mode == 'LIVE' else 'PAPER', ticket_key=f'st{str(run_id)[:8]}l{i}n{n}',
                                               reason=f'structure leg {i}: {leg["kind"]} {leg.get("strike") or ""}'[:500]))
        except HTTPException as exc:
            o = {'state': 'REJECTED', 'id': None, 'reasons': [str(exc.detail)]}
        leg |= {'order_id': str(o.get('id')) if o.get('id') else None, 'instrument_id': str(ins['id']), 'symbol': ins['symbol'], 'quantity': str(qty)}
        state = o.get('state')
        if state == 'FILLED':
            leg['status'], leg['filled_price'] = 'FILLED', str(Decimal(str(o.get('avg_fill_price') or leg['price'])).quantize(C2))
            events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'LEG_FILLED', 'leg': i, 'side': 'BUY' if leg['lots'] > 0 else 'SELL',
                           'price': leg['filled_price'], 'order_id': leg['order_id']})
            continue
        leg['status'] = 'UNKNOWN' if state == 'UNKNOWN' else ('REJECTED' if state in ('REJECTED', 'CANCELLED', 'EXPIRED') else 'WORKING')
        events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': f"LEG_{leg['status']}", 'leg': i, 'order_id': leg['order_id'],
                       'detail': '; '.join(o.get('reasons') or []) if isinstance(o.get('reasons'), list) else str(o.get('reasons') or '')})
        for j in order[k + 1:]:
            legs[j]['status'] = 'NOT_SENT'
        return 'HALTED'
    return 'OPEN'


def _open_oms(actor: str, data: RunIn, run_id=None) -> dict:
    with store.transaction('write') as db:
        pv, legs, f, vol, lim = _plan(db, data)
        events = [{'at': datetime.now(timezone.utc).isoformat(), 'event': 'PLANNED', 'detail': f"{pv['structure']} {len(legs)} legs through the order engine"}]
        if run_id:
            row = db.execute("UPDATE si_structure_runs SET status='OPENING', legs=%s, events=events || %s::jsonb, updated_at=now() WHERE id=%s RETURNING *",
                             (Jsonb(_j(legs)), Jsonb(events), str(run_id))).fetchone()
        else:
            row = db.execute("""INSERT INTO si_structure_runs(id, strategy_version_id, underlying, mode, status, structure, legs, limits, events, reason, created_by,
                                execution, account_id, request) VALUES (%s,%s,%s,%s,'OPENING',%s,%s,%s,%s,%s,%s,'OMS',%s,%s) RETURNING *""",
                             (uuid4(), str(data.strategy_version_id) if data.strategy_version_id else None, data.preview.underlying, data.mode,
                              data.preview.structure, Jsonb(_j(legs)), Jsonb(_j(_limits_blob(data, lim))), Jsonb(events), data.reason, actor,
                              str(data.account_id), Jsonb(data.model_dump(mode='json')))).fetchone()
            store.audit(db, actor, 'OPEN_STRUCTURE_RUN', 'si_structure_run', row['id'], None, store.clean(dict(row)), data.reason)
        rid, events = row['id'], list(row['events'])
    status = _send_oms(actor, rid, legs, data.preview.underlying, data.account_id, data.mode, data.preview.lot_size, events, 0)
    with store.transaction('write') as db:
        row = db.execute('UPDATE si_structure_runs SET legs=%s, events=%s, status=%s, greeks=%s, updated_at=now() WHERE id=%s RETURNING *',
                         (Jsonb(_j(legs)), Jsonb(_j(events)), status, Jsonb(greeks(legs, f, vol, data.preview.lot_size)), str(rid))).fetchone()
        return store.clean(row)


def _latest_target(db, deployment_id, since) -> str | None:
    r = db.execute('SELECT target FROM si_traces WHERE deployment_id=%s AND at >= %s ORDER BY at DESC LIMIT 1', (str(deployment_id), since)).fetchone()
    return r['target'] if r else None


def auto_due(holder: str = 'strategy-monitor') -> int:
    """ARMED structures open when their run's target turns to the trigger side; OPEN ones with a trigger close when it turns
    away. Called by the strategy monitor."""
    from ..stratintel import settings as sis
    with store.transaction('read') as db:
        if not sis.get(db).get('structures', {}).get('auto_entry', True):
            return 0
        armed = [dict(r) for r in db.execute("SELECT * FROM si_structure_runs WHERE status='ARMED'").fetchall()]
        open_ = [dict(r) for r in db.execute("SELECT * FROM si_structure_runs WHERE status='OPEN' AND trigger <> '{}'::jsonb").fetchall()]
        targets = {}
        for r in armed + open_:
            targets[r['id']] = _latest_target(db, r['trigger']['deployment_id'], r['created_at'])
    n = 0
    for r in armed:
        t, want = targets[r['id']], r['trigger'].get('on', 'ANY')
        if t in ('LONG', 'SHORT') and (want == 'ANY' or t == want):
            data = RunIn.model_validate(r['request'])
            try:
                if data.execution == 'OMS':
                    _open_oms(holder, data, r['id'])
                    with store.transaction('write') as db:
                        db.execute('UPDATE si_structure_runs SET trigger=trigger || %s WHERE id=%s', (Jsonb({'opened_on': t}), str(r['id'])))
                else:
                    with store.transaction('write') as db:
                        pv, legs, f, vol, lim = _plan(db, data)
                        events = list(r['events']) + [{'at': datetime.now(timezone.utc).isoformat(), 'event': 'TRIGGERED', 'detail': f'run target {t}'}]
                        status = _send(legs, data.spread_pct, None, events)
                        db.execute('UPDATE si_structure_runs SET legs=%s, events=%s, status=%s, greeks=%s, trigger=trigger || %s, updated_at=now() WHERE id=%s',
                                   (Jsonb(_j(legs)), Jsonb(_j(events)), status, Jsonb(greeks(legs, f, vol, data.preview.lot_size)),
                                    Jsonb({'opened_on': t}), str(r['id'])))
                n += 1
            except HTTPException as exc:
                with store.transaction('write') as db:
                    db.execute("UPDATE si_structure_runs SET events = events || %s::jsonb, updated_at=now() WHERE id=%s",
                               (Jsonb([{'at': datetime.now(timezone.utc).isoformat(), 'event': 'TRIGGER_REFUSED', 'detail': str(exc.detail)[:300]}]), str(r['id'])))
    for r in open_:
        t, opened = targets[r['id']], r['trigger'].get('opened_on')
        if r['trigger'].get('close_when_target_changes', True) and opened and t and t != opened:
            try:
                close(holder, r['id'], f'trigger: run target turned {t}')
                n += 1
            except HTTPException:
                pass
    return n
