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

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import config_store as store
from .fno import payoff as fno_payoff
from .fno import calendar as fcal
from .fno import intelligence, signals as fno_signals
from .fno import events as fev
from .fno import exits
from .fno import chain, guards, options_engine, orders, participants, positions, prep, providers, rules, scheduler, selector, selector_backtest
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
    """The broker's listed expiries; when nothing is synced yet, the exchange calendar (0.91.0), each marked with its source."""
    _nc(response)
    today = datetime.now(fcal.IST).date()
    with store.transaction('read') as db:
        listed = rules.expiries(db, underlying, today)
        calx = {c['expiry']: c for c in fcal.expiries(db, underlying, today)}
    if listed:
        items = [{**x, 'kind': calx[x['expiry']]['kind'] if x['expiry'] in calx else ('WEEKLY' if x.get('weekly') else 'MONTHLY'), 'source': 'broker'} for x in listed]
    else:
        items = [{'expiry': c['expiry'], 'weekly': c['kind'] == 'WEEKLY', 'kind': c['kind'], 'days': (c['expiry'] - today).days,
                  'shifted': c['shifted'], 'source': 'calendar'} for c in calx.values()]
    return {'items': _j(items)}


@router.get('/chain')
def oc_chain(response: Response, underlying: str = UL, expiry: date = Query(...), account_id: UUID | None = None,
             max_age: int = Query(30, ge=5, le=3600), auto: bool = False, user: str = Depends(require_operator)):
    """1.42.0: only this organisation's reads; auto=true tries its option-chain sources in order (with fallback)."""
    _nc(response)
    return _j(chain.read(user, underlying, expiry, account_id, min_age=max_age, auto=auto))


@router.get('/sources')
def oc_sources(response: Response, _: str = Depends(require_operator)):
    """1.42.0: the organisation's accounts that can read an option chain, in its chosen order, with the provider, whether
    today's login is valid and why one cannot read; plus every provider of the catalogue (built or planned)."""
    _nc(response)
    with store.transaction('read') as db:
        items = chain.sources(db)
    return _j({'items': items, 'providers': providers.catalogue()})


@router.get('/history')
def oc_history(response: Response, underlying: str = UL, expiry: date | None = None, limit: int = Query(500, ge=1, le=5000),
               _: str = Depends(require_operator)):
    _nc(response)
    with store.transaction('read') as db:
        return {'items': _j([{'taken_at': h['taken_at'], 'expiry': h['expiry'], 'spot': h['spot'], **{k: (h['metrics'] or {}).get(k) for k in
                ('pcr_oi', 'pcr_near', 'atm_iv', 'call_wall', 'put_wall', 'max_pain', 'gamma_flip', 'score', 'straddle', 'quality')},
                'regime': (h['intel'] or {}).get('regime'), 'source': h.get('source'), 'account_code': h.get('account_code')}
                for h in chain.history(db, underlying, expiry, limit)])}


@router.get('/levels')
def oc_levels(response: Response, symbol: str = Query(min_length=1, max_length=64), _: str = Depends(require_operator)):
    _nc(response)
    with store.transaction('read') as db:
        return _j(chain.levels_for(db, symbol) or {'underlying': None})


class RuleIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    exchange: Literal['NSE', 'BSE', 'MCX']
    underlying: str = Field(min_length=1, max_length=40, pattern=r'^[A-Za-z0-9&_*-]+$')
    field: Literal['LOT_SIZE', 'FREEZE_QTY', 'WEEKLY_EXPIRY_DOW', 'MONTHLY_EXPIRY_DOW', 'STRIKE_STEP', 'TICK_SIZE', 'WEEKLY_SERIES']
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


# ---------- 0.91.0: providers, calendar, scheduled reads, intraday, options plans ----------

@router.get('/providers')
def oc_providers(response: Response, _: str = Depends(require_operator)):
    _nc(response)
    return {'items': providers.catalogue()}


