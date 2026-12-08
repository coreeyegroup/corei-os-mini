"""Options structure runs on paper (1.31.0, SI-20/U4): a multi-leg structure opened, adjusted and closed as one run, with
the leg order, the stop on an unknown leg and the Greeks limits that keep a hedged structure hedged.

Why it exists: 1.30.0 previewed structures but could not run one. Tradetron runs a structure as sets with entry, repair
(adjust) and exit; Sensibull and Navia show Greeks and margin before any leg is placed and place all legs together. The
risk nobody shows is the half-filled structure: the hedge does not fill and a short option stands naked.
Purpose: greeks(legs, forward, vol) (finite differences on Black-76: delta per point, vega per vol point, theta per day,
Decimal); open_run(actor, data) — hedges (bought legs) first, then shorts; an UNKNOWN leg halts the run and nothing
after it is sent; resolve_leg(); adjust(actor, run, action) — shift the structure, close a leg or add one, refused when
the result breaks the Greeks limits; mark(); close(); runs().
Must never: send anything to a broker (paper only in this release: fills are simulated at the model price plus the
configured spread); resend a leg whose outcome is UNKNOWN (a person resolves it); open a short leg before its hedge;
use float for money.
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


class RunIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    preview: options.PreviewIn
    limits: Limits = Field(default_factory=Limits)
    mode: Literal['PAPER', 'LIVE'] = 'PAPER'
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


def open_run(actor: str, data: RunIn) -> dict:
    if data.mode == 'LIVE':
        raise HTTPException(409, 'Live structure execution is not enabled in this release: structures run on paper first (owner decision 4).')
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


def resolve_leg(actor: str, run_id: UUID, leg: int, outcome: Literal['FILLED', 'NOT_FILLED'], price: Decimal | None, reason: str) -> dict:
    """A person resolves an UNKNOWN leg (from the broker's order book or a call). FILLED continues the sending; NOT_FILLED
    leaves the run HALTED (re-sending is a new decision, never automatic)."""
    with store.transaction('write') as db:
        r = _load(db, run_id)
        legs, events = r['legs'], r['events']
        if leg >= len(legs) or legs[leg]['status'] != 'UNKNOWN':
            raise HTTPException(409, 'That leg is not UNKNOWN.')
        lim = r['limits']
        legs[leg]['status'] = outcome
        if outcome == 'FILLED':
            legs[leg]['filled_price'] = str(price if price is not None else _fill(legs[leg], Decimal(lim['spread_pct'])))
        events.append({'at': datetime.now(timezone.utc).isoformat(), 'event': 'LEG_RESOLVED', 'leg': leg, 'outcome': outcome, 'by': actor, 'reason': reason})
        status = 'HALTED'
        if outcome == 'FILLED':
            for x in legs:
                if x['status'] == 'NOT_SENT':
                    x['status'] = 'PENDING'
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


def close(actor: str, run_id: UUID, reason: str) -> dict:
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
