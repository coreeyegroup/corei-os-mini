"""HTTP API for the trading core, Stages 3–8 (signals, strategies, risk, portfolio, execution, post-trade).

Why it exists: the stage screens and the system map read and control the trading core through one place.
Purpose: /api/trading/* — overview KPIs per stage; every formula by stage (/formulas); the signal library (catalogue,
definitions, overview, live board, one instrument across timeframes, flips, correlation, explain with worked equations,
research of one or all signals: IC, hit rate, quintiles); the strategy monitor; the execution handoff (decision flow,
execute / decline a waiting decision, execution policy per deployment); settings; runtime state and Run now; signals (list, detail,
manual, cancel, quality); the workspace chart (bars, the strategies' studies, signals, decisions, orders, fills, positions); intents; backtests; risk limits, kill switches, decisions and a pre-trade preview;
orders (blotter, detail, ticket with routing, cancel, resolve UNKNOWN, release a held LIVE order, look up at the broker,
dispatcher status); paper accounts and FX rates; setup gates and overrides; governance (strategy evidence, risk-minimum profiles, presets, timeframe copies); workspace control desks (plan, start / pause / stop, staged changes, results); fills; positions, exposure, equity, capital, performance, partitions and allocation, copy links,
attribution; VaR, stress scenarios, margin; optimisation and walk-forward, drift; post-trade reconciliation and breaks,
broker book, TCA, trade journal, statements, order audit trail and CSV exports.
Roles: signed-in operators read; Trading operations places tickets, manual signals, flattens, cancels and engages
kill switches; Risk approver changes limits, releases kill switches, resolves UNKNOWN orders and changes settings.
Must never: bypass trading.risk or trading.oms, or return a secret.
Dependencies: trading.*, operator_auth, config_store. Consumers: the workstation UI.
Architectural position: API layer over Stages 3–7.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import config_store as store
from .config_api import parse
from .operator_auth import Principal, current_user, optional_reauth, require_operator, require_role, scoped_accounts, session_user
from .trading import (algorithms, algos, backtest, brokers, copytrade, handoff, quickstart, execution, oms, optimise, partitions, portfolio, posttrade, risk, runtime, signals,
                      signal_library, strategy_health, strategy_lib, var, workspace_control as desks, workspaces, governance, setup_gates, paper)
from . import formulas
from .trading import execution_intel as ei
from .trading import truth as truth_mod
from .trading.common import settings as read_settings

router = APIRouter(prefix='/api/trading', tags=['trading'])
_ops = require_role('TRADING_OPS')
_risk = require_role('RISK_APPROVER')
_ops_or_risk = require_role('TRADING_OPS', 'RISK_APPROVER')


def _no_store(response: Response) -> None:
    response.headers['Cache-Control'] = 'no-store'


def _j(v):
    """JSON-safe: Decimals as strings (exact), datetimes as ISO text."""
    if isinstance(v, Decimal):
        return format(v.normalize(), 'f')  # exact, without trailing zeros or exponent
    if isinstance(v, dict):
        return {k: _j(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_j(x) for x in v]
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, UUID):
        return str(v)
    return v


@router.get('/workspaces')
def workspace_layouts(response: Response, user: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return workspaces.layouts(db, user)


@router.put('/workspaces')
def save_workspace_layouts(payload: workspaces.Layouts, response: Response, user: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('update') as db:
        return workspaces.save_layouts(db, user, payload)


@router.get('/workspaces/catalogue')
def workspace_catalogue(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(workspaces.catalogue(db))


@router.get('/workspaces/snapshot')
def workspace_snapshot(response: Response, mode: workspaces.Mode, timeframe: workspaces.Timeframe,
                       account: UUID | None = None, instrument: UUID | None = None, deployment: UUID | None = None,
                       source: UUID | None = None, symbol: str = Query('', max_length=200), _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(workspaces.snapshot(db, mode, timeframe, account, instrument, deployment, source, symbol))


@router.get('/workspaces/decision/{decision}')
def workspace_decision(decision: UUID, account: UUID, mode: workspaces.Mode, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(workspaces.decision_orders(db, decision, account, mode))


class WorkspaceScanStart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0)


@router.get('/workspaces/{number}/scan')
def workspace_scan_status(number: int, response: Response, user: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(workspaces.scan_status(db, user, number))


@router.post('/workspaces/{number}/scan', status_code=202)
def workspace_scan_start(number: int, payload: WorkspaceScanStart, response: Response, user: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('write') as db:
        return _j(workspaces.start_scan(db, user, number, payload.revision))


@router.post('/workspaces/{number}/scan/{run_id}/{action}')
def workspace_scan_action(number: int, run_id: UUID, action: Literal['cancel', 'resume'],
                          response: Response, user: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('write') as db:
        return _j(workspaces.scan_action(db, user, number, run_id, action))


# ----- setup: eight gates per track (Paper, DEMO, LIVE), levels from off to hard, scoped and time-boxed overrides -----

class _Reason(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


@router.get('/setup')
def setup_status(response: Response, _: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(setup_gates.status(db))


@router.get('/setup/landing')
def setup_landing(response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(setup_gates.landing(db, user))


@router.post('/e2e-checks', status_code=201)
def start_e2e_check(payload: dict, user: Principal = Depends(_ops), confirmed: bool = Depends(optional_reauth)):
    """1.24.0: one recorded run of the whole flow on a deployment (paper, or DEMO with the word typed and the password
    confirmed, since it sends real broker orders; never LIVE)."""
    from .trading import e2e
    return _j(e2e.start(user.username, parse(e2e.CheckIn, payload), confirmed))


@router.get('/e2e-checks')
def list_e2e_checks(response: Response, _: Principal = Depends(current_user)):
    _no_store(response)
    from .trading import e2e
    return {'items': _j(e2e.listing())}


@router.get('/e2e-checks/{run_id}')
def get_e2e_check(run_id: UUID, response: Response, _: Principal = Depends(current_user)):
    _no_store(response)
    from .trading import e2e
    return _j(e2e.get(run_id))


@router.get('/operate')
def operate_path(response: Response, track: Literal['PAPER', 'DEMO', 'LIVE'] | None = None, user: Principal = Depends(current_user)):
    """UX-04 (1.23.0): one ordered path from set-up to a reconciled trade, with the next step."""
    _no_store(response)
    from .trading import operate
    with store.transaction('read') as db:
        from .access import gate
        return _j(operate.path(db, track, platform=gate.is_platform(user)))


@router.get('/readiness')
def readiness_summary(response: Response, track: Literal['PAPER', 'DEMO', 'LIVE'] | None = None, _: Principal = Depends(current_user)):
    """P-A (1.26.0): one readiness engine — setup gates, operate path, pre-LIVE policy and deployments in one list."""
    _no_store(response)
    from .trading import readiness_engine
    with store.transaction('read') as db:
        return _j(readiness_engine.summary(db, track))


@router.get('/setup/report')
def setup_report(response: Response, _: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(setup_gates.report(db))


@router.put('/setup/policy')
def setup_policy(payload: setup_gates.PolicyIn, response: Response, user: Principal = Depends(current_user)):
    """Gate levels: Administrator or Risk approver; loosening a LIVE gate waits for a second person."""
    _no_store(response)
    if not user.may('org.settings.edit', 'ADMIN', 'RISK_APPROVER'):
        raise HTTPException(403, 'Changing gate levels needs Administrator or Risk approver.')
    return _j(setup_gates.set_policy(user.username, payload))


@router.post('/setup/policy/approve')
def setup_policy_approve(payload: _Reason, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    if not user.may('org.settings.edit', 'ADMIN', 'RISK_APPROVER'):
        raise HTTPException(403, 'Approving gate levels needs Administrator or Risk approver.')
    return _j(setup_gates.approve_pending(user.username, payload.reason))


@router.post('/setup/policy/reject')
def setup_policy_reject(payload: _Reason, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    if not user.may('org.settings.edit', 'ADMIN', 'RISK_APPROVER'):
        raise HTTPException(403, 'Rejecting gate levels needs Administrator or Risk approver.')
    return _j(setup_gates.reject_pending(user.username, payload.reason))


@router.post('/setup/overrides', status_code=201)
def setup_override(payload: setup_gates.OverrideIn, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    return _j(setup_gates.request_override(user, payload))


@router.post('/setup/overrides/{override_id}/approve')
def setup_override_approve(override_id: UUID, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    return _j(setup_gates.approve_override(user, override_id))


@router.post('/setup/overrides/{override_id}/revoke')
def setup_override_revoke(override_id: UUID, payload: _Reason, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    return _j(setup_gates.revoke_override(user, override_id, payload.reason))


# ----- paper accounts: many simulated accounts, any currency and amount, any instrument and strategy -----

@router.get('/paper-accounts')
def paper_list(response: Response, archived: bool = False, _: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j({'items': paper.listing(db, archived), 'currencies': paper.CURRENCIES})


@router.get('/paper-accounts/{account_id}')
def paper_detail(account_id: UUID, response: Response, _: Principal = Depends(current_user)):
    """One paper account as a broker terminal shows it."""
    _no_store(response)
    with store.transaction('read') as db:
        if not paper.is_paper(db, account_id):
            raise HTTPException(404, 'Paper account not found.')
        return _j(paper.detail(db, account_id))


@router.get('/topbar')
def topbar(response: Response, _: Principal = Depends(current_user)):
    """What the top bar shows besides the overview: engaged kill switches, running workspaces, orders whose outcome is
    unknown, decisions waiting for approval, and the server clock (display only)."""
    _no_store(response)
    with store.transaction('read') as db:
        kills = db.execute("SELECT scope, count(*) AS n FROM risk_kill_switches WHERE engaged GROUP BY scope").fetchall()
        desks = db.execute("SELECT state, count(*) AS n FROM ws_workspaces GROUP BY state").fetchall()
        unknown = db.execute("SELECT count(*) AS n FROM oms_orders WHERE state='UNKNOWN'").fetchone()['n']
        pending = db.execute("SELECT count(*) AS n FROM tr_intents WHERE outcome='PENDING'").fetchone()['n']
        now = db.execute('SELECT now() AS t').fetchone()['t']
    return _j({'kill_switches': {r['scope']: r['n'] for r in kills}, 'desks': {r['state']: r['n'] for r in desks},
               'unknown_orders': unknown, 'approvals_waiting': pending, 'server_time': now})


@router.post('/paper-accounts', status_code=201)
def paper_create(payload: paper.PaperIn, response: Response, user: Principal = Depends(_ops)):
    _no_store(response)
    return _j(paper.create(user.username, payload))


@router.put('/paper-accounts/{account_id}')
def paper_update(account_id: UUID, payload: paper.PaperUpdate, response: Response, user: Principal = Depends(_ops)):
    _no_store(response)
    return _j(paper.update(user.username, account_id, payload))


@router.put('/paper-accounts/{account_id}/funds')
def paper_funds(account_id: UUID, payload: paper.FundsIn, response: Response, user: Principal = Depends(_ops)):
    _no_store(response)
    return _j(paper.set_funds(user.username, account_id, payload))


@router.post('/paper-accounts/{account_id}/clone', status_code=201)
def paper_clone(account_id: UUID, payload: paper.CloneIn, response: Response, user: Principal = Depends(_ops)):
    """Start again with the same settings: a new account; the old one is archived with its history."""
    _no_store(response)
    return _j(paper.clone(user.username, account_id, payload))


@router.post('/paper-accounts/{account_id}/archive')
def paper_archive(account_id: UUID, payload: _Reason, response: Response, user: Principal = Depends(_ops)):
    _no_store(response)
    return _j(paper.archive(user.username, account_id, payload.reason))


@router.get('/fx-rates')
def fx_list(response: Response, _: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j({'items': paper.fx_rates(db)})


@router.put('/fx-rates')
def fx_set(payload: paper.FxIn, response: Response, user: Principal = Depends(_risk)):
    """A rate a person enters; used only when no collected pair (direct, inverse or through USD/EUR) gives one."""
    _no_store(response)
    return _j(paper.set_fx(user.username, payload))


@router.delete('/fx-rates/{base}/{quote}', status_code=204)
def fx_delete(base: str, quote: str, user: Principal = Depends(_risk)):
    paper.delete_fx(user.username, base, quote)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})


# ----- governance: strategy evidence and risk minimums (profiles: none / retail / professional / institutional) -----

@router.get('/governance')
def governance_policies(response: Response, _: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j({'strategy_evidence': governance.evidence_policy(db), 'risk_minimum': governance._public_risk(governance.risk_policy(db)),
                   'profiles': {'strategy_evidence': governance.EVIDENCE_PROFILES, 'risk_minimum': governance.RISK_PROFILES,
                                'demo_needed': {k: [list(g) for g in v] for k, v in governance.DEMO_NEEDED.items()}},
                   'demo_unmet': governance.demo_unmet(db),
                   # 1.49.0 (D10): the other policy with the same three words, shown beside this one with its own name
                   'other_policy': {'name': 'Strategy gates (stage moves G0–G6)', 'value': _si_mode(db),
                                    'where': 'Strategies › Strategy intelligence settings'}})


def _si_mode(db) -> str:
    from .stratintel import settings as si_settings
    return si_settings.get(db)['mode']


@router.put('/governance/{key}')
def governance_set(key: Literal['strategy_evidence', 'risk_minimum'], payload: governance.PolicyIn, response: Response,
                   user: Principal = Depends(_risk)):
    _no_store(response)
    return _j(governance.set_policy(user.username, key, payload))


@router.get('/strategy-versions/{version_id}/evidence')
def version_evidence(version_id: UUID, response: Response,
                     timeframe: Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] | None = None,
                     _: Principal = Depends(current_user)):
    """The version's evidence; with a timeframe, its evidence on that timeframe (1.19.0, a deployment override)."""
    _no_store(response)
    with store.transaction('read') as db:
        return _j(governance.evidence(db, version_id, timeframe=timeframe))