@router.get('/calendar')
def oc_calendar(response: Response, underlying: str = UL, _: str = Depends(require_operator)):
    _nc(response)
    today = datetime.now(fcal.IST).date()
    with store.transaction('read') as db:
        out = fcal.check(db, underlying, today)
        out['rules'] = {r: fcal.resolve(db, underlying, r, today) for r in (*fcal.RULES, 'MIN_DAYS:7')}
    return _j(out)


class WatchIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    underlying: str = Field(min_length=1, max_length=40, pattern=r'^[A-Z0-9&_-]+$')
    expiry_rule: str = Field('NEAREST', pattern=r'^(NEAREST|CURRENT_WEEK|NEXT_WEEK|CURRENT_MONTH|NEXT_MONTH|MIN_DAYS:[0-9]{1,3}|DATE:[0-9]{4}-[0-9]{2}-[0-9]{2})$')
    account_id: UUID
    every_s: int = Field(60, ge=15, le=3600)
    enabled: bool = True
    desk_id: UUID | None = None


class WatchChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expiry_rule: str = Field(pattern=r'^(NEAREST|CURRENT_WEEK|NEXT_WEEK|CURRENT_MONTH|NEXT_MONTH|MIN_DAYS:[0-9]{1,3}|DATE:[0-9]{4}-[0-9]{2}-[0-9]{2})$')
    every_s: int = Field(ge=15, le=3600)
    enabled: bool
    version: int = Field(ge=1)


@router.get('/watches')
def oc_watches(response: Response, _: str = Depends(require_operator)):
    _nc(response)
    now = datetime.now(timezone.utc)
    with store.transaction('read') as db:
        items = scheduler.watches(db)
        for w in items:
            w['market_open'] = scheduler.is_open(db, w['underlying'], now)
            w['stale'] = bool(w['market_open'] and w['enabled'] and (not w['last_ok_at'] or now - w['last_ok_at'] > scheduler.stale_after(w)))
    return {'items': _j(items)}


@router.post('/watches', status_code=201)
def oc_watch_add(payload: WatchIn, user=Depends(_ops)):
    return _j(scheduler.add(user.username, payload.model_dump()))


@router.put('/watches/{watch_id}')
def oc_watch_change(watch_id: UUID, payload: WatchChange, user=Depends(_ops)):
    return _j(scheduler.change(user.username, watch_id, payload.model_dump()))


@router.delete('/watches/{watch_id}', status_code=204)
def oc_watch_remove(watch_id: UUID, user=Depends(_ops)):
    scheduler.remove(user.username, watch_id)


@router.post('/watches/{watch_id}/run')
def oc_watch_run(watch_id: UUID, user=Depends(_ops)):
    """Read this watch now (also outside market hours: a manual read is the operator's choice)."""
    with store.transaction('read') as db:
        w = next((x for x in scheduler.watches(db) if str(x['id']) == str(watch_id)), None)
    if not w:
        raise HTTPException(404, 'Watch not found.')
    return _j(scheduler.run_one(w, datetime.now(timezone.utc)))


@router.get('/intraday')
def oc_intraday(response: Response, underlying: str = UL, expiry: date = Query(...), strikes: str = Query('', max_length=400),
                hours: int = Query(8, ge=1, le=168), _: str = Depends(require_operator)):
    _nc(response)
    ks = []
    for x in strikes.split(','):
        try:
            ks.append(float(x)) if x.strip() else None
        except ValueError:
            raise HTTPException(422, f'Not a strike: {x}') from None
    with store.transaction('read') as db:
        return {'items': _j(chain.intraday(db, underlying, expiry, ks[:12], datetime.now(timezone.utc) - timedelta(hours=hours)))}


class PlanIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    underlying: str = Field(min_length=1, max_length=40)
    settings: options_engine.Settings = Field(default_factory=options_engine.Settings)
    engine_score: float | None = Field(None, ge=-100, le=100)
    desk_id: UUID | None = None
    record: bool = False


