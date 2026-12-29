"""Cockpit and Command view API (1.39.0, DEC-191, MW-87).

Why it exists: the Instrument cockpit (signal truth, Combination Brain, trade plan, chart, watches, decisions), its
research factory and settings, and the Command view (five lenses over every visible account, the attention queue,
saved views) are reached through these endpoints.
Purpose: /api/cockpit/* and /api/command/* routes; each write names its permission in access.routes and keeps its classic
guard (TRADING_OPS for watches and approvals, TRADING_OPS or RISK_APPROVER for research runs, RISK_APPROVER for promotion
to Production, ADMIN for the research settings).
Must never: place an order except through trading.cockpit.approve (oms.place with risk checks), show an account outside
the person's scope, or let a promotion to Production happen without the approval permission.
Dependencies: trading.cockpit, trading.truth, command_view, operator_auth. Consumers: api.py, ui/src/Cockpit.tsx,
ui/src/CommandView.tsx.
Architectural position: HTTP layer.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from . import command_view as cv
from . import config_store as store
from .operator_auth import Principal, current_user, require_operator, require_role
from .trading import cockpit, protection, truth

router = APIRouter(prefix='/api/cockpit', tags=['cockpit'])
command = APIRouter(prefix='/api/command', tags=['command'])
_ops = require_role('TRADING_OPS')
_research = require_role('TRADING_OPS', 'RISK_APPROVER')
_admin = require_role('ADMIN')
_risk = require_role('RISK_APPROVER')   # 1.43.1: signal library entries, as on Signals › Signal library
TF = r'^(M1|M5|M15|M30|H1|H4|D1|W1)$'


def _ns(response: Response) -> None:
    response.headers['Cache-Control'] = 'no-store'


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


class RunIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    timeframes: list[str] = Field(default_factory=list, max_length=8)
    instruments: list[str] = Field(default_factory=list, max_length=200)
    kinds: list[str] = Field(default_factory=list, max_length=200)
    max_instruments: int | None = Field(None, ge=1, le=200)
    wait: bool = False


class StatusIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: str = Field(pattern=r'^(PRODUCTION|WATCH|RETIRED|CANDIDATE)$')
    reason: str = Field(min_length=5, max_length=500)


# ---------- cockpit ----------

@router.get('/targets')
def targets(response: Response, _: str = Depends(require_operator)):
    _ns(response)
    with store.transaction('read') as db:
        return {'items': cockpit.targets(db), 'watches': cockpit.watches(db)}


@router.get('/view')
def view(response: Response, account_id: UUID, symbol: str = Query(min_length=1, max_length=40), tf: str = Query('H1', pattern=TF),
         include_candidates: bool = False, manual: str = Query('', max_length=2000), trade_account_id: UUID | None = None,
         risk_pct: float = Query(0.5, gt=0, le=5), order_mode: str = Query('PAPER', pattern=r'^(PAPER|BROKER)$'),
         _: str = Depends(require_operator)):
    """order_mode (1.47.0): the book the orders would go to — the size comes from that book's equity and positions."""
    _ns(response)
    picks = [k for k in manual.split(',') if k] or None
    with store.transaction('read') as db:
        return cockpit.view(db, account_id=account_id, symbol=symbol, tf=tf, include_candidates=include_candidates, manual=picks,
                            trade_account_id=trade_account_id, risk_pct=risk_pct, order_mode=order_mode)


@router.get('/formula')
def formula(response: Response, account_id: UUID, symbol: str = Query(min_length=1, max_length=40), tf: str = Query('H1', pattern=TF),
            kind: str = Query(min_length=2, max_length=40), _: str = Depends(require_operator)):
    _ns(response)
    with store.transaction('read') as db:
        return cockpit.formula_card(db, account_id=account_id, symbol=symbol, tf=tf, kind=kind)


@router.get('/grades')
def grades(_: str = Depends(require_operator)):
    with store.transaction('read') as db:
        return {'items': cockpit.grades(truth.settings(db).get('grade_overrides'))}


@router.get('/settings')
def get_settings(response: Response, _: str = Depends(require_operator)):
    _ns(response)
    with store.transaction('read') as db:
        cfg = truth.settings(db)
    return {'value': {k: v for k, v in cfg.items() if not k.startswith('_')}, 'version': cfg['_version'], 'updated_by': cfg.get('_updated_by'),
            'updated_at': cfg.get('_updated_at'), 'defaults': truth.DEFAULTS, 'statuses': truth.STATUSES, 'features': list(truth.tc.FEATURES)}