@router.post('/strategies/clone-timeframe', status_code=201)
def strategy_clone_timeframe(payload: governance.CloneIn, response: Response, user: Principal = Depends(_ops)):
    _no_store(response)
    return _j(governance.clone_to_timeframe(user.username, payload))


@router.post('/risk/presets')
def risk_preset(payload: governance.PresetIn, response: Response, user: Principal = Depends(current_user)):
    """dry_run: what the profile would set (anyone); otherwise create or tighten the account's limits (Risk approver)."""
    _no_store(response)
    if not payload.dry_run and not user.may('risk.limit.edit', 'RISK_APPROVER'):
        raise HTTPException(403, 'Applying limits needs the Risk approver role.')
    return _j(governance.apply_preset(user.username, payload))


# ----- workspace control desks: shared Input → Processing → Output with Start / Pause / Stop -----

@router.get('/desks')
def desk_list(response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j({'items': desks.listing(db, user)})


@router.get('/desks/catalogue')
def desk_catalogue(response: Response, _: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(desks.catalogue(db))


@router.post('/desks/plan')
def desk_plan_preview(payload: desks.Config, response: Response, _: Principal = Depends(current_user)):
    """What a config would run and every check, before saving it."""
    _no_store(response)
    with store.transaction('read') as db:
        return _j(desks.plan(db, payload))


@router.post('/desks/library-strategy')
def desk_library_strategy(payload: desks.LibraryStrategyIn, response: Response, user: Principal = Depends(require_role('TRADING_OPS'))):
    """0.71.2: a strategy-library signal as a desk strategy (reused, or created with a draft version)."""
    _no_store(response)
    with store.transaction('create') as db:
        return desks.library_strategy(db, user, payload)


@router.post('/desks/check-program')
def desk_check_program(payload: ei.Profile, _: str = Depends(require_operator)):
    """0.83.0: check a desk's decision program or formula (the steps it found, or the line that is wrong). Runs nothing."""
    return ei_check(payload)


@router.post('/desks/engine-strategy')
def desk_engine_strategy(payload: desks.EngineStrategyIn, response: Response, user: Principal = Depends(require_role('TRADING_OPS'))):
    """0.82.0: the decision engine's signals as a draft strategy that originates entries once backtested and approved."""
    _no_store(response)
    with store.transaction('create') as db:
        return desks.engine_strategy(db, user, payload)


@router.post('/desks', status_code=201)
def desk_create(payload: desks.DeskIn, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('create') as db:
        return _j(desks.create(db, user, payload))


@router.post('/desks/import/{number}', status_code=201)
def desk_import(number: int, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('create') as db:
        return _j(desks.import_layout(db, user, number))


@router.get('/desks/{desk_id}')
def desk_detail(desk_id: UUID, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(desks.detail(db, desk_id, user))


@router.put('/desks/{desk_id}')
def desk_update(desk_id: UUID, payload: desks.DeskUpdate, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('update') as db:
        return _j(desks.update(db, user, desk_id, payload))


@router.delete('/desks/{desk_id}', status_code=204)
def desk_delete(desk_id: UUID, version: int = Query(ge=1), user: Principal = Depends(current_user)):
    with store.transaction('delete') as db:
        desks.delete(db, user, desk_id, version)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})


@router.get('/desks/{desk_id}/pipeline')
def desk_pipeline(desk_id: UUID, response: Response, user: Principal = Depends(current_user)):
    """0.72.0: each desk strategy's stage (draft → backtested → approved → paper record) and its next step."""
    _no_store(response)
    with store.transaction('read') as db:
        return _j(desks.pipeline(db, user, desk_id))


class FlowIn(BaseModel):
    config: desks.Config | None = None   # the settings on screen; None: the desk's saved settings
    live: bool = False                   # 0.87.0: also the engine now per instrument — confirmed (last closed bar) and provisional (forming bar)


class TraceIn(BaseModel):
    """0.87.0: the chart's Decision indicator — the recipe on screen (a desk's engine), replayed on one chart source."""
    model_config = ConfigDict(extra='forbid')
    engine: ei.Profile = Field(default_factory=ei.Profile)
    account_id: UUID
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: str | None = Field(None, pattern='^(M1|M5|M15|M30|H1|H4|D1)$')   # the chart's; None: the recipe's own
    since: datetime | None = None
    provisional: bool = True


@router.post('/decision/trace')
def decision_trace(payload: TraceIn, response: Response, _: str = Depends(require_operator)):
    """Every entry the recipe would have made on these bars, with entry, stop, targets and how each ended; the decision on
    the last closed bar and, provisionally, on the forming bar. Read-only: nothing is recorded or sent."""
    from .trading import chart, decision_trace as dt
    _no_store(response)
    p = payload.engine.model_copy(update={'timeframe': payload.timeframe}) if payload.timeframe else payload.engine
    with store.transaction('read') as db:
        iid = chart._instrument(db, payload.account_id, payload.symbol)
        return _j(dt.trace(db, p, payload.account_id, payload.symbol, UUID(iid) if iid else None, since=payload.since, provisional=payload.provisional))


@router.post('/desks/{desk_id}/flow')
def desk_flow(desk_id: UUID, payload: FlowIn, response: Response, user: Principal = Depends(current_user)):
    """0.83.0: the desk's end-to-end flow — every stage's output for its instruments, accounts and runs. Read-only."""
    from .trading import desk_flow as df
    _no_store(response)
    with store.transaction('read') as db:
        return _j(df.flow(db, user, desk_id, payload.config, live=payload.live))


@router.post('/desks/{desk_id}/flow/stream')
async def desk_flow_stream(desk_id: UUID, payload: FlowIn, request: Request, every: int = Query(5, ge=1, le=300),
                           events_max: int = Query(100000, ge=1, le=100000), user: Principal = Depends(current_user)):
    """0.87.0: the same flow pushed every `every` seconds as server-sent events while the desk is open (at most 15 minutes per
    connection; the screen reconnects). Each event is the whole flow, with its own time. Read-only."""
    import asyncio
    import json
    import time
    from fastapi.concurrency import run_in_threadpool
    from fastapi.responses import StreamingResponse
    from .trading import desk_flow as df

    def compute():
        with store.transaction('read') as db:
            return _j(df.flow(db, user, desk_id, payload.config, live=payload.live))
    first = await run_in_threadpool(compute)   # a wrong desk fails here, as a normal error, before the stream opens

    async def events():
        data, until, sent = first, time.monotonic() + 900, 0
        while True:
            yield f'data: {json.dumps(data, default=str)}\n\n'
            sent += 1
            if time.monotonic() > until or sent >= events_max:
                yield 'event: end\ndata: {}\n\n'
                return
            await asyncio.sleep(every)
            if await request.is_disconnected():
                return
            try:
                data = await run_in_threadpool(compute)
            except HTTPException as e:
                data = {'error': str(e.detail)}
    return StreamingResponse(events(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no', 'Connection': 'keep-alive'})


@router.post('/desks/{desk_id}/decide')
def desk_decide(desk_id: UUID, payload: desks.DecideIn, response: Response, user: Principal = Depends(current_user)):
    """0.82.0: the Decision board — per instrument the intelligence collected, the engine's decision and (when asked) the
    AI analyst's answer, recorded. Read-only for orders."""
    _no_store(response)
    with store.transaction('create') as db:
        return _j(desks.decision_board(db, user, desk_id, payload))


@router.get('/desks/{desk_id}/decisions')
def desk_decisions(desk_id: UUID, response: Response, user: Principal = Depends(current_user)):
    """0.82.0: the desk's decision log (engine and AI evaluations at run time and on the board), newest first."""
    from .trading import decision
    _no_store(response)
    with store.transaction('read') as db:
        desks._row(db, desk_id, user)
        return _j({'items': decision.recent(db, desk_id)})


@router.get('/decision/ai-status')
def decision_ai_status(response: Response, user: Principal = Depends(current_user)):
    """0.82.0: whether the AI analyst is configured on the server (provider and model; never the key)."""
    from .trading import decision
    _no_store(response)
    return decision.ai_status()


@router.get('/desks/{desk_id}/ideas')
def desk_ideas(desk_id: UUID, response: Response, user: Principal = Depends(current_user)):
    """0.73.0: per instrument, trend strength per timeframe and the combination's probability; per strategy its trade plan."""
    _no_store(response)
    with store.transaction('read') as db:
        return _j(desks.ideas_board(db, user, desk_id))


@router.post('/desks/{desk_id}/promote')
def desk_promote(desk_id: UUID, payload: desks.PromoteIn, response: Response, user: Principal = Depends(current_user)):
    """0.72.0: one pipeline step for a desk strategy — BACKTEST (Trading ops / Risk approver) or APPROVE (Risk approver)."""
    _no_store(response)
    return _j(desks.promote(user, desk_id, payload))


@router.post('/desks/{desk_id}/validate')
def desk_validate(desk_id: UUID, response: Response, staged: bool = False, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('write') as db:
        return _j(desks.validate(db, user, desk_id, staged))


@router.get('/desks/{desk_id}/review')
def desk_review(desk_id: UUID, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(desks.review(db, user, desk_id))


@router.post('/desks/{desk_id}/discard')
def desk_discard(desk_id: UUID, payload: desks.ActIn, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('write') as db:
        return _j(desks.discard(db, user, desk_id, payload.version))


@router.post('/desks/{desk_id}/apply')
def desk_apply(desk_id: UUID, payload: desks.StartIn, response: Response, user: Principal = Depends(_risk)):
    """Apply staged changes; activating runs needs the Risk approver role, as in Strategies."""
    _no_store(response)
    with store.transaction('write') as db:
        return _j(desks.apply_staged(db, user, desk_id, payload))


@router.post('/desks/{desk_id}/start')
def desk_start(desk_id: UUID, payload: desks.StartIn, response: Response, user: Principal = Depends(_risk)):
    _no_store(response)
    with store.transaction('write') as db:
        return _j(desks.start(db, user, desk_id, payload))


@router.post('/desks/{desk_id}/pause')
def desk_pause(desk_id: UUID, payload: desks.ActIn, response: Response, user: Principal = Depends(_ops_or_risk)):
    _no_store(response)
    with store.transaction('write') as db:
        return _j(desks.pause(db, user, desk_id, payload))


@router.post('/desks/{desk_id}/resume')
def desk_resume(desk_id: UUID, payload: desks.ActIn, response: Response, user: Principal = Depends(_risk)):
    _no_store(response)
    with store.transaction('write') as db:
        return _j(desks.resume(db, user, desk_id, payload))


@router.post('/desks/{desk_id}/stop')
def desk_stop(desk_id: UUID, payload: desks.StopIn, response: Response, user: Principal = Depends(_ops_or_risk)):
    """Pause every run first (committed), then cancel or close as the stop policy says, through the OMS."""
    _no_store(response)
    with store.transaction('write') as db:
        desk, follow = desks.stop(db, user, desk_id, payload)
    return _j({**desk, 'result': desks.stop_follow_up(user.username, follow)})


class DeskEmergency(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


@router.post('/desks/{desk_id}/emergency')
def desk_emergency(desk_id: UUID, payload: DeskEmergency, response: Response, user: Principal = Depends(_ops_or_risk)):
    _no_store(response)
    with store.transaction('write') as db:
        return _j(desks.emergency(db, user, desk_id, payload.reason))


@router.delete('/desks/{desk_id}/runs/{deployment_id}')
def desk_release_run(desk_id: UUID, deployment_id: UUID, response: Response, version: int = Query(ge=1),
                     user: Principal = Depends(_ops_or_risk)):
    _no_store(response)
    with store.transaction('write') as db:
        return _j(desks.release_run(db, user, desk_id, deployment_id, version))


@router.post('/desks/{desk_id}/test', status_code=202)
def desk_test(desk_id: UUID, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('write') as db:
        return _j(desks.test_run(db, user, desk_id))


@router.get('/desks/{desk_id}/test')
def desk_test_status(desk_id: UUID, response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(desks.test_status(db, user, desk_id))


@router.get('/desks/{desk_id}/results/{tab}')
def desk_results(desk_id: UUID, tab: Literal['runs', 'signals', 'decisions', 'orders', 'positions', 'log'], response: Response,
                 limit: int = Query(100, ge=1, le=500), user: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j({'items': desks.results(db, user, desk_id, tab, limit)})


# ----- overview: one line per stage for the system map and each stage's header -----

@router.get('/overview')
def overview(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    with store.transaction('read') as db:
        dep = {r['status']: r['n'] for r in db.execute('SELECT status, count(*) AS n FROM cfg_deployments GROUP BY 1').fetchall()}
        modes = {r['mode']: r['n'] for r in db.execute("SELECT mode, count(*) AS n FROM cfg_deployments WHERE status='ACTIVE' GROUP BY 1").fetchall()}
        sig = {r['state']: r['n'] for r in db.execute('SELECT state, count(*) AS n FROM tr_signals WHERE created_at >= %s GROUP BY 1', (day,)).fetchall()}
        orders = {r['state']: r['n'] for r in db.execute('SELECT state, count(*) AS n FROM oms_orders WHERE created_at >= %s GROUP BY 1', (day,)).fetchall()}
        open_orders = db.execute('SELECT count(*) AS n FROM oms_orders WHERE state = ANY(%s)', (list(oms.OPEN),)).fetchone()['n']
        unknown = db.execute("SELECT count(*) AS n FROM oms_orders WHERE state='UNKNOWN'").fetchone()['n']
        kills = db.execute('SELECT count(*) AS n FROM risk_kill_switches WHERE engaged').fetchone()['n']
        limits_n = db.execute('SELECT count(*) AS n FROM risk_limits WHERE enabled').fetchone()['n']
        refused = db.execute('SELECT count(*) AS n FROM risk_decisions WHERE NOT approved AND at >= %s', (day,)).fetchone()['n']
        pos = portfolio.positions(db)
        accounts = sorted({str(p['account_id']) for p in pos} | {str(r['account_id']) for r in db.execute('SELECT DISTINCT account_id FROM oms_fills WHERE at >= %s', (day,)).fetchall()})
        pnl = [{'account_id': a, **_j({k: v for k, v in portfolio.equity(db, a).items() if k in ('currency', 'equity', 'drawdown_pct')}),
                'today': _j(portfolio.day_pnl(db, a))} for a in accounts]
        backtests = db.execute('SELECT count(*) AS n FROM tr_backtests').fetchone()['n']
        cfg = read_settings(db)
        errors = db.execute('SELECT count(*) AS n FROM tr_runtime_state r JOIN cfg_deployments d ON d.id=r.deployment_id WHERE d.status=%s AND r.last_error IS NOT NULL',
                            ('ACTIVE',)).fetchone()['n']
        execution_status = execution.status(db)
        pt = posttrade.overview(db)
    return {'deployments': dep, 'active_modes': modes, 'signals_today': sig, 'orders_today': orders, 'open_orders': open_orders, 'unknown_orders': unknown,
            'kill_switches': kills, 'limits': limits_n, 'refused_today': refused, 'positions': len(pos), 'accounts': pnl, 'backtests': backtests,
            'runtime': {**runtime.STATUS, 'enabled': cfg.get('runtime_enabled'), 'deployments_with_problems': errors},
            'execution': _j(execution_status), 'posttrade': _j(pt)}


# ----- settings -----

class SettingsIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    runtime_enabled: bool
    max_quote_age_seconds: int = Field(ge=1, le=86400)
    max_spread_atr_pct: Decimal = Field(gt=0, le=1000)
    block_on_event: bool
    min_strength: int = Field(ge=0, le=100)
    decision_mode: Literal['LATEST', 'AGREE']
    agree_count: int = Field(ge=2, le=10)
    paper_slippage_ticks: int = Field(ge=0, le=1000)
    default_capital: Decimal = Field(gt=0, max_digits=20, decimal_places=2)
    # Execution, post-trade, drift and VaR (0.45); left out = unchanged.
    broker_magic: int | None = Field(default=None, ge=1, le=2147483647)
    max_deviation_points: int | None = Field(default=None, ge=0, le=100000)
    broker_timeout_seconds: int | None = Field(default=None, ge=5, le=300)
    unknown_check_seconds: int | None = Field(default=None, ge=5, le=3600)
    pre_check_orders: bool | None = None
    upstox_product: Literal['D', 'I', 'MTF'] | None = None
    live_four_eyes: Literal['OFF', 'MANUAL', 'ALL'] | None = None
    recon_interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    recon_qty_tolerance: Decimal | None = Field(default=None, ge=0, max_digits=38, decimal_places=12)
    recon_cash_tolerance: Decimal | None = Field(default=None, ge=0, max_digits=38, decimal_places=12)
    recon_fee_tolerance_pct: Decimal | None = Field(default=None, ge=0, le=1000, max_digits=10, decimal_places=4)
    recon_confirm_minutes: int | None = Field(default=None, ge=1, le=1440)
    drift_action: Literal['ALERT', 'PAUSE'] | None = None
    drift_cusum_k: Decimal | None = Field(default=None, ge=0, le=10, max_digits=10, decimal_places=4)
    drift_cusum_h: Decimal | None = Field(default=None, gt=0, le=50, max_digits=10, decimal_places=4)
    recon_kill_on_break: bool | None = None
    drift_min_trades: int | None = Field(default=None, ge=5, le=10000)
    drift_tolerance_pct: Decimal | None = Field(default=None, gt=0, le=1000)
    var_confidence: Literal['90', '95', '97.5', '99', '99.5'] | None = None
    var_lookback_bars: int | None = Field(default=None, ge=30, le=5000)
    var_timeframe: Literal['M15', 'M30', 'H1', 'H4', 'D1'] | None = None
    realign_max_attempts: int | None = Field(default=None, ge=0, le=50)
    # Trading day for daily loss (1.4.0): IANA time zone and local start time; left out = unchanged.
    trading_day_timezone: str | None = Field(default=None, min_length=1, max_length=64)
    trading_day_start: str | None = Field(default=None, pattern=r'^([01][0-9]|2[0-3]):[0-5][0-9]$')
    # G16 (1.8.0): the currency firm-wide limits are counted in; left out = unchanged.
    firm_currency: str | None = Field(default=None, pattern=r'^[A-Z0-9]{2,10}$')
    # S-1.6: how old the broker's own trading permission may be for a LIVE order (hours).
    permission_max_age_hours: int | None = Field(default=None, ge=1, le=168)
    version: int
    reason: str = Field(min_length=5, max_length=500)


@router.get('/settings')
def get_settings(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _j(read_settings())


@router.put('/settings')
def put_settings(payload: dict, user: Principal = Depends(_risk)):
    data = parse(SettingsIn, payload)
    if data.trading_day_timezone is not None:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(data.trading_day_timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(422, f'Unknown time zone {data.trading_day_timezone!r}: use an IANA name such as Asia/Kolkata, '
                                     'America/New_York or UTC.') from None
    with store.transaction('write') as db:
        before = db.execute('SELECT * FROM tr_settings WHERE id FOR UPDATE').fetchone()
        if before['version'] != data.version:
            raise HTTPException(409, 'The settings were changed by someone else: reload and try again.')
        vals = {k: v for k, v in data.model_dump(exclude={'version', 'reason'}).items() if v is not None}
        after = db.execute('UPDATE tr_settings SET ' + ', '.join(f'{k}=%s' for k in vals) + ', version=version+1, updated_by=%s, updated_at=now() WHERE id RETURNING *',
                           (*vals.values(), user.username)).fetchone()
        store.audit(db, user.username, 'UPDATE_TRADING_SETTINGS', 'trading_settings', 'singleton', dict(before), dict(after), data.reason)
        return _j(dict(after))


# ----- Stage 4: runtime, algorithms, backtests -----

@router.get('/runtime')
def runtime_state(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(runtime.state(db)), 'status': _j(runtime.STATUS)}


@router.post('/runtime/run')
def run_now(user: Principal = Depends(_ops_or_risk)):
    """One trading cycle now (also when the runtime is paused: an explicit operator action)."""
    return _j(runtime.cycle(force=True))


@router.get('/algorithms')
def algorithm_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return {'items': [{'id': k, 'label': v['label'], 'description': v['description'], 'equation': v.get('equation'), 'strength_equation': v.get('strength_equation'), 'schema': v['model'].model_json_schema()}
                      for k, v in algorithms.ALGORITHMS.items()]}


# ----- every calculation, by stage (shown in each workspace) -----

@router.get('/formulas')
def formula_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return {'stages': formulas.catalogue()}   # 1.26.0 (CR-25): each entry carries graph_id (its worked graph)


# ----- Stage 3: the signal library -----

_TF_MIN = {'M1': 1, 'M5': 5, 'M15': 15, 'M30': 30, 'H1': 60, 'H4': 240, 'D1': 1440}


def _last_bar_time(db, account_id, symbol: str) -> datetime:
    """Windows end at the newest stored bar (market time), not the machine clock."""
    row = db.execute('SELECT max(bar_time) AS t FROM md_bars WHERE account_id=%s AND broker_symbol=%s', (str(account_id), symbol)).fetchone()
    return (row['t'] if row and row['t'] else datetime.now(timezone.utc)) + timedelta(minutes=1)


class ResearchIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] = 'H1'
    kind: str
    parameters: dict = Field(default_factory=dict)
    threshold: float = Field(20, ge=1, le=99)
    exit_threshold: float | None = Field(None, ge=0, le=98)
    days: int = Field(180, ge=1, le=3650)
    horizons: list[int] = Field(default_factory=lambda: [1, 2, 5, 10, 20])


@router.get('/signal-library/catalogue')
def signal_catalogue(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return {'items': signal_library.catalogue()}


@router.get('/signal-library/definitions')
def signal_definitions(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j([{**d, 'graph': None if not d.get('graph') else {k: v for k, v in d['graph'].items() if k != 'definition'}}
                             for d in signal_library.definitions(db)])}


@router.post('/signal-library/definitions', status_code=201)
def add_signal_definition(payload: dict, user: Principal = Depends(_risk)):
    return _j(signal_library.save(user.username, parse(signal_library.DefinitionIn, payload)))


@router.put('/signal-library/definitions/{def_id}')
def change_signal_definition(def_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    payload = dict(payload)
    payload.pop('version', None)
    return _j(signal_library.save(user.username, parse(signal_library.DefinitionIn, payload), def_id))


@router.delete('/signal-library/definitions/{def_id}', status_code=204)
def remove_signal_definition(def_id: UUID, reason: str = Query(..., min_length=5, max_length=500), user: Principal = Depends(_risk)):
    signal_library.delete(user.username, def_id, reason)
    return Response(status_code=204)


@router.get('/signal-library/board')
def signal_board(response: Response, timeframe: Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] = 'H1', _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(signal_library.board(db, timeframe))


@router.get('/signal-library/explain')
def signal_explain(response: Response, account_id: UUID, symbol: str = Query(..., min_length=1, max_length=64),
                   timeframe: Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] = 'H1', _: str = Depends(require_operator)):
    """Every active signal of one instrument computed now from its stored bars, with the equation filled in and the last 60 scores."""
    _no_store(response)
    with store.transaction('read') as db:
        end = _last_bar_time(db, account_id, symbol)
        start = end - timedelta(minutes=_TF_MIN[timeframe] * 600)
        bars, source = backtest.load_bars(db, account_id, symbol, timeframe, start, end)
        defs = [{**d, 'in_library': True} for d in signal_library.definitions(db, active_only=True)]
        # 1.43.1: formulas proven on this instrument × timeframe are shown even when they are not in the library, as
        # research measured them (registry defaults, research's entry threshold).
        have = {d['kind'] for d in defs}
        cfg = truth_mod.settings(db)
        for c in db.execute("SELECT kind, status FROM truth_cells WHERE account_id=%s AND broker_symbol=%s AND timeframe=%s "
                            "AND status IN ('PRODUCTION','VALIDATED') ORDER BY t_stat DESC NULLS LAST", (str(account_id), symbol, timeframe)).fetchall():
            if c['kind'] in have:
                continue
            e = strategy_lib.get(c['kind'])
            defs.append({'code': c['kind'], 'name': e.get('label') or c['kind'], 'kind': c['kind'], 'family': e.get('family'), 'parameters': {},
                         'threshold': float(cfg['threshold']), 'graph': None, 'equation': None, 'in_library': False})
    out = []
    for d in defs:
        params = signal_library.params_of(d['kind'], d['parameters'])
        series = signal_library.score_series(d, bars, timeframe) if bars else []
        last = series[-1] if series else None
        score, inputs = (last if last else (None, None))
        g = d.get('graph')
        out.append({'code': d['code'], 'name': d['name'], 'kind': d['kind'], 'family': d.get('family'), 'parameters': params, 'threshold': d['threshold'],
                    'graph': None if not g else {'code': g['code'], 'version': g['version'], 'hash': g['hash']},
                    'equation': d.get('equation'), 'score': None if score is None else round(score, 1),
                    'direction': signal_library.direction(score, float(d['threshold'])), 'inputs': inputs,
                    'worked': signal_library.worked(d['kind'], params, score, inputs),
                    'recent': [None if x is None else round(x[0], 1) for x in series[-60:]],
                    'history': [None if x is None else round(x[0], 1) for x in series[-200:]], 'in_library': d['in_library']})
    return _j({'symbol': symbol, 'timeframe': timeframe, 'bars': len(bars), 'bar_source': source,
               'last_bar': bars[-1]['bar_time'] if bars else None, 'last_close': bars[-1]['close'] if bars else None, 'items': out,
               'closes': [{'t': b['bar_time'], 'close': b['close']} for b in bars[-200:]],
               'consensus': signal_library.consensus([x['score'] for x in out if x['in_library']])})   # 1.43.1: proven extras shown, not counted


class BlendPreviewIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] = 'H1'
    components: list[dict] = Field(min_length=1, max_length=12)
    entry: float = 40
    exit: float = 10


@router.post('/signal-library/blend-preview')
def blend_preview(payload: dict, _: str = Depends(require_operator)):
    """A SIGNAL_BLEND recipe on the newest bars of one instrument: each component's score with its working, the
    combined score and what the rule would do — the strategy's arithmetic, shown before it is saved."""
    data = parse(BlendPreviewIn, payload)
    blend = parse(algorithms.SignalBlend, {'timeframe': data.timeframe, 'components': data.components, 'entry': data.entry, 'exit': data.exit})
    with store.transaction('read') as db:
        end = _last_bar_time(db, data.account_id, data.symbol)
        bars, source = backtest.load_bars(db, data.account_id, data.symbol, data.timeframe, end - timedelta(minutes=_TF_MIN[data.timeframe] * 600), end)
    parts, total_w = [], sum(abs(c.weight) for c in blend.components)
    for c in blend.components:
        p = signal_library.params_of(c.kind, c.parameters)
        series = signal_library.compute(c.kind, p, bars) if bars else []
        score, inputs = series[-1] if series and series[-1] else (None, None)
        parts.append({'kind': c.kind, 'weight': c.weight, 'parameters': p, 'equation': signal_library.LIBRARY[c.kind]['equation'],
                      'score': None if score is None else round(score, 1), 'worked': signal_library.worked(c.kind, p, score, inputs)})
    ready = bool(parts) and all(x['score'] is not None for x in parts) and total_w > 0
    combined = round(sum(x['weight'] * x['score'] for x in parts) / total_w, 1) if ready else None
    side = None if combined is None else 'LONG' if combined >= blend.entry else 'SHORT' if combined <= -blend.entry else 'FLAT or hold (inside ±entry)'
    worked = (' + '.join(f"{x['weight']:g} × {x['score']:+.1f}" for x in parts) + f' ÷ {total_w:g} = {combined:+.1f}') if ready else 'warming up: not enough bars yet'
    return _j({'symbol': data.symbol, 'timeframe': data.timeframe, 'bars': len(bars), 'bar_source': source, 'last_bar': bars[-1]['bar_time'] if bars else None,
               'components': parts, 'combined': combined, 'worked': worked, 'side': side, 'entry': blend.entry, 'exit': blend.exit,
               'equation': algorithms.EQUATIONS['SIGNAL_BLEND'][0]})


TF = Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1']


@router.get('/signal-library/overview')
def signal_overview(response: Response, timeframe: TF = 'H1', _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(signal_library.overview(db, timeframe))


@router.get('/signal-library/instrument')
def signal_instrument(response: Response, account_id: UUID, symbol: str = Query(..., min_length=1, max_length=64), _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(signal_library.instrument_matrix(db, account_id, symbol))


@router.get('/signal-library/events')
def signal_events(response: Response, limit: int = Query(200, ge=1, le=2000), timeframe: TF | None = None, code: str | None = Query(None, max_length=40),
                  symbol: str | None = Query(None, max_length=64), _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(signal_library.events(db, limit, timeframe, code, symbol))}


@router.get('/signal-library/correlation')
def signal_correlation(response: Response, account_id: UUID, symbol: str = Query(..., min_length=1, max_length=64), timeframe: TF = 'H1',
                       _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        end = _last_bar_time(db, account_id, symbol)
        bars, source = backtest.load_bars(db, account_id, symbol, timeframe, end - timedelta(minutes=_TF_MIN[timeframe] * 1000), end)
        defs = signal_library.definitions(db, active_only=True)
    return _j({**signal_library.correlation(defs, bars), 'symbol': symbol, 'timeframe': timeframe, 'bar_source': source})


class ResearchAllIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: TF = 'H1'
    days: int = Field(180, ge=1, le=3650)
    horizons: list[int] = Field(default_factory=lambda: [1, 2, 5, 10, 20])


@router.post('/signal-library/research-all')
def signal_research_all(payload: dict, _: str = Depends(require_operator)):
    data = parse(ResearchAllIn, payload)
    hz = sorted({h for h in data.horizons if 1 <= h <= 500})[:8] or [1, 5, 20]
    with store.transaction('read') as db:
        end = _last_bar_time(db, data.account_id, data.symbol)
        bars, source = backtest.load_bars(db, data.account_id, data.symbol, data.timeframe, end - timedelta(days=data.days), end)
        defs = signal_library.definitions(db, active_only=True)
    if len(bars) < 60:
        raise HTTPException(409, f'Only {len(bars)} complete {data.timeframe} bars stored for {data.symbol} in that window — collect more or widen the days.')
    items = signal_library.research_all(defs, bars, hz)
    tested = len(items) * len(hz)
    return _j({'symbol': data.symbol, 'timeframe': data.timeframe, 'bars': len(bars), 'bar_source': source, 'horizons': hz, 'items': items,
               # Many signals × horizons tested on the same bars: some look good by luck. |t| ≥ 2 happens by chance about 1 time in 20.
               'multiple_testing': {'tests': tested, 'expected_by_chance': round(tested * 0.05, 1),
                                    'note': f'{tested} signal × horizon tests on the same bars: about {round(tested * 0.05, 1)} would show |t| ≥ 2 by chance alone. '
                                            'Trust a signal that is PREDICTIVE (it held out of sample) on more than one instrument.'}})


@router.post('/signal-library/research')
def signal_research(payload: dict, _: str = Depends(require_operator)):
    data = parse(ResearchIn, payload)
    if data.kind not in signal_library.LIBRARY:
        raise HTTPException(422, f'Unknown signal kind {data.kind}.')
    st, missing = strategy_lib.status(strategy_lib.get(data.kind))
    if st != 'READY':
        raise HTTPException(422, f"{data.kind} needs data the platform does not collect yet ({', '.join(missing)}): there is nothing to research.")
    hz = sorted({h for h in data.horizons if 1 <= h <= 500})[:8] or [1, 5, 20]
    with store.transaction('read') as db:
        end = _last_bar_time(db, data.account_id, data.symbol)
        bars, source = backtest.load_bars(db, data.account_id, data.symbol, data.timeframe, end - timedelta(days=data.days), end)
    if len(bars) < 60:
        raise HTTPException(409, f'Only {len(bars)} complete {data.timeframe} bars stored for {data.symbol} in that window — collect more or widen the days.')
    out = signal_library.research(data.kind, data.parameters, bars, hz, data.threshold, None,
                                  data.exit_threshold if data.exit_threshold is not None and data.exit_threshold < data.threshold else None)
    out.update(symbol=data.symbol, timeframe=data.timeframe, bar_source=source)
    return _j(out)


@router.get('/strategies/monitor')
def strategy_monitor(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(strategy_health.monitor(db))


# ----- Stage 4 → Stage 7: the execution handoff -----

@router.get('/execution/flow')
def execution_flow(response: Response, outcome: str | None = Query(None, max_length=120, pattern=r'^[A-Z_,]+$'), limit: int = Query(200, ge=1, le=2000),
                   deployment_id: UUID | None = None, intent_id: UUID | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(handoff.flow(db, outcome, limit, deployment_id, intent_id)),
                'summary': _j(handoff.summary(db)) if deployment_id is None and intent_id is None else {}}


@router.post('/execution/decisions/{intent_id}/execute')
def execute_decision(intent_id: UUID, payload: dict, user: Principal = Depends(_ops_or_risk)):
    return _j(handoff.execute(user.username, intent_id, parse(handoff.ExecuteIn, payload or {})))


# ---------- execution algorithms (DEC-94) ----------

@router.get('/execution/algos')
def algo_orders(response: Response, active: bool = False, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j({'items': algos.parents(db, active=active), 'algos': algos.ALGOS})


@router.get('/execution/algos/{parent_id}')
def algo_order(parent_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(algos.detail(db, parent_id))


@router.post('/execution/algos', status_code=201)
def place_algo_order(payload: dict, user: Principal = Depends(_ops_or_risk)):
    return _j(algos.ticket(user.username, parse(algos.ParentIn, payload)))


class AlgoAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


@router.post('/execution/algos/{parent_id}/{action}')
def control_algo_order(parent_id: UUID, action: Literal['pause', 'resume', 'cancel'], payload: dict, user: Principal = Depends(_ops_or_risk)):
    return _j(algos.control(user.username, parent_id, action, parse(AlgoAction, payload).reason))


@router.post('/execution/algos-tick')
def tick_algo_orders(user: Principal = Depends(_ops_or_risk)):
    """Look at every working algorithm now (the execution loop does this every 2 s; the runtime every cycle)."""
    return algos.tick()


@router.post('/execution/decisions/{intent_id}/decline')
def decline_decision(intent_id: UUID, payload: dict, user: Principal = Depends(_ops_or_risk)):
    return _j(handoff.decline(user.username, intent_id, parse(ReasonIn, payload).reason))


@router.get('/execution/policies')
def execution_policies(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(handoff.policies(db))}


@router.put('/execution/policies/{deployment_id}')
def put_execution_policy(deployment_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(handoff.set_policy(user.username, deployment_id, parse(handoff.PolicyIn, payload)))


@router.post('/backtests', status_code=201)
def new_backtest(payload: dict, user: Principal = Depends(_ops_or_risk)):
    return _j(backtest.run(user.username, parse(backtest.BacktestIn, payload)))


@router.get('/backtests')
def backtests(response: Response, strategy_version_id: UUID | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(backtest.listing(db, strategy_version_id=strategy_version_id))}


class PilotIn(BaseModel):
    """S-4.3: a LIVE pilot — each order capped, and the deployment paused when its loss since now passes the cap."""
    model_config = ConfigDict(extra='forbid')
    max_quantity: Decimal | None = Field(None, gt=0, max_digits=38, decimal_places=12)
    max_loss: Decimal | None = Field(None, gt=0, max_digits=38, decimal_places=2)
    reason: str = Field(min_length=5, max_length=500)


@router.put('/deployments/{deployment_id}/pilot')
def deployment_pilot(deployment_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    data = parse(PilotIn, payload)
    with store.transaction('update') as db:
        before = db.execute('SELECT * FROM cfg_deployments WHERE id=%s FOR UPDATE', (str(deployment_id),)).fetchone()
        if not before:
            raise HTTPException(404, 'Deployment not found.')
        pilot = None if data.max_quantity is None and data.max_loss is None else {
            'max_quantity': str(data.max_quantity) if data.max_quantity is not None else None,
            'max_loss': str(data.max_loss) if data.max_loss is not None else None,
            'started_at': datetime.now(timezone.utc).isoformat(), 'set_by': user.username,
            # the realised result so far: the pilot's loss is measured from here (no clock involved)
            'baseline_realised': str(db.execute('SELECT COALESCE(sum(realised_pnl), 0) AS s FROM oms_fills WHERE deployment_id=%s',
                                                (str(deployment_id),)).fetchone()['s'])}
        after = db.execute('UPDATE cfg_deployments SET pilot=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *',
                           (Jsonb(pilot) if pilot else None, str(deployment_id))).fetchone()
        store.audit(db, user.username, 'SET_PILOT' if pilot else 'END_PILOT', 'deployment', deployment_id, store.clean(dict(before)),
                    store.clean(dict(after)), data.reason)
    return _j(dict(after))


@router.post('/validations', status_code=201)
def new_validation(payload: dict, user: Principal = Depends(_ops_or_risk)):
    """S-4.8: validate an intelligence (a signal on stored bars, or the options intelligence's labelled forecasts)."""
    from .trading import validation
    return _j(validation.validate(user.username, parse(validation.ValidationIn, payload)))


@router.get('/validations')
def validations(response: Response, _: str = Depends(require_operator)):
    from .trading import validation
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(validation.listing(db))}


@router.get('/intelligence-stages')
def intelligence_stages(response: Response, _: str = Depends(require_operator)):
    from .trading import validation
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(validation.stages(db)), 'thresholds': validation.thresholds(db)}


@router.put('/intelligence-stages')
def set_intelligence_stage(payload: dict, user: Principal = Depends(_risk)):
    """Promote (only as far as a validation supports) or demote an intelligence, with a reason."""
    from .trading import validation
    return _j(validation.set_stage(user.username, parse(validation.StageIn, payload)))


@router.get('/risk/factors')
def risk_factors(response: Response, mode: Literal['BROKER', 'PAPER'] = 'BROKER', _: str = Depends(require_operator)):
    """S-5.2: exposure per risk factor across every account (firm currency), and the EWMA correlation of what is held."""
    from .trading import factors
    _no_store(response)
    with store.transaction('read') as db:
        return _j({**factors.exposures(db, mode), 'correlation': factors.correlation(db, mode)})


@router.get('/risk/options')
def risk_options(response: Response, mode: Literal['BROKER', 'PAPER'] = 'BROKER', _: str = Depends(require_operator)):
    """S-5.3: option greeks and a spot × volatility grid per underlying."""
    from .trading import factors
    _no_store(response)
    with store.transaction('read') as db:
        return _j(factors.option_book(db, mode))


@router.get('/backtests/compare')
def backtests_compare(ids: str, response: Response, _: str = Depends(require_operator)):
    """S-4.2: up to 6 runs side by side."""
    _no_store(response)
    try:
        wanted = [UUID(x) for x in ids.split(',') if x.strip()][:6]
    except ValueError:
        raise HTTPException(422, 'ids: comma-separated run ids.') from None
    with store.transaction('read') as db:
        items = backtest.compare(db, wanted)
        raw = [backtest.detail(db, UUID(i['id'])) for i in items]
        return {'items': _j(items), 'differences': _j(backtest.differences(items, raw))}   # 1.26.0 (CR-32)


@router.get('/backtests/{run_id}')
def backtest_detail(run_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(backtest.detail(db, run_id))


@router.get('/sources')
def sources(response: Response, _: str = Depends(require_operator)):
    """Collected (account, symbol) pairs a backtest can run on, with how many bars exist per timeframe."""
    _no_store(response)
    with store.transaction('read') as db:
        rows = db.execute("""SELECT p.account_id, a.code AS account_code, p.broker_symbol, i.symbol AS instrument,
                                    (SELECT min(bar_time) FROM md_bars b WHERE b.account_id=p.account_id AND b.broker_symbol=p.broker_symbol) AS first_bar,
                                    (SELECT max(bar_time) FROM md_bars b WHERE b.account_id=p.account_id AND b.broker_symbol=p.broker_symbol) AS last_bar
                             FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id LEFT JOIN cfg_instruments i ON i.id=p.instrument_id
                             WHERE p.status <> 'ARCHIVED' ORDER BY a.code, p.broker_symbol""").fetchall()
    return {'items': _j([dict(r) for r in rows])}


@router.get('/performance')
def performance(response: Response, days: int = Query(3650, ge=1, le=3650), _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(portfolio.performance(db, datetime.now(timezone.utc) - timedelta(days=days)))}


@router.get('/performance/returns/{account_id}')
def performance_returns(account_id: UUID, response: Response, days: int = Query(365, ge=1, le=3650), _: str = Depends(require_operator)):
    """S-7.2: the account's time-weighted return; deposits and withdrawals are flows, not performance."""
    _no_store(response)
    with store.transaction('read') as db:
        return _j(portfolio.returns(db, account_id, datetime.now(timezone.utc) - timedelta(days=days)))


# ----- Workspace chart (0.70.0): bars, studies and trading events of one instrument -----

class ChartStudy(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(min_length=1, max_length=40)
    kind: str = Field(min_length=1, max_length=40)
    params: dict[str, float] = Field(default_factory=dict)
    second: str | None = Field(None, max_length=64)   # a linked symbol of the same account (pairs, benchmark, VIX)
    third: str | None = Field(None, max_length=64)


@router.get('/chart/data')
def chart_data(response: Response, account_id: UUID, symbol: str = Query(min_length=1, max_length=64),
               timeframe: str = Query('H1', pattern='^(M1|M5|M15|M30|H1|H4|D1)$'), count: int = Query(1000, ge=50, le=5000),
               studies: str = Query('[]', max_length=8000), all_accounts: bool = True, deployments: str = Query('', max_length=4000),
               simulate: str = Query('', max_length=800), _: str = Depends(require_operator)):
    import json
    from .trading import chart
    _no_store(response)
    try:
        specs = [ChartStudy.model_validate(x).model_dump() for x in json.loads(studies)]
        deps = [UUID(x) for x in deployments.split(',') if x]
        sims = [UUID(x) for x in simulate.split(',') if x]
    except (ValueError, TypeError) as e:
        raise HTTPException(422, f'Invalid chart request: {e}') from None
    with store.transaction('read') as db:
        return _j(chart.data(db, account_id, symbol, timeframe, count, specs, all_accounts, deps, sims))


# ----- Stage 3: signals -----

@router.get('/signals')
def signal_list(response: Response, state: str | None = Query(None, max_length=20), deployment_id: UUID | None = None,
                limit: int = Query(300, ge=1, le=2000), _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(signals.listing(db, state, deployment_id, limit))}


@router.get('/signals/quality')
def signal_quality(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(signals.quality(db))}


@router.get('/signals/{signal_id}')
def signal_detail(signal_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(signals.history(db, signal_id))


@router.post('/signals', status_code=201)
def manual_signal(payload: dict, user: Principal = Depends(_ops)):
    return _j(signals.manual(user.username, parse(signals.ManualIn, payload)))


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


@router.post('/signals/{signal_id}/cancel')
def cancel_signal(signal_id: UUID, payload: dict, user: Principal = Depends(_ops_or_risk)):
    return _j(signals.cancel(user.username, signal_id, parse(ReasonIn, payload).reason))


@router.get('/intents')
def intents(response: Response, limit: int = Query(200, ge=1, le=2000), _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        rows = db.execute("""SELECT t.*, s.code AS strategy_code, i.symbol, a.code AS account_code FROM tr_intents t
                             LEFT JOIN cfg_deployments d ON d.id=t.deployment_id LEFT JOIN cfg_strategies s ON s.id=d.strategy_id
                             JOIN cfg_instruments i ON i.id=t.instrument_id JOIN cfg_accounts a ON a.id=t.account_id ORDER BY t.created_at DESC LIMIT %s""",
                          (limit,)).fetchall()
        return {'items': _j([store.clean(r) for r in rows])}


# ----- Stage 5: risk -----

@router.get('/risk/limits')
def limit_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(risk.limits(db)), 'kinds': risk.KINDS, 'units': risk.UNITS}


@router.post('/risk/limits', status_code=201)
def add_limit(payload: dict, user: Principal = Depends(_risk)):
    return _j(risk.save_limit(user.username, parse(risk.LimitIn, payload)))


@router.put('/risk/limits/{limit_id}')
def change_limit(limit_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    version = int(payload.pop('version', 0) or 0)
    return _j(risk.save_limit(user.username, parse(risk.LimitIn, payload), limit_id, version))


@router.delete('/risk/limits/{limit_id}', status_code=204)
def remove_limit(limit_id: UUID, reason: str = Query(min_length=5, max_length=500), user: Principal = Depends(_risk)):
    pending = risk.delete_limit(user.username, limit_id, reason)
    if pending:   # a LIVE limit: removed only when a second Risk approver approves
        return JSONResponse(jsonable_encoder(_j(pending)), status_code=202, headers={'Cache-Control': 'no-store'})
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})


@router.get('/risk/kill-switches')
def kills(response: Response, history: bool = False, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        rows = risk.kill_switches(db, history)
        names = _target_names(db)
    return {'items': _j([{**r, 'target_name': names.get(str(r['target_id']), 'Firm' if r['scope'] == 'FIRM' else '?')} for r in rows])}


def _target_names(db) -> dict:
    out = {str(r['id']): r['n'] for r in db.execute('SELECT id, code AS n FROM cfg_accounts UNION ALL SELECT id, code FROM cfg_strategies '
                                                    'UNION ALL SELECT id, symbol FROM cfg_instruments').fetchall()}
    for r in db.execute('SELECT d.id, s.code || \' · \' || i.symbol || \' · \' || a.code AS n FROM cfg_deployments d JOIN cfg_strategies s ON s.id=d.strategy_id '
                        'JOIN cfg_instruments i ON i.id=d.instrument_id JOIN cfg_accounts a ON a.id=d.account_id').fetchall():
        out[str(r['id'])] = r['n']
    return out


@router.post('/risk/kill-switches', status_code=201)
def engage(payload: dict, user: Principal = Depends(_ops_or_risk)):
    return _j(risk.engage(user.username, parse(risk.KillIn, payload)))


@router.post('/risk/kill-switches/{switch_id}/release')
def release(switch_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(risk.release(user.username, switch_id, parse(ReasonIn, payload).reason))


@router.get('/risk/decisions')
def decision_list(response: Response, approved: bool | None = None, limit: int = Query(200, ge=1, le=2000),
                  account_id: UUID | None = None, order_id: UUID | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(risk.decisions(db, limit, approved, account_id=account_id, order_id=order_id))}


@router.get('/risk/exposure')
def exposure(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        exp = portfolio.exposure(db)
        accts = [{**portfolio.equity(db, a['account_id']), 'day_pnl': portfolio.day_pnl(db, a['account_id']), **a} for a in exp['accounts']]
        return _j({'instruments': exp['instruments'], 'accounts': accts})


@router.get('/assigned-books')
def assigned_books(response: Response, account_id: UUID | None = None,
                   user: Principal = Depends(session_user)):
    """A read-only view of grants, with no global totals, routing details or other books."""
    _no_store(response)
    grants = scoped_accounts(user, account_id)
    if grants is None:
        raise HTTPException(422, 'Choose an account, or open the portfolio workbench.')
    with store.transaction('read') as db:
        accounts = db.execute("""
            SELECT id, code, base_currency FROM cfg_accounts WHERE id = ANY(%s) ORDER BY code
        """, (grants,)).fetchall()
        positions, orders, fills = [], [], []
        if account_id is not None and not accounts:
            raise HTTPException(404, 'Account not found.')
        if account_id is not None:
            positions = db.execute("""
                SELECT p.id, i.symbol, p.mode, p.quantity, p.avg_price
                FROM pf_positions p JOIN cfg_instruments i ON i.id=p.instrument_id
                WHERE p.account_id=%s AND p.quantity<>0 ORDER BY i.symbol, p.id
            """, (account_id,)).fetchall()
            orders = db.execute("""
                SELECT o.id, i.symbol, o.mode, o.side, o.quantity, o.state, o.created_at
                FROM oms_orders o JOIN cfg_instruments i ON i.id=o.instrument_id
                WHERE o.account_id=%s ORDER BY o.created_at DESC, o.id LIMIT 100
            """, (account_id,)).fetchall()
            fills = db.execute("""
                SELECT f.id, f.order_id, i.symbol, f.mode, f.side, f.quantity, f.price, f.at
                FROM oms_fills f JOIN cfg_instruments i ON i.id=f.instrument_id
                WHERE f.account_id=%s ORDER BY f.at DESC, f.id LIMIT 100
            """, (account_id,)).fetchall()
        return _j({'accounts': accounts, 'positions': positions, 'orders': orders, 'fills': fills})


# ----- Stage 7: orders -----

@router.get('/orders')
def order_list(response: Response, state: str | None = Query(None, max_length=20), open_only: bool = False, account_id: UUID | None = None,
               limit: int = Query(300, ge=1, le=2000), _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(oms.orders(db, state, account_id, limit, open_only))}


@router.get('/orders/{order_id}')
def order_detail(order_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(oms.order_detail(db, order_id))


@router.post('/orders', status_code=201)
def order_ticket(payload: dict, user: Principal = Depends(_ops)):
    return _j(oms.ticket(user.username, parse(oms.TicketIn, payload)))


@router.post('/orders/{order_id}/cancel')
def cancel_order(order_id: UUID, payload: dict, user: Principal = Depends(_ops_or_risk)):
    return _j(oms.cancel(user.username, order_id, parse(ReasonIn, payload).reason))


@router.post('/orders/{order_id}/modify')
def modify_order(order_id: UUID, payload: dict, user: Principal = Depends(_ops_or_risk)):
    """Amend a working order: limit / stop price, stop-loss / take-profit, a smaller paper quantity."""
    return _j(oms.modify(user.username, order_id, parse(oms.ModifyIn, payload)))


@router.post('/orders/{order_id}/resolve')
def resolve_order(order_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(oms.resolve(user.username, order_id, parse(oms.ResolveIn, payload)))


class HolidayIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    market: str = Field(pattern=r'^[A-Z0-9_]{2,20}$')
    day: date
    name: str = Field(min_length=2, max_length=120)
    source: str = Field(min_length=2, max_length=300)
    reason: str = Field(min_length=5, max_length=500)


class CorporateActionIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    instrument_id: UUID
    kind: Literal['SPLIT', 'BONUS', 'DIVIDEND', 'CONSOLIDATION']
    ex_date: date
    ratio_new: Decimal | None = Field(default=None, gt=0, max_digits=38, decimal_places=12)
    ratio_old: Decimal | None = Field(default=None, gt=0, max_digits=38, decimal_places=12)
    cash_amount: Decimal | None = Field(default=None, ge=0, max_digits=38, decimal_places=12)
    currency: str | None = Field(default=None, pattern=r'^[A-Z0-9]{2,10}$')
    source: str = Field(min_length=2, max_length=300)
    reason: str = Field(min_length=5, max_length=500)


class FeeScheduleIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=2, max_length=120)
    connection_id: UUID | None = None
    asset_class: str | None = Field(default=None, max_length=20)
    instrument_id: UUID | None = None
    valid_from: date
    valid_to: date | None = None
    currency: str = Field(pattern=r'^[A-Z0-9]{2,10}$')
    commission_per_lot: Decimal = Field(Decimal(0), ge=0, max_digits=38, decimal_places=12)
    commission_bps: Decimal = Field(Decimal(0), ge=0, max_digits=38, decimal_places=12)
    min_commission: Decimal = Field(Decimal(0), ge=0, max_digits=38, decimal_places=12)
    exchange_fee_bps: Decimal = Field(Decimal(0), ge=0, max_digits=38, decimal_places=12)
    regulatory_fee_bps: Decimal = Field(Decimal(0), ge=0, max_digits=38, decimal_places=12)
    stamp_bps_buy: Decimal = Field(Decimal(0), ge=0, max_digits=38, decimal_places=12)
    tax_on_charges_pct: Decimal = Field(Decimal(0), ge=0, le=100, max_digits=38, decimal_places=12)
    spread_markup_ticks: Decimal = Field(Decimal(0), ge=0, max_digits=38, decimal_places=12)
    swap_long_per_lot: Decimal = Field(Decimal(0), max_digits=38, decimal_places=12)
    swap_short_per_lot: Decimal = Field(Decimal(0), max_digits=38, decimal_places=12)
    triple_swap_weekday: int | None = Field(default=None, ge=1, le=7)
    funding_bps_8h: Decimal = Field(Decimal(0), max_digits=38, decimal_places=12)
    borrow_bps_day: Decimal = Field(Decimal(0), ge=0, max_digits=38, decimal_places=12)
    note: str = Field('', max_length=500)
    reason: str = Field(min_length=5, max_length=500)


@router.get('/reference/markets')
def reference_markets(_: str = Depends(require_operator)):
    from .trading import reference
    return {'items': reference.markets()}


@router.get('/reference/holidays')
def reference_holidays(market: str | None = Query(None, max_length=20), _: str = Depends(require_operator)):
    with store.transaction('read') as db:
        rows = db.execute('SELECT * FROM ref_holidays WHERE (%s::text IS NULL OR market=%s) ORDER BY day DESC LIMIT 2000', (market, market)).fetchall()
    return _j({'items': [dict(r) for r in rows]})


@router.post('/reference/holidays', status_code=201)
def add_holiday(payload: dict, user: Principal = Depends(_risk)):
    """A closed day for a market (S-3.1): orders on it are refused as MARKET_CLOSED; audited."""
    data = parse(HolidayIn, payload)
    with store.transaction('write') as db:
        row = db.execute('INSERT INTO ref_holidays(market, day, name, source, recorded_by) VALUES (%s,%s,%s,%s,%s) '
                         'ON CONFLICT (market, day) DO UPDATE SET name=EXCLUDED.name, source=EXCLUDED.source, recorded_by=EXCLUDED.recorded_by, recorded_at=now() '
                         'RETURNING *', (data.market, data.day, data.name, data.source, user.username)).fetchone()
        store.audit(db, user.username, 'RECORD_HOLIDAY', 'reference', f'{data.market}:{data.day}', None, store.clean(dict(row)), data.reason)
    return _j(dict(row))


@router.get('/reference/corporate-actions')
def corporate_actions(instrument_id: UUID | None = None, _: str = Depends(require_operator)):
    with store.transaction('read') as db:
        rows = db.execute('SELECT c.*, i.symbol FROM ref_corporate_actions c JOIN cfg_instruments i ON i.id=c.instrument_id '
                          'WHERE (%s::uuid IS NULL OR c.instrument_id=%s) ORDER BY ex_date DESC LIMIT 2000',
                          (str(instrument_id) if instrument_id else None, str(instrument_id) if instrument_id else None)).fetchall()
    return _j({'items': [dict(r) for r in rows]})


@router.post('/reference/corporate-actions', status_code=201)
def add_corporate_action(payload: dict, user: Principal = Depends(_risk)):
    data = parse(CorporateActionIn, payload)
    if data.kind == 'DIVIDEND' and data.cash_amount is None:
        raise HTTPException(422, 'A dividend needs its cash amount.')
    if data.kind != 'DIVIDEND' and (data.ratio_new is None or data.ratio_old is None):
        raise HTTPException(422, 'A split, bonus or consolidation needs its ratio (new for old).')
    with store.transaction('write') as db:
        row = db.execute('INSERT INTO ref_corporate_actions(id, instrument_id, kind, ex_date, ratio_new, ratio_old, cash_amount, currency, source, recorded_by) '
                         'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',
                         (uuid4(), str(data.instrument_id), data.kind, data.ex_date, data.ratio_new, data.ratio_old, data.cash_amount, data.currency,
                          data.source, user.username)).fetchone()
        store.audit(db, user.username, 'RECORD_CORPORATE_ACTION', 'reference', row['id'], None, store.clean(dict(row)), data.reason)
    return _j(dict(row))


@router.get('/reference/fee-schedules')
def fee_schedules(_: str = Depends(require_operator)):
    with store.transaction('read') as db:
        rows = db.execute('SELECT * FROM ref_fee_schedules ORDER BY valid_from DESC, name LIMIT 2000').fetchall()
    return _j({'items': [dict(r) for r in rows]})


@router.post('/reference/fee-schedules', status_code=201)
def add_fee_schedule(payload: dict, user: Principal = Depends(_risk)):
    """A versioned cost schedule (S-3.2). A schedule is never edited: a new one with a later valid_from replaces it."""
    data = parse(FeeScheduleIn, payload)
    if not (data.connection_id or data.asset_class or data.instrument_id):
        raise HTTPException(422, 'Say what the schedule applies to: a connection, an asset class or an instrument.')
    if data.valid_to and data.valid_to < data.valid_from:
        raise HTTPException(422, 'Valid to cannot be before valid from.')
    fields = data.model_dump(exclude={'reason'})
    with store.transaction('write') as db:
        cols = ['id', *fields.keys(), 'created_by']
        vals = [uuid4(), *[str(v) if isinstance(v, UUID) else v for v in fields.values()], user.username]
        row = db.execute(f"INSERT INTO ref_fee_schedules({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING *", vals).fetchone()
        store.audit(db, user.username, 'CREATE_FEE_SCHEDULE', 'reference', row['id'], None, store.clean(dict(row)), data.reason)
    return _j(dict(row))


@router.get('/reference/instruments/{instrument_id}/versions')
def instrument_versions(instrument_id: UUID, _: str = Depends(require_operator)):
    from .trading import reference
    with store.transaction('read') as db:
        return _j({'items': reference.instrument_versions(db, instrument_id)})


@router.get('/adapters')
def adapter_capabilities(_: str = Depends(require_operator)):
    """What each broker adapter declares it supports (S-1.1): the provider capability matrix."""
    from .trading import adapters
    return {'items': [a.capabilities().model_dump() for a in adapters.ALL]}


@router.post('/orders/{order_id}/resolve-replace')
def resolve_replace(order_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    """An amendment left REPLACE_PENDING: a Risk approver states whether the broker holds the new terms (after checking)."""
    return _j(oms.resolve_replace(user.username, order_id, parse(oms.ResolveReplaceIn, payload)))


@router.get('/fills')
def fills(response: Response, limit: int = Query(300, ge=1, le=2000), position_id: UUID | None = None,
          _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        scope = '' if position_id is None else """ WHERE EXISTS (
            SELECT 1 FROM pf_positions p WHERE p.id=%s AND p.account_id=f.account_id
            AND p.instrument_id=f.instrument_id AND p.mode=f.mode
            AND p.deployment_id IS NOT DISTINCT FROM f.deployment_id)"""
        args = (limit,) if position_id is None else (position_id, limit)
        rows = db.execute("""SELECT f.*, a.code AS account_code, i.symbol, s.code AS strategy_code FROM oms_fills f JOIN cfg_accounts a ON a.id=f.account_id
                             JOIN cfg_instruments i ON i.id=f.instrument_id LEFT JOIN cfg_deployments d ON d.id=f.deployment_id
                             LEFT JOIN cfg_strategies s ON s.id=d.strategy_id"""
                          + scope + ' ORDER BY f.at DESC, f.id DESC LIMIT %s', args).fetchall()
        return {'items': _j([store.clean(r) for r in rows])}


# ----- Stage 6: portfolio -----

@router.get('/portfolio/positions')
def positions(response: Response, include_closed: bool = False, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(portfolio.positions(db, None, not include_closed))}


@router.get('/portfolio/legs')
def position_legs(response: Response, account_id: UUID | None = None, include_closed: bool = False, _: str = Depends(require_operator)):
    """1.48.0 (EX-04): what is left of each entry of a position, with its own stop and target and the fills that closed it."""
    _no_store(response)
    from .trading import legs
    with store.transaction('read') as db:
        return {'items': _j(legs.listing(db, account_id, not include_closed))}


@router.get('/portfolio/accounts')
def accounts(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        ids = [r['id'] for r in db.execute("SELECT DISTINCT a.id FROM cfg_accounts a LEFT JOIN cfg_deployments d ON d.account_id=a.id "
                                           "LEFT JOIN pf_positions p ON p.account_id=a.id WHERE d.id IS NOT NULL OR p.id IS NOT NULL").fetchall()]
        codes = {str(r['id']): r['code'] for r in db.execute('SELECT id, code FROM cfg_accounts').fetchall()}
        paper_ids = {str(r['account_id']) for r in db.execute('SELECT account_id FROM pf_paper_accounts').fetchall()}
        out = [{**portfolio.equity(db, a), 'account_code': codes.get(str(a)), 'day_pnl': portfolio.day_pnl(db, a), 'paper': str(a) in paper_ids,
                'capital_set': bool(db.execute('SELECT 1 FROM pf_accounts WHERE account_id=%s AND version > 0', (str(a),)).fetchone())} for a in ids]
        return {'items': _j(out)}


@router.get('/portfolio/equity/{account_id}')
def equity_curve(account_id: UUID, response: Response, days: int = Query(30, ge=1, le=400), _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        rows = db.execute("SELECT at, equity FROM pf_equity WHERE account_id=%s AND book='ALL' AND at > now() - make_interval(days => %s) ORDER BY at", (account_id, days)).fetchall()
        step = max(1, len(rows) // 500)
        return {'items': _j([dict(r) for r in rows[::step]])}


class CapitalIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    amount: Decimal = Field(gt=0, max_digits=20, decimal_places=2)
    reason: str = Field(min_length=5, max_length=500)
    kind: Literal['RESET', 'DEPOSIT', 'WITHDRAWAL'] = 'RESET'   # 1.26.0 (CR-10)


@router.put('/portfolio/accounts/{account_id}/capital')
def set_capital(account_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    data = parse(CapitalIn, payload)
    return _j(portfolio.set_capital(user.username, account_id, data.amount, data.reason, data.kind))


@router.get('/portfolio/accounts/{account_id}/capital-events')
def capital_events(account_id: UUID, user: Principal = Depends(current_user)):
    """1.26.0 (CR-10): the dated capital history (initial, resets, deposits, withdrawals), newest first."""
    with store.transaction('read') as db:
        scoped_accounts(user, account_id)   # 404 outside the user's account grants
        return _j(portfolio.capital_events(db, account_id))


class FlattenIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    instrument_id: UUID
    mode: Literal['PAPER', 'BROKER'] | None = None
    reason: str = Field(min_length=5, max_length=500)
    key: str = Field(min_length=8, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')


@router.post('/portfolio/flatten')
def flatten(payload: dict, user: Principal = Depends(_ops_or_risk)):
    data = parse(FlattenIn, payload)
    return _j(oms.flatten(user.username, data.account_id, data.instrument_id, data.reason, data.key, data.mode))


# ----- Stage 7: real execution -----

class ReleaseIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


@router.post('/orders/{order_id}/release')
def release_order(order_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    """Four-eyes: a Risk approver other than the person who placed it lets a LIVE order go to the broker."""
    out = oms.release(user.username, order_id, parse(ReleaseIn, payload).reason)
    execution.dispatch_soon()
    return _j(out)


@router.post('/orders/{order_id}/check-broker')
def check_at_broker(order_id: UUID, user: Principal = Depends(_ops_or_risk)):
    """Look the order up at the broker by its tag now (never sends it again)."""
    return _j(execution.broker_order_detail(order_id))


@router.get('/execution/status')
def execution_status(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        st = execution.status(db)
        caps = []
        for r in db.execute("""SELECT a.id, a.code, c.environment, c.platform FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                               WHERE a.status <> 'ARCHIVED' ORDER BY a.code""").fetchall():
            cap = brokers.capability(db, r['id'])
            caps.append({'account_id': str(r['id']), 'account_code': r['code'], 'environment': r['environment'], 'platform': r['platform'], **cap})
        controls = list(store.execution_controls(db).values())
        return _j({**st, 'accounts': caps, 'order_sending': [{'environment': c['environment'], 'enabled': c['trading_enabled']} for c in controls]})


@router.post('/execution/dispatch')
def dispatch_now(user: Principal = Depends(_ops_or_risk)):
    return _j({'dispatch': execution.dispatch(), 'sync': execution.sync()})


# ----- Stage 5: margin, VaR, stress -----

@router.get('/risk/var')
def var_report(response: Response, account_id: UUID | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        ids = [account_id] if account_id else [r['account_id'] for r in db.execute('SELECT DISTINCT account_id FROM pf_positions WHERE quantity <> 0').fetchall()]
        codes = {str(r['id']): r['code'] for r in db.execute('SELECT id, code FROM cfg_accounts').fetchall()}
        out = []
        for a in ids:
            eq = portfolio.equity(db, a)
            v = var.account_var(db, a)
            m = risk.margin(db, a)
            out.append({'account_id': str(a), 'account_code': codes.get(str(a)), 'currency': eq['currency'], 'equity': eq['equity'], **v,
                        'var_pct': (v['var'] / eq['equity'] * 100).quantize(Decimal('0.01')) if v.get('var') is not None and eq['equity'] > 0 else None,
                        'margin': m})
        return {'items': _j(out)}


@router.get('/risk/stress')
def stress_report(response: Response, account_id: UUID | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(var.stress(db, account_id))


@router.get('/risk/scenarios')
def scenario_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(var.scenarios(db))}


@router.post('/risk/scenarios', status_code=201)
def scenario_create(payload: dict, user: Principal = Depends(_risk)):
    return _j(var.save_scenario(user.username, parse(var.ScenarioIn, payload)))


@router.put('/risk/scenarios/{scenario_id}')
def scenario_update(scenario_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(var.save_scenario(user.username, parse(var.ScenarioIn, payload), scenario_id))


@router.delete('/risk/scenarios/{scenario_id}', status_code=204)
def scenario_delete(scenario_id: UUID, reason: str = Query(min_length=5, max_length=500), user: Principal = Depends(_risk)):
    var.delete_scenario(user.username, scenario_id, reason)


# ----- Stage 4: optimisation, drift -----

@router.post('/optimisations', status_code=201)
def optimise_run(payload: dict, user: Principal = Depends(_ops_or_risk)):
    return _j(optimise.run(user.username, parse(optimise.OptimiseIn, payload)))


@router.get('/optimisations')
def optimise_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(optimise.listing(db))}


@router.get('/optimisations/{run_id}')
def optimise_detail(run_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(optimise.detail(db, run_id))


@router.get('/drift')
def drift(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(strategy_health.drift_report(db))}


# ----- Stage 6: attribution, partitions, allocation, copy trading -----

@router.get('/portfolio/attribution')
def attribution(response: Response, by: str = Query('strategy', max_length=20), days: int = Query(30, ge=1, le=3650),
                _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(strategy_health.attribution(db, by, datetime.now(timezone.utc) - timedelta(days=days)))


@router.get('/portfolio/partitions')
def partition_list(response: Response, account_id: UUID | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(partitions.listing(db, account_id))}


@router.post('/portfolio/partitions', status_code=201)
def partition_create(payload: dict, user: Principal = Depends(_risk)):
    return _j(partitions.save(user.username, parse(partitions.PartitionIn, payload)))


@router.put('/portfolio/partitions/{partition_id}')
def partition_update(partition_id: UUID, payload: dict, version: int | None = None, user: Principal = Depends(_risk)):
    return _j(partitions.save(user.username, parse(partitions.PartitionIn, payload), partition_id, version))


@router.delete('/portfolio/partitions/{partition_id}', status_code=204)
def partition_delete(partition_id: UUID, reason: str = Query(min_length=5, max_length=500), user: Principal = Depends(_risk)):
    partitions.delete(user.username, partition_id, reason)


@router.put('/portfolio/deployments/{deployment_id}/allocation')
def deployment_allocation(deployment_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(partitions.assign(user.username, deployment_id, parse(partitions.AssignIn, payload)))


@router.post('/portfolio/allocate')
def allocate(payload: dict, user: Principal = Depends(_risk)):
    return _j(partitions.allocate(user.username, parse(partitions.AllocateIn, payload)))


@router.get('/portfolio/copy-links')
def copy_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(copytrade.links(db))}


@router.post('/portfolio/copy-links', status_code=201)
def copy_create(payload: dict, user: Principal = Depends(_risk)):
    return _j(copytrade.save(user.username, parse(copytrade.LinkIn, payload)))


@router.put('/portfolio/copy-links/{link_id}')
def copy_update(link_id: UUID, payload: dict, version: int | None = None, user: Principal = Depends(_risk)):
    return _j(copytrade.save(user.username, parse(copytrade.LinkIn, payload), link_id, version))


@router.delete('/portfolio/copy-links/{link_id}', status_code=204)
def copy_delete(link_id: UUID, reason: str = Query(min_length=5, max_length=500), user: Principal = Depends(_risk)):
    copytrade.delete(user.username, link_id, reason)


@router.get('/routing/preview')
def routing_preview(response: Response, instrument_id: UUID, side: Literal['BUY', 'SELL'], quantity: Decimal = Query(gt=0),
                    accounts: str = Query(min_length=36, max_length=2000), mode: Literal['PAPER', 'BROKER'] = 'PAPER', _: str = Depends(require_operator)):
    """Every candidate account's price and eligibility for an order (nothing is placed)."""
    _no_store(response)
    from .trading import routing
    with store.transaction('read') as db:
        return {'items': _j(routing.candidates(db, [a for a in accounts.split(',') if a], instrument_id, side, quantity, mode))}


# ----- Stage 8: post-trade -----

@router.get('/posttrade/overview')
def pt_overview(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(posttrade.overview(db))


@router.post('/posttrade/reconcile/{account_id}')
def pt_reconcile(account_id: UUID, broker: bool | None = None, user: Principal = Depends(_ops_or_risk)):
    return _j(posttrade.reconcile(account_id, user.username, broker))


@router.get('/posttrade/cash/{account_id}')
def pt_cash(account_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(posttrade.cash_view(db, account_id))


@router.post('/posttrade/cash-movements', status_code=201)
def pt_cash_movement(payload: dict, user: Principal = Depends(_risk)):
    """Money the broker moved without a deal in its history (S-7.1): explains a CASH_MISMATCH, with a reason."""
    return _j(posttrade.record_cash_movement(user.username, parse(posttrade.CashMovementIn, payload)))


@router.post('/posttrade/cash-anchor/{account_id}')
def pt_cash_anchor(account_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    """Restart the cash check from a balance the owner verified (e.g. a broker statement), with a reason."""
    return _j(posttrade.set_cash_anchor(user.username, account_id, parse(posttrade.CashAnchorIn, payload)))


@router.get('/posttrade/breaks')
def pt_breaks(response: Response, state: str | None = Query('OPEN', max_length=10), account_id: UUID | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(posttrade.breaks(db, state or None, account_id))}


@router.post('/posttrade/breaks/{break_id}')
def pt_break_action(break_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(posttrade.act_on_break(user.username, break_id, parse(posttrade.BreakAction, payload)))


@router.get('/posttrade/runs')
def pt_runs(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(posttrade.runs(db))}


@router.get('/posttrade/broker/{account_id}')
def pt_broker(account_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(posttrade.broker_view(db, account_id))


@router.post('/posttrade/broker/{account_id}/read')
def pt_broker_read(account_id: UUID, user: Principal = Depends(_ops_or_risk)):
    posttrade.fetch_book(account_id, user.username)
    with store.transaction('read') as db:
        return _j(posttrade.broker_view(db, account_id))


def _period(days: int) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    return now - timedelta(days=days), now + timedelta(minutes=1)


@router.get('/posttrade/tca')
def pt_tca(response: Response, by: str = Query('account', max_length=20), days: int = Query(30, ge=1, le=3650),
           mode: Literal['PAPER', 'BROKER'] | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(posttrade.tca(db, by, *_period(days), mode))


@router.get('/posttrade/journal')
def pt_journal(response: Response, days: int = Query(90, ge=1, le=3650), account_id: UUID | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(posttrade.journal(db, *_period(days), account_id))


@router.get('/posttrade/statement/{account_id}')
def pt_statement(account_id: UUID, response: Response, day_from: str = Query(pattern=r'^\d{4}-\d{2}-\d{2}$'),
                 day_to: str = Query(pattern=r'^\d{4}-\d{2}-\d{2}$'), _: str = Depends(require_operator)):
    _no_store(response)
    from datetime import date
    with store.transaction('read') as db:
        return _j(posttrade.statement(db, account_id, date.fromisoformat(day_from), date.fromisoformat(day_to)))


@router.get('/posttrade/events')
def pt_events(response: Response, days: int = Query(7, ge=1, le=3650), account_id: UUID | None = None, state: str | None = Query(None, max_length=20),
              actor: str | None = Query(None, max_length=80), search: str | None = Query(None, max_length=80), limit: int = Query(1000, ge=1, le=20000),
              _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(posttrade.order_events(db, *_period(days), account_id, state, actor, search, limit))}


EXPORTS = ('fills', 'orders', 'trades', 'events', 'breaks', 'tca', 'statement', 'attribution')


@router.get('/posttrade/export/{kind}.csv')
def pt_export(kind: str, response: Response, days: int = Query(30, ge=1, le=3650), account_id: UUID | None = None, by: str = Query('account', max_length=20),
              day_from: str | None = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'), day_to: str | None = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
              mode: Literal['PAPER', 'BROKER'] | None = None, state: str | None = Query(None, max_length=20),
              actor: str | None = Query(None, max_length=80), search: str | None = Query(None, max_length=80),
              _: str = Depends(require_operator)):
    """CSV of a post-trade report (exact decimals, ISO times)."""
    if kind not in EXPORTS:
        raise HTTPException(404, f"Unknown export; one of: {', '.join(EXPORTS)}.")
    since, until = _period(days)
    with store.transaction('read') as db:
        if kind == 'fills':
            rows = [store.clean(r) for r in db.execute("""SELECT f.at, a.code AS account, i.symbol, f.side, f.quantity, f.price, f.arrival_price, f.slippage,
                         f.latency_ms, f.realised_pnl, f.currency, f.mode, f.broker_deal_id, o.client_order_id, o.source FROM oms_fills f
                         JOIN oms_orders o ON o.id=f.order_id JOIN cfg_accounts a ON a.id=f.account_id JOIN cfg_instruments i ON i.id=f.instrument_id
                         WHERE f.at >= %s AND f.at < %s""" + (' AND f.account_id=%s' if account_id else '') + ' ORDER BY f.at',
                                                        [since, until, *([str(account_id)] if account_id else [])]).fetchall()]
        elif kind == 'orders':
            rows = [r for r in oms.orders(db, None, account_id, 20000) if r['created_at'] >= since]
        elif kind == 'trades':
            rows = posttrade.journal(db, since, until, account_id, excursions=False, limit=20000)['trips']
        elif kind == 'events':
            rows = posttrade.order_events(db, since, until, account_id, state, actor, search, limit=20000)
        elif kind == 'breaks':
            rows = posttrade.breaks(db, state or None, account_id, 20000)
        elif kind == 'tca':
            rows = posttrade.tca(db, by, since, until, mode)['rows']
        elif kind == 'attribution':
            rows = strategy_health.attribution(db, by if by in strategy_health.DIMENSIONS else 'strategy', since, until)['rows']
        else:
            if not account_id or not day_from or not day_to:
                raise HTTPException(422, 'A statement needs account_id, day_from and day_to.')
            from datetime import date
            rows = posttrade.statement(db, account_id, date.fromisoformat(day_from), date.fromisoformat(day_to))['days']
    response.headers['Content-Disposition'] = f'attachment; filename="corei-{kind}.csv"'
    evidence_columns = {'orders': {'ticket_origin', 'submitted_terms', 'decision_quote', 'reasons'}, 'events': {'detail'}}
    columns = None
    if rows and kind in evidence_columns:
        columns = [k for k, v in rows[0].items() if k in evidence_columns[kind] or not isinstance(v, (dict, list, set))]
    return Response(content=posttrade.to_csv(rows, columns), media_type='text/csv', headers={'Content-Disposition': f'attachment; filename="corei-{kind}.csv"',
                                                                                     'Cache-Control': 'no-store'})


# ----- Quick start: a working paper strategy in one step -----

@router.get('/quickstart')
def quickstart_options(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return _j(quickstart.options(db))


@router.post('/quickstart', status_code=201)
def quickstart_start(payload: dict, user: Principal = Depends(_ops)):
    return _j(quickstart.start(user, parse(quickstart.QuickIn, payload)))


# ---------- execution intelligence (0.78.0) ----------

class EiEvaluateIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID
    symbol: str = Field(min_length=1, max_length=64)
    instrument_id: UUID | None = None
    profile: ei.Profile


class EiArchiveIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


@router.get('/ei/catalogue')
def ei_catalogue(response: Response, _: str = Depends(require_operator)):
    """What a recipe can use: inputs, the formula functions, methods and defaults."""
    _no_store(response)
    from .calc import expr
    return {'inputs': ei.BASE_INPUTS, 'functions': {k: v['doc'] for k, v in expr.FUNCTIONS.items()},
            'methods': {'WEIGHTED': 'Weighted mean of the three groups (market, signals, strategies)',
                        'MAJORITY': 'Each input votes BUY, SELL or nothing; score = (buy − sell) ÷ voters × 100',
                        'UNANIMOUS': 'Only when every input votes the same way; score = their mean strength',
                        'FORMULA': 'Your own formula over the named inputs (safe language: arithmetic, comparisons, if, min, max …)'},
            'defaults': ei.Profile().model_dump(), 'example_formula': '0.4 * mi_score + 0.3 * si_score + 0.3 * st_score'}


@router.post('/ei/check')
def ei_check(payload: ei.Profile, _: str = Depends(require_operator)):
    """Check a recipe (and its formula) without running it."""
    x = ei.check_formula(payload)
    return {'ok': True, 'inputs': sorted(ei.names(payload)), 'lookback': x.lookback if x else 0, 'uses': sorted(x.used) if x else [],
            'steps': [{'line': l, 'name': n, 'kind': e.kind} for l, n, e in x.steps] if isinstance(x, ei.Program) else None}


@router.post('/ei/evaluate')
def ei_evaluate(payload: EiEvaluateIn, response: Response, operator: str = Depends(require_operator)):
    """Record the evaluation so a later order can cite the exact plan it used."""
    _no_store(response)
    with store.transaction('write') as db:
        return _j(ei.record_evaluation(db, operator, payload.profile, payload.account_id, payload.symbol, payload.instrument_id))


@router.get('/ei/profiles')
def ei_profiles(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        return {'items': _j(ei.list_profiles(db))}


@router.post('/ei/profiles', status_code=201)
def ei_profile_create(payload: ei.ProfileIn, response: Response, user: Principal = Depends(_ops_or_risk)):
    _no_store(response)
    with store.transaction('create') as db:
        return _j(ei.save(db, user.username, payload))


@router.put('/ei/profiles/{profile_id}')
def ei_profile_update(profile_id: UUID, payload: ei.ProfileIn, response: Response, user: Principal = Depends(_ops_or_risk)):
    _no_store(response)
    with store.transaction('update') as db:
        return _j(ei.save(db, user.username, payload, profile_id))


@router.post('/ei/profiles/{profile_id}/archive')
def ei_profile_archive(profile_id: UUID, payload: EiArchiveIn, user: Principal = Depends(_ops_or_risk)):
    with store.transaction('update') as db:
        ei.archive(db, user.username, profile_id, payload.reason)
    return {'archived': True}