@router.post('/plan')
def oc_plan(payload: PlanIn, user=Depends(require_operator)):
    """The options plan for one underlying from its newest stored read of the desk's expiry rule. record=true keeps it
    (append-only, with the read it used); nothing is ever sent from here."""
    now = datetime.now(timezone.utc)
    s = payload.settings
    with store.transaction('read') as db:
        exp = fcal.resolve(db, payload.underlying, s.rule_for(payload.underlying), now.astimezone(fcal.IST).date())
        if not exp.get('expiry'):
            raise HTTPException(409, exp.get('reason') or 'No expiry.')
        snap = chain.latest(db, payload.underlying, exp['expiry'])
        spec = rules.contract_spec(db, payload.underlying, exp['expiry'], now.date())
        market_open = scheduler.is_open(db, payload.underlying, now)
    if not snap:
        raise HTTPException(409, f"No {payload.underlying} {exp['expiry']} chain has been read yet — add a scheduled read (watch) or read it now.")
    out = options_engine.plan(snap, spec, s, now, payload.engine_score)
    out['expiry_source'] = exp['source']
    out['market_open'] = market_open   # 0.92.1: exchange session (NSE_FO / BSE_FO, holidays) for the desk ribbon
    if payload.record:
        with store.transaction() as db:
            pid = uuid4()
            db.execute("""INSERT INTO oc_plans(id, desk_id, underlying, expiry, snapshot_id, taken_at, decision, structure, plan, settings, actor)
                          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                       (pid, str(payload.desk_id) if payload.desk_id else None, payload.underlying, snap['expiry'], snap['id'], snap['taken_at'],
                        out['decision'], out.get('structure'), Jsonb(json.loads(json.dumps(out, default=str))),
                        Jsonb(json.loads(s.model_dump_json())), user))
            out['plan_id'] = str(pid)
    return _j(out)


ULS = Query(min_length=2, max_length=200, pattern=r'^[A-Z0-9]{2,20}(,[A-Z0-9]{2,20}){0,9}$')


@router.get('/session')
def oc_session(underlyings: str = ULS, _=Depends(require_operator)):
    """0.98.0: each underlying's F&O session now (open, closes at / next open, IST), with no chain read needed."""
    now = datetime.now(timezone.utc)
    with store.transaction('read') as db:
        return _j({u: scheduler.session(db, u, now) for u in underlyings.split(',')})


@router.get('/coverage')
def oc_coverage(underlyings: str = ULS, rule: str = Query(pattern=r'^(NEAREST|CURRENT_WEEK|NEXT_WEEK|CURRENT_MONTH|NEXT_MONTH|MIN_DAYS:\d{1,3}|DATE:\d{4}-\d{2}-\d{2})$'),
                overrides: str = Query('', pattern=r'^([A-Z0-9]{2,20}:(NEAREST|CURRENT_WEEK|NEXT_WEEK|CURRENT_MONTH|NEXT_MONTH|MIN_DAYS:\d{1,3}|DATE:\d{4}-\d{2}-\d{2})(,|$)){0,20}$'),
                _=Depends(require_operator)):
    """0.98.0: does a scheduled read cover the expiry this desk trades? Per underlying: the desk's expiry, the watch whose
    rule lands on the same date, the newest stored read of that expiry, and a verdict (COVERED / NO_WATCH / NO_READ / STALE).
    Found live: a desk on NEXT_WEEK (NIFTY 15 Dec) with the only read on CURRENT_WEEK (8 Dec) showed "no read" everywhere."""
    now = datetime.now(timezone.utc)
    today = now.astimezone(fcal.IST).date()
    out = {}
    with store.transaction('read') as db:
        ws = scheduler.watches(db)
        ov = dict(x.split(':', 1) for x in overrides.split(',') if x)   # 1.1.0: the desk's per-underlying rules
        for u in underlyings.split(','):
            rule_u = ov.get(u, rule)
            exp = fcal.resolve(db, u, rule_u, today)
            e = exp.get('expiry')
            cover = None
            for w in ws:
                if w['underlying'] == u and w['enabled'] and e and fcal.resolve(db, u, w['expiry_rule'], today).get('expiry') == e:
                    cover = {'id': str(w['id']), 'rule': w['expiry_rule'], 'account_id': str(w['account_id']), 'account_code': w['account_code'],
                             'every_s': w['every_s'], 'last_error': w['last_error']}
                    break
            r = db.execute('SELECT taken_at, metrics FROM oc_snapshots WHERE underlying=%s AND expiry=%s ORDER BY taken_at DESC LIMIT 1', (u, e)).fetchone() if e else None
            m = (r['metrics'] or {}) if r else {}
            age = None if not r else int((now - r['taken_at']).total_seconds())
            sess = scheduler.session(db, u, now)
            status = ('NO_EXPIRY' if not e else 'NO_WATCH' if not cover else 'NO_READ' if r is None
                      else 'STALE' if sess['open'] and age > max(180, 4 * cover['every_s'])
                      # 1.1.0: read, but nothing trades in it (no ATM IV, quality under 50): e.g. a far monthly of a thin index
                      else 'ILLIQUID' if m.get('atm_iv') is None and float(m.get('quality') or 0) < 50 else 'COVERED')
            others = sorted({str(w['account_id']) for w in ws if w['underlying'] == u})
            out[u] = {'rule': rule_u, 'quality': m.get('quality'), 'expiry': e, 'source': exp.get('source'), 'reason': exp.get('reason'), 'watch': cover,
                      'read_at': r['taken_at'] if r else None, 'read_age_s': age, 'status': status, 'session': sess,
                      'suggest_account_id': cover['account_id'] if cover else (others[0] if others else None)}
    return _j(out)


@router.get('/book')
def oc_book(account_id: UUID, user=Depends(require_operator)):
    """0.98.0: the account's option positions. A paper account: COREI's own book (positions from fills, marked at the read's
    prices); a broker account: the broker's positions (fno.positions). One shape, `source` says which."""
    from .trading import paper, portfolio
    with store.transaction('read') as db:
        if paper.is_paper(db, account_id):
            rows = [r for r in portfolio.positions(db, account_id, open_only=False, mode='PAPER') if r['asset_class'] == 'OPTION']
            ins = {str(r['id']): dict(r) for r in db.execute('SELECT id, underlying, expiry, strike, option_type, lot_size FROM cfg_instruments WHERE id = ANY(%s)',
                                                               ([r['instrument_id'] for r in rows],)).fetchall()} if rows else {}
            items, total = [], Decimal(0)
            for r in rows:
                i = ins.get(str(r['instrument_id']), {})
                qty = Decimal(str(r['quantity']))
                un = r['unrealised_pnl']
                pnl = (Decimal(str(r['realised_pnl'] or 0)) + (un or 0)).quantize(Decimal('0.01'))
                total += pnl
                items.append({'instrument_id': str(r['instrument_id']), 'instrument_key': r.get('mark_broker_symbol') or r['symbol'], 'symbol': r['symbol'],
                              'underlying': i.get('underlying'), 'expiry': i.get('expiry'), 'strike': None if i.get('strike') is None else f"{i['strike'].normalize():f}",
                              'kind': i.get('option_type'), 'lot_size': None if not i.get('lot_size') else f"{i['lot_size'].normalize():f}",
                              'lots': None if not i.get('lot_size') else f"{(qty / i['lot_size']).normalize():f}", 'quantity': f'{qty.normalize():f}',
                              'average_price': None if r['avg_price'] is None else str(r['avg_price']), 'last_price': None if r['mark'] is None else str(r['mark']),
                              'pnl': str(pnl), 'unrealised': None if un is None else str(un.quantize(Decimal('0.01'))), 'broker_pnl': None, 'pnl_differs': False,
                              'open': qty != 0, 'mapped': True, 'valuation': r['valuation'], 'mark_at': r['mark_at']})
            return _j({'source': 'COREI_PAPER', 'items': items, 'pnl': str(total),
                       'note': 'COREI paper book: realised + unrealised at the latest option-chain read (mid). Marks move only as often as the scheduled read.'})
    out = positions.read(account_id, user.username)
    return _j({**out, 'source': 'BROKER'})


class ExitAllIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    underlying: str | None = Field(None, pattern=r'^[A-Z0-9]{2,20}$')
    reason: str = Field(min_length=5, max_length=500)
    confirm: Literal['EXIT ALL']


@router.post('/exit-all')
def oc_exit_all(payload: ExitAllIn, user=Depends(_ops)):
    """0.98.0: close every open option position of a paper account (or one underlying's) through flatten — risk-checked,
    short legs bought back first, idempotent per position and minute. Broker accounts are squared off at the broker
    (read-only here until live option exits are enabled)."""
    from .trading import oms, paper, portfolio
    with store.transaction('read') as db:
        if not paper.is_paper(db, payload.account_id):
            raise HTTPException(409, 'Exit all works on COREI paper accounts; square off a broker account at the broker (Upstox) for now.')
        rows = [r for r in portfolio.positions(db, payload.account_id, mode='PAPER') if r['asset_class'] == 'OPTION']
        uls = {str(r['id']): r['underlying'] for r in db.execute('SELECT id, underlying FROM cfg_instruments WHERE id = ANY(%s)',
                                                                  ([r['instrument_id'] for r in rows],)).fetchall()} if rows else {}
    rows = [r for r in rows if not payload.underlying or uls.get(str(r['instrument_id'])) == payload.underlying]
    if not rows:
        raise HTTPException(409, 'No open option position to close.')
    minute = datetime.now(timezone.utc).strftime('%Y%m%d%H%M')
    done = []
    for r in sorted(rows, key=lambda r: Decimal(str(r['quantity'])) > 0):   # short legs first
        try:
            done.append(oms.flatten(user.username, payload.account_id, r['instrument_id'], payload.reason, f"exit-all:{r['instrument_id']}:{minute}", mode='PAPER'))
        except HTTPException as e:
            done.append({'instrument_id': str(r['instrument_id']), 'error': e.detail})
    return _j({'closed': len([d for d in done if 'error' not in d]), 'results': done})


class ExitPlanSetIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    plan: exits.ExitPlanIn
    reason: str = Field(min_length=5, max_length=300)


class CloseIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=300)