@router.put('/settings')
def put_settings(payload: truth.SaveSettingsIn, user: Principal = Depends(_admin)):
    return truth.save_settings(user.username, payload)


@router.get('/truth/runs')
def runs(response: Response, _: str = Depends(require_operator)):
    _ns(response)
    with store.transaction('read') as db:
        rows = db.execute('SELECT * FROM truth_runs ORDER BY started_at DESC LIMIT 50').fetchall()
    return {'items': [store.clean(r) for r in rows]}


@router.post('/truth/run', status_code=202)
def run_now(payload: RunIn, user: Principal = Depends(_research)):
    scope = {k: v for k, v in payload.model_dump(exclude={'wait'}).items() if v}
    if payload.wait:   # small scopes (one instrument, a few formulas) answer at once
        return truth.run('MANUAL', user.username, scope)
    return truth.start_background('MANUAL', user.username, scope)


@router.get('/history')
def history(response: Response, account_id: UUID, symbol: str = Query(max_length=60), _: str = Depends(require_operator)):
    """Stored broker bars per timeframe of one instrument (1.43.1): Formula proof shows "H1: 8 545 bars since 2022" and
    greys a timeframe out when there is too little to prove anything."""
    _ns(response)
    with store.transaction('read') as db:
        rows = db.execute("""SELECT timeframe, count(*) AS bars, min(bar_time) AS first, max(bar_time) AS last FROM md_bars
                             WHERE account_id=%s AND broker_symbol=%s AND timeframe IN ('M15','M30','H1','H4','D1') GROUP BY 1""",
                          (str(account_id), symbol)).fetchall()
    return {'items': {r['timeframe']: {'bars': r['bars'], 'first': r['first'].isoformat(), 'last': r['last'].isoformat()} for r in rows},
            'min_bars': 1000}


class ToLibraryIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


@router.post('/truth/cells/{cell_id}/library')
def to_library(cell_id: UUID, payload: ToLibraryIn, user: Principal = Depends(_risk)):
    """Add a researched formula to the signal library exactly as it was proven (1.43.1): the registry's default
    parameters (what research replays) and research's entry threshold, so the live board shows the formula that was
    measured, not a variant of it."""
    from .trading import signal_library
    with store.transaction('read') as db:
        c = db.execute('SELECT kind, params_hash, status, timeframe FROM truth_cells WHERE id=%s', (str(cell_id),)).fetchone()
        if not c:
            raise HTTPException(404, 'No such research cell.')
        cfg = truth.settings(db)
        same = json.dumps(signal_library.params_of(c['kind'], {}))
        if db.execute('SELECT 1 FROM sig_definitions WHERE code=%s OR (kind=%s AND parameters=%s::jsonb)',
                      (c['kind'], c['kind'], same)).fetchone():
            raise HTTPException(409, f"{c['kind']} is already in your signal library.")
    from .trading import strategy_lib
    e = strategy_lib.get(c['kind'])
    data = signal_library.DefinitionIn(code=c['kind'], name=e.get('label') or c['kind'], kind=c['kind'], parameters={},
                                       threshold=float(cfg['threshold']), status='ACTIVE',
                                       notes=f"Added from Formula proof ({c['status'].lower()} on {c['timeframe']}).", reason=payload.reason)
    return signal_library.save(user.username, data)


@router.get('/truth/status')
def truth_status(response: Response, account_id: UUID, symbol: str = Query(max_length=60), tf: str = Query(pattern=TF),
                 _: str = Depends(require_operator)):
    """Each formula's measured status on one instrument × timeframe (1.41.0): the chip every screen shows next to a formula
    (Signals, the cockpit), read from the same truth cells. A formula never researched here is absent."""
    _ns(response)
    with store.transaction('read') as db:
        rows = db.execute("""SELECT id, kind, status, n_events, p_tp1, baseline_p, edge_r, t_stat, stability, updated_at FROM truth_cells
                             WHERE account_id=%s AND broker_symbol=%s AND timeframe=%s""", (str(account_id), symbol, tf)).fetchall()
    num = lambda v: float(v) if v is not None else None
    return {'items': {r['kind']: {'cell_id': str(r['id']), 'status': r['status'], 'n': r['n_events'], 'p_tp1': num(r['p_tp1']),
                                  'baseline_p': num(r['baseline_p']), 'edge_r': num(r['edge_r']), 't': num(r['t_stat']),
                                  'stability': num(r['stability']), 'measured_at': r['updated_at'].isoformat() if r['updated_at'] else None}
                      for r in rows}}


