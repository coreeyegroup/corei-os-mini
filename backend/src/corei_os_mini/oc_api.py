"""Option chain and Indian F&O API (release 0.88.0): /api/oc/*.

Why it exists: the option chain screen, the desk, the chart and the decision engine need one door to the chain, its
intelligence, its history, the dated exchange rules, the contract master and participant positioning.
Purpose:
  GET  /oc/underlyings, /oc/expiries        what can be charted (contract master + known index keys) and its expiries
  GET  /oc/chain                            the chain now (stored snapshot when fresh, else read from the broker) with
                                            COREI greeks, intelligence, the contract spec and the report card
  GET  /oc/history                          the stored snapshots' metrics over time (PCR, IV, walls, spot, score)
  GET  /oc/levels                           levels for a chart symbol (walls, gamma flip, max pain, pin, range) if fresh
  GET  /oc/rules, POST /oc/rules            dated exchange rules (adding needs the risk approver role; audited)
  POST /oc/contracts/sync                   the broker's contract master for one underlying (trading ops; audited)
  POST /oc/participants, GET /oc/participants   NSE participant-wise OI upload (trading ops; audited) and days
  POST /oc/order-check                      lots → quantity, freeze slices, expiry-day margin note, refusals
Must never: place an order (trading from the chain opens the normal ticket, which risk-checks again), return a broker
token, or let an unknown user read or write.
Dependencies: fno.*, operator_auth, config_store. Consumers: ui OptionChain, DeskControl, WorkspaceChart.
Architectural position: API for Stage 1–2 (Indian derivatives data and intelligence) and Stage 5 (guards preview).
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from . import config_store as store
from .fno import payoff as fno_payoff
from .fno import chain, guards, participants, rules
from .operator_auth import require_operator, require_role

router = APIRouter(prefix='/api/oc', tags=['option chain'])
_ops = require_role('TRADING_OPS')
_risk = require_role('RISK_APPROVER')
UL = Query(min_length=1, max_length=40, pattern=r'^[A-Z0-9&_ -]+$')


def _nc(response: Response) -> None:
    response.headers['Cache-Control'] = 'no-store'


def _j(v):
    from .trading_api import _j as j
    return j(v)


@router.get('/underlyings')
def oc_underlyings(response: Response, _: str = Depends(require_operator)):
    _nc(response)
    with store.transaction('read') as db:
        return {'items': _j(rules.underlyings(db))}


@router.get('/expiries')
def oc_expiries(response: Response, underlying: str = UL, _: str = Depends(require_operator)):
    _nc(response)
    with store.transaction('read') as db:
        return {'items': _j(rules.expiries(db, underlying, datetime.now(timezone.utc).date()))}


@router.get('/chain')
def oc_chain(response: Response, underlying: str = UL, expiry: date = Query(...), account_id: UUID | None = None,
             max_age: int = Query(30, ge=5, le=3600), user: str = Depends(require_operator)):
    _nc(response)
    return _j(chain.read(user, underlying, expiry, account_id, min_age=max_age))


@router.get('/history')
def oc_history(response: Response, underlying: str = UL, expiry: date | None = None, limit: int = Query(500, ge=1, le=5000),
               _: str = Depends(require_operator)):
    _nc(response)
    with store.transaction('read') as db:
        return {'items': _j([{'taken_at': h['taken_at'], 'expiry': h['expiry'], 'spot': h['spot'], **{k: (h['metrics'] or {}).get(k) for k in
                ('pcr_oi', 'pcr_near', 'atm_iv', 'call_wall', 'put_wall', 'max_pain', 'gamma_flip', 'score', 'straddle', 'quality')},
                'regime': (h['intel'] or {}).get('regime')} for h in chain.history(db, underlying, expiry, limit)])}


@router.get('/levels')
def oc_levels(response: Response, symbol: str = Query(min_length=1, max_length=64), _: str = Depends(require_operator)):
    _nc(response)
    with store.transaction('read') as db:
        return _j(chain.levels_for(db, symbol) or {'underlying': None})


class RuleIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    exchange: Literal['NSE', 'BSE', 'MCX']
    underlying: str = Field(min_length=1, max_length=40, pattern=r'^[A-Za-z0-9&_*-]+$')
    field: Literal['LOT_SIZE', 'FREEZE_QTY', 'WEEKLY_EXPIRY_DOW', 'MONTHLY_EXPIRY_DOW', 'STRIKE_STEP', 'TICK_SIZE']
    value: str = Field(min_length=1, max_length=20)
    effective_from: date
    source: str = Field(min_length=3, max_length=200)
    note: str = Field('', max_length=300)


@router.get('/rules')
def oc_rules(response: Response, underlying: str | None = Query(None, max_length=40), _: str = Depends(require_operator)):
    _nc(response)
    with store.transaction('read') as db:
        return {'items': _j(rules.rules(db, underlying))}


@router.post('/rules')
def oc_rule_add(payload: RuleIn, user=Depends(_risk)):
    return _j(rules.add_rule(user.username, payload.model_dump()))


class SyncIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    underlying: str = Field(min_length=1, max_length=40, pattern=r'^[A-Z0-9&_ -]+$')


@router.post('/contracts/sync')
def oc_sync(payload: SyncIn, user=Depends(_ops)):
    return _j(rules.sync_contracts(user.username, payload.account_id, payload.underlying))


class ParticipantsIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=20, max_length=200_000)
    trade_date: date | None = None


@router.post('/participants')
def oc_participants_add(payload: ParticipantsIn, user=Depends(_ops)):
    day, rows = participants.parse(payload.text, payload.trade_date)
    return _j(participants.store_day(user.username, day, rows))


@router.get('/participants')
def oc_participants(response: Response, days: int = Query(30, ge=1, le=365), _: str = Depends(require_operator)):
    _nc(response)
    with store.transaction('read') as db:
        return {'items': _j(participants.days(db, days))}


class CheckIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    underlying: str = Field(min_length=1, max_length=40)
    expiry: date
    option_type: Literal['CE', 'PE']
    strike: Decimal
    side: Literal['BUY', 'SELL']
    lots: int = Field(ge=1, le=100000)


@router.post('/order-check')
def oc_order_check(payload: CheckIn, _: str = Depends(require_operator)):
    with store.transaction('read') as db:
        return _j(guards.preview(db, payload.underlying, payload.expiry, payload.option_type, payload.strike, payload.side, payload.lots, datetime.now(timezone.utc)))


@router.get('/term')
def oc_term(response: Response, underlying: str = UL, _: str = Depends(require_operator)):
    _nc(response)
    with store.transaction('read') as db:
        return {'items': _j(chain.term(db, underlying, datetime.now(timezone.utc).date()))}


class LegIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['CE', 'PE', 'FUT']
    side: Literal['BUY', 'SELL']
    strike: Decimal | None = None
    lots: int = Field(ge=1, le=10000)
    price: Decimal | None = Field(None, ge=0)


class PayoffIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    underlying: str = Field(min_length=1, max_length=40)
    expiry: date
    legs: list[LegIn] = Field(min_length=1, max_length=12)
    iv_shift: float = Field(0.0, ge=-50, le=50)
    days_forward: int = Field(0, ge=0, le=400)


@router.post('/payoff')
def oc_payoff(payload: PayoffIn, _: str = Depends(require_operator)):
    """Payoff and risk profile of legs on the newest stored chain of this expiry (nothing is stored or sent)."""
    now = datetime.now(timezone.utc)
    with store.transaction('read') as db:
        snap = chain.latest(db, payload.underlying, payload.expiry)
        spec = rules.contract_spec(db, payload.underlying, payload.expiry, now.date())
    if not snap:
        raise HTTPException(409, f'No {payload.underlying} {payload.expiry} chain has been read yet — read it first.')
    m = (snap['intel'] or {}).get('metrics') or {}
    out = fno_payoff.payoff(snap['rows'], float(snap['spot'] or 0), float(snap['forward']) if snap['forward'] is not None else None, payload.expiry, now,
                            [lg.model_dump() for lg in payload.legs], spec.get('lot_size'), atm_iv=m.get('atm_iv'),
                            iv_shift=payload.iv_shift, days_forward=payload.days_forward)
    return _j({**out, 'taken_at': snap['taken_at'], 'lot_from': spec.get('lot_from')})