@router.post('/baskets/{basket_id}/exit-plan')
def oc_basket_exit_plan(basket_id: UUID, payload: ExitPlanSetIn, user=Depends(_ops)):
    """1.1.0: set or change a basket's stop / target / trailing / time exit (audited). Paper baskets are closed by COREI when
    a level is reached; a broker basket only with enforce_at_broker on."""
    return _j(exits.set_plan(user.username, basket_id, payload.plan, payload.reason))


@router.post('/baskets/{basket_id}/close')
def oc_basket_close(basket_id: UUID, payload: CloseIn, user=Depends(_ops)):
    """1.1.0: close every open leg of one basket now (short legs first, through flatten and risk), recorded as a MANUAL exit."""
    with store.transaction('read') as db:
        b = db.execute('SELECT mode FROM fno_baskets WHERE id=%s', (str(basket_id),)).fetchone()
    if not b:
        raise HTTPException(404, 'Basket not found.')
    return _j(exits.close(basket_id, 'MANUAL', user.username, {'reason': payload.reason}))


@router.get('/journal')
def oc_journal(days: int = Query(7, ge=1, le=90), underlying: str | None = Query(None, pattern=r'^[A-Z0-9]{2,20}$'), _=Depends(require_operator)):
    """0.98.0: the desk's journal — every recorded plan and selection, and every basket, newest first; a recorded selection
    carries its outcome on the reads after it (stop / target / horizon / time exit / day end, R)."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    s = options_engine.Settings()
    with store.transaction('read') as db:
        plans = db.execute("""SELECT id, underlying, expiry, taken_at, decision, structure, plan, actor, created_at FROM oc_plans
                              WHERE created_at >= %s AND (%s::text IS NULL OR underlying=%s) ORDER BY created_at DESC LIMIT 300""",
                           (since, underlying, underlying)).fetchall()
        outcome = {}
        for u in sorted({p['underlying'] for p in plans}):
            for t in selector_backtest.report(db, u, since, s)['trades']:
                outcome[t['plan_id']] = {k: t.get(k) for k in ('why', 'exit', 'exit_at', 'r', 'pnl')}
        bs = [b for b in orders.baskets(200) if b['created_at'] >= since and (not underlying or b['underlying'] == underlying)]
    items = [{'at': p['created_at'], 'kind': 'SELECTION' if (p['plan'] or {}).get('kind_of_plan') == 'SELECT' else 'PLAN', 'id': str(p['id']),
              'underlying': p['underlying'], 'expiry': p['expiry'], 'decision': p['decision'], 'structure': p['structure'], 'actor': p['actor'],
              'chosen': (p['plan'] or {}).get('chosen'), 'legs': (p['plan'] or {}).get('legs'), 'outcome': outcome.get(str(p['id']))} for p in plans]
    items += [{'at': b['created_at'], 'kind': 'BASKET', 'id': b['id'], 'underlying': b['underlying'], 'expiry': b['expiry'], 'decision': b['state'],
               'mode': b['mode'], 'actor': b['created_by'], 'orders': b['orders']} for b in bs]
    items.sort(key=lambda x: x['at'], reverse=True)
    return _j({'items': items[:400]})


class BacktestIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    underlying: str = Field(pattern=r'^[A-Z0-9]{2,20}$')
    settings: options_engine.Settings = Field(default_factory=options_engine.Settings)
    days: int = Field(5, ge=1, le=60)


@router.post('/selector/backtest')
def oc_selector_backtest(payload: BacktestIn, _=Depends(require_operator)):
    """0.96.0: the contract selector replayed on the stored reads of the last `days` days, one position at a time (no look-ahead)."""
    until = datetime.now(timezone.utc)
    with store.transaction('read') as db:
        return _j(selector_backtest.backtest(db, payload.underlying, payload.settings, until - timedelta(days=payload.days), until))


@router.post('/selector/report')
def oc_selector_report(payload: BacktestIn, _=Depends(require_operator)):
    """How the recorded selections of the last `days` days turned out on the reads after them."""
    with store.transaction('read') as db:
        return _j(selector_backtest.report(db, payload.underlying, datetime.now(timezone.utc) - timedelta(days=payload.days), payload.settings))


@router.post('/basket/preview')
def oc_basket_preview(payload: orders.BasketIn, user=Depends(require_operator)):
    """0.95.0: what an options basket would send — legs (buy first), slices under the freeze quantity, limit prices from
    the read, premium, the broker margin (BROKER) and every problem. Nothing is placed."""
    return _j(orders.preview(user.username, payload))


@router.post('/basket', status_code=201)
def oc_basket(payload: orders.BasketIn, user=Depends(_ops)):
    """Place an options basket through risk and the order engine: every slice passes risk or nothing is placed. BROKER
    orders are sent by the dispatcher after this commits (the account's environment and four-eyes apply)."""
    return _j(orders.place(user.username, payload))


@router.get('/baskets')
def oc_baskets(limit: int = Query(30, ge=1, le=200), _=Depends(require_operator)):
    return {'items': _j(orders.baskets(limit))}


class UnwindIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=3, max_length=500)