@router.get('/truth/cells')
def cells(response: Response, status: str | None = Query(None, max_length=20), kind: str | None = Query(None, max_length=40),
          symbol: str | None = Query(None, max_length=40), tf: str | None = Query(None, pattern=TF), limit: int = Query(500, ge=1, le=5000),
          _: str = Depends(require_operator)):
    _ns(response)
    with store.transaction('read') as db:
        rows = db.execute("""SELECT c.*, a.code AS account_code FROM truth_cells c LEFT JOIN cfg_accounts a ON a.id=c.account_id
                             WHERE (%s::text IS NULL OR c.status=%s) AND (%s::text IS NULL OR c.kind=%s) AND (%s::text IS NULL OR c.broker_symbol=%s)
                               AND (%s::text IS NULL OR c.timeframe=%s)
                             ORDER BY CASE c.status WHEN 'PRODUCTION' THEN 0 WHEN 'VALIDATED' THEN 1 WHEN 'WATCH' THEN 2 WHEN 'CANDIDATE' THEN 3 ELSE 4 END,
                                      c.edge_r DESC NULLS LAST LIMIT %s""",
                         (status, status, kind, kind, symbol, symbol, tf, tf, limit)).fetchall()
        counts = {r['status']: r['n'] for r in db.execute('SELECT status, count(*) AS n FROM truth_cells GROUP BY status').fetchall()}
    return {'items': [{**truth.cell_summary(r), 'account_code': r['account_code']} for r in rows], 'counts': counts}


@router.get('/truth/cells/{cell_id}')
def cell(cell_id: UUID, response: Response, _: str = Depends(require_operator)):
    _ns(response)
    with store.transaction('read') as db:
        r = db.execute('SELECT * FROM truth_cells WHERE id=%s', (cell_id,)).fetchone()
        if not r:
            raise HTTPException(404, 'Research cell not found.')
        return cockpit.formula_card(db, account_id=r['account_id'], symbol=r['broker_symbol'], tf=r['timeframe'], kind=r['kind'])


@router.post('/truth/cells/{cell_id}/status')
def cell_status(cell_id: UUID, payload: StatusIn, user: Principal = Depends(_research)):
    return truth.set_status(user.username, cell_id, payload.status, payload.reason,
                            may_promote=user.may('strategy.version.approve', 'RISK_APPROVER'))


@router.get('/watches')
def list_watches(response: Response, _: str = Depends(require_operator)):
    _ns(response)
    with store.transaction('read') as db:
        return {'items': cockpit.watches(db)}


@router.post('/watches', status_code=201)
def add_watch(payload: cockpit.WatchIn, user: Principal = Depends(_ops)):
    return cockpit.save_watch(user.username, payload)


@router.put('/watches/{watch_id}')
def edit_watch(watch_id: UUID, payload: cockpit.WatchIn, user: Principal = Depends(_ops)):
    return cockpit.save_watch(user.username, payload, watch_id)


@router.delete('/watches/{watch_id}', status_code=204)
def remove_watch(watch_id: UUID, payload: ReasonIn, user: Principal = Depends(_ops)):
    cockpit.delete_watch(user.username, watch_id, payload.reason)
    return Response(status_code=204)


@router.post('/watches/{watch_id}/evaluate')
def evaluate_watch(watch_id: UUID, user: Principal = Depends(_ops)):
    """"Decide now": run the watch's decision on its last closed bar (the loop does this once a minute). 1.47.0 (SG-03):
    this evaluates only. It never places an order, on any mode: a plan that AUTO would have placed is held for approval,
    and the answer says why nothing was placed. Two clicks give one decision (one per closed bar)."""
    with store.transaction('write') as db:
        w = db.execute('SELECT * FROM cockpit_watches WHERE id=%s', (watch_id,)).fetchone()
        if not w:
            raise HTTPException(404, 'Watch not found.')
        row = cockpit.decide_watch(db, dict(w), truth.settings(db), auto=False, hold=cockpit.MANUAL_HOLD, manual=True)
        from .trading.common import settings as runtime_settings
        why = ['"Decide now" evaluates only: it never places an order']
        if w['status'] != 'ACTIVE':
            why.append('the watch is paused: its plans are shown only and cannot be approved until it is resumed')
        if not runtime_settings(db).get('runtime_enabled'):
            why.append('the trading runtime is paused: AUTO waits')
        if row and row['decision'] == 'TAKE' and row['state'] == 'PENDING':
            why.append('to place this plan: Decisions › Approve')
    return {'decision': store.clean(row) if row else None, 'note': None if row else 'no new closed bar since the last decision',
            'placed': False, 'why_not_placed': why}


@router.get('/decisions')
def list_decisions(response: Response, state: str | None = Query(None, pattern=r'^(SHOWN|PENDING|PLACED|REJECTED|EXPIRED|FAILED|SKIPPED|SUPERSEDED)$'),
                   limit: int = Query(200, ge=1, le=2000), _: str = Depends(require_operator)):
    _ns(response)
    with store.transaction('read') as db:
        return {'items': cockpit.decisions(db, state, limit)}


@router.get('/decisions/{decision_id}/history')
def decision_history(decision_id: UUID, response: Response, _: str = Depends(require_operator)):
    """1.47.0 (EX-09): every change of one plan, oldest first — who or what, why, and the orders."""
    _ns(response)
    with store.transaction('read') as db:
        if not db.execute('SELECT 1 FROM cockpit_decisions WHERE id=%s', (decision_id,)).fetchone():
            raise HTTPException(404, 'Decision not found.')
        return {'items': cockpit.history(db, decision_id)}


@router.get('/protection')
def list_protection(response: Response, open_only: bool = Query(True), decision_id: UUID | None = Query(None), _: str = Depends(require_operator)):
    """1.48.0 (EX-02): the stop after a filled TP1, per plan and open entry: moved, to do by hand, refused or unanswered."""
    _ns(response)
    with store.transaction('read') as db:
        return {'items': protection.listing(db, open_only, decision_id)}


@router.post('/protection/{step_id}/resolve')
def resolve_protection(step_id: UUID, payload: protection.ResolveIn, user: Principal = Depends(_ops)):
    """A person closes a step COREI could not do: the stop was moved at the broker (with the stop now seen there), or it
    is left as it is (with the reason). Needs the right to trade the account."""
    return protection.resolve(user.username, step_id, payload)


@router.post('/decisions/{decision_id}/approve')
def approve(decision_id: UUID, payload: ReasonIn, user: Principal = Depends(_ops)):
    return cockpit.approve(user.username, decision_id, payload.reason)


@router.post('/decisions/{decision_id}/reject')
def reject(decision_id: UUID, payload: ReasonIn, user: Principal = Depends(_ops)):
    return cockpit.reject(user.username, decision_id, payload.reason)


@router.post('/tick')
def tick_now(user: Principal = Depends(_ops)):
    """"Run the loop now": the cockpit loop once (watches, expiry, live truth); the runtime runs it every minute.
    1.47.0 (SG-03): run by hand it evaluates only — it never places, whatever the watch mode and whether the runtime is
    paused or not. Plans AUTO would have placed are held for approval."""
    out = cockpit.tick(datetime.now(timezone.utc), force=True, auto=False, hold=cockpit.MANUAL_HOLD)
    return {**out, 'placed': False, 'why_not_placed': ['"Run the loop now" evaluates only: it never places an order; AUTO plans are held for approval']}


# ---------- command view ----------

@command.get('')
def command_lens(response: Response, lens: str = Query('PERSON', pattern=r'^(PERSON|BROKER|STRATEGY|RISK|EXECUTION)$'),
                 env: str | None = Query(None, pattern=r'^(PAPER|DEMO|LIVE|UAT|SANDBOX)$'), q: str | None = Query(None, max_length=80),
                 user: Principal = Depends(current_user)):
    _ns(response)
    with store.transaction('read') as db:
        return cv.lens(db, user, lens, env, q)


@command.get('/attention')
def command_attention(response: Response, user: Principal = Depends(current_user)):
    _ns(response)
    with store.transaction('read') as db:
        return {'items': cv.attention(db, user)}


@command.get('/accounts/{account_id}')
def command_account(account_id: UUID, response: Response, user: Principal = Depends(current_user)):
    _ns(response)
    with store.transaction('read') as db:
        return cv.account_detail(db, user, account_id)


@command.get('/views')
def command_views(response: Response, user: Principal = Depends(current_user)):
    _ns(response)
    with store.transaction('read') as db:
        return {'items': cv.views(db, user)}


@command.post('/views', status_code=201)
def command_add_view(payload: cv.ViewIn, user: Principal = Depends(current_user)):
    return cv.save_view(user, payload)


@command.put('/views/{view_id}')
def command_edit_view(view_id: UUID, payload: cv.ViewIn, user: Principal = Depends(current_user)):
    return cv.save_view(user, payload, view_id)


@command.delete('/views/{view_id}', status_code=204)
def command_delete_view(view_id: UUID, user: Principal = Depends(current_user)):
    cv.delete_view(user, view_id)
    return Response(status_code=204)