@router.post('/baskets/{basket_id}/unwind')
def oc_basket_unwind(basket_id: UUID, payload: UnwindIn, user=Depends(_ops)):
    """Close the filled legs of an incomplete basket (bought-back first, risk-checked)."""
    return _j(orders.unwind(user.username, basket_id, payload.reason))


@router.get('/broker')
def oc_broker(_=Depends(require_operator)):
    """0.94.0: each Upstox account's daily login, today's F&O preparation, contract-master age, next exchange holidays."""
    return _j(prep.status())


class PrepIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    steps: list[Literal['CONTRACTS', 'HOLIDAYS']] = Field(default_factory=lambda: ['CONTRACTS', 'HOLIDAYS'], min_length=1)


@router.post('/prep/run')
def oc_prep_run(payload: PrepIn, user=Depends(_ops)):
    """Run the daily preparation now (contracts of every underlying the account reads; the year's holidays)."""
    out = prep.run(payload.account_id, user.username, steps=tuple(payload.steps))
    if out.get('error'):
        raise HTTPException(409, out['error'])
    return _j(out)


@router.get('/positions')
def oc_positions(account_id: UUID, user=Depends(require_operator)):
    """0.94.0: the account's F&O positions at the broker (read-only), P&L computed from the broker's values."""
    return _j(positions.read(account_id, user.username))


@router.post('/select')
def oc_select(payload: PlanIn, user=Depends(require_operator)):
    """0.93.0: which call or put to buy now, ranked on each contract's own data, with entry, stop and target on its premium
    (fno.selector). record=true keeps it in oc_plans (append-only, with the read it used); nothing is ever sent from here."""
    now = datetime.now(timezone.utc)
    s = payload.settings
    with store.transaction('read') as db:
        exp = fcal.resolve(db, payload.underlying, s.rule_for(payload.underlying), now.astimezone(fcal.IST).date())
        if not exp.get('expiry'):
            raise HTTPException(409, exp.get('reason') or 'No expiry.')
        snap = chain.latest(db, payload.underlying, exp['expiry'])
        spec = rules.contract_spec(db, payload.underlying, exp['expiry'], now.date())
        past = chain.recent(db, payload.underlying, exp['expiry'], snap['taken_at'], s.selector.lookback_reads + 1) if snap else []
        market_open = scheduler.is_open(db, payload.underlying, now)
    if not snap:
        raise HTTPException(409, f"No {payload.underlying} {exp['expiry']} chain has been read yet — add a scheduled read (watch) or read it now.")
    if not snap.get('rows'):
        raise HTTPException(409, 'The newest read has no per-strike rows (pruned or empty): read the chain again.')
    out = selector.select(snap, past[:-1] if past and past[-1]['taken_at'] == snap['taken_at'] else past, spec, s, now, payload.engine_score)
    out.update(expiry_source=exp['source'], market_open=market_open, kind_of_plan='SELECT')
    if payload.record:
        with store.transaction() as db:
            pid = uuid4()
            st = {'CE': 'LONG_CALL', 'PE': 'LONG_PUT'}.get(out.get('kind') or '')
            db.execute("""INSERT INTO oc_plans(id, desk_id, underlying, expiry, snapshot_id, taken_at, decision, structure, plan, settings, actor)
                          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                       (pid, str(payload.desk_id) if payload.desk_id else None, payload.underlying, snap['expiry'], snap['id'], snap['taken_at'],
                        out['decision'], st, Jsonb(json.loads(json.dumps(out, default=str))), Jsonb(json.loads(s.model_dump_json())), user))
            out['plan_id'] = str(pid)
    return _j(out)


class EventIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    at: str = Field(min_length=10, max_length=40)   # '2026-12-05 10:00' (IST) or ISO with offset or '2026-12-05'
    name: str = Field(min_length=2, max_length=200)
    kind: Literal['CENTRAL_BANK', 'BUDGET', 'INFLATION', 'GDP', 'FED', 'RESULTS', 'ELECTION', 'EXPIRY', 'GLOBAL', 'OTHER']
    impact: Literal['HIGH', 'MEDIUM', 'LOW']
    underlyings: list[str] = Field(default_factory=list, max_length=20)
    source: str = Field('manual', max_length=100)


class EventsCsvIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    csv: str = Field(min_length=10, max_length=500_000)
    source: str = Field('csv import', max_length=100)


@router.get('/events')
def oc_events(response: Response, days: int = Query(60, ge=1, le=400), back: int = Query(7, ge=0, le=400), underlying: str | None = Query(None, pattern=r'^[A-Z0-9]{2,20}$'),
              _: str = Depends(require_operator)):
    """1.1.0: the market events calendar (RBI, budget, CPI, Fed, results …) around today, the intelligence's EVENT input."""
    _nc(response)
    now = datetime.now(timezone.utc)
    with store.transaction('read') as db:
        return _j({'items': fev.between(db, now - timedelta(days=back), now + timedelta(days=days), underlying)})


@router.post('/events', status_code=201)
def oc_event_add(payload: EventIn, user=Depends(_ops)):
    try:
        return _j(fev.add(user.username, payload.model_dump()))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post('/events/import')
def oc_events_import(payload: EventsCsvIn, user=Depends(_ops)):
    """CSV with the columns at,name,kind,impact[,underlyings]; each bad row is reported, the good ones are added."""
    return _j(fev.import_csv(user.username, payload.csv, payload.source))


@router.delete('/events/{event_id}')
def oc_event_remove(event_id: UUID, reason: str = Query(min_length=5, max_length=300), user=Depends(_ops)):
    fev.remove(user.username, event_id, reason)
    return {'removed': str(event_id)}


@router.post('/intel')
def oc_intel(payload: PlanIn, user=Depends(require_operator)):
    """1.0.0: the options intelligence for one underlying — features, regime, forecast (p(up), move distribution, IV
    direction) and every allowed trade valued after Indian costs, the best one sized (fno.intelligence). record=true stores
    it as a DESK signal (labelled and measured later); nothing is ever sent from here."""
    now = datetime.now(timezone.utc)
    with store.transaction('read') as db:
        out = intelligence.evaluate(db, payload.underlying, payload.settings, now, payload.engine_score)
    if payload.record:
        with store.transaction() as db:
            snap = chain.latest(db, payload.underlying, out['expiry'])
            out['signal_id'] = fno_signals.record(db, 'DESK', snap, out, user, payload.desk_id)
    return _j(out)


class HistoryCsvIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    csv: str = Field(min_length=20, max_length=30_000_000)
    source: str = Field(min_length=2, max_length=40, pattern=r'^[A-Za-z0-9 ._-]+$')
    shadow: bool = True


@router.post('/history/import')
def oc_history_import(payload: HistoryCsvIn, user=Depends(_ops)):
    """1.1.0: past option chains from any vendor or export (CSV) become stored reads, with shadow signals and labels, so the
    report and the models can learn from history at once (fno.history_import). Existing reads are never overwritten."""
    from .fno import history_import
    return _j(history_import.import_csv(user.username, payload.csv, payload.source, payload.shadow))


@router.get('/intel/models')
def oc_intel_models(response: Response, underlying: str = Query(pattern=r'^[A-Z0-9]{2,20}$'), horizon: int = Query(60, ge=5, le=375),
                    min_samples: int = Query(200, ge=30, le=100000), _: str = Depends(require_operator)):
    """1.1.0: the forecast models — which are available, why not, how many labels each is trained on, holdout Brier."""
    _nc(response)
    from .fno import models as fm
    with store.transaction('read') as db:
        return {'items': fm.catalogue(db, underlying, horizon, min_samples)}


@router.get('/intel/report')
def oc_intel_report(response: Response, underlying: str | None = Query(None, pattern=r'^[A-Z0-9]{2,20}$'), horizon: int | None = Query(None, ge=5, le=375),
                    days: int = Query(30, ge=1, le=365), source: Literal['DESK', 'SHADOW'] | None = None, _: str = Depends(require_operator)):
    """1.0.0: how the forecasts did — Brier score vs momentum and a coin flip, calibration buckets, per regime, the chosen trades' marks."""
    _nc(response)
    with store.transaction('read') as db:
        return _j(fno_signals.report(db, underlying, horizon, days, source))


@router.get('/plans')
def oc_plans(response: Response, desk_id: UUID | None = None, limit: int = Query(50, ge=1, le=500), _: str = Depends(require_operator)):
    _nc(response)
    with store.transaction('read') as db:
        rs = db.execute("""SELECT id, desk_id, underlying, expiry, snapshot_id, taken_at, decision, structure, plan, actor, created_at FROM oc_plans
                           WHERE (%s::uuid IS NULL OR desk_id=%s) ORDER BY created_at DESC LIMIT %s""",
                        (str(desk_id) if desk_id else None, str(desk_id) if desk_id else None, limit)).fetchall()
    return {'items': _j([dict(r) for r in rs])}

