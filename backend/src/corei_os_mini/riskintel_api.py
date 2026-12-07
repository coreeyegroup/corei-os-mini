"""HTTP API for risk intelligence (1.28.0): cockpit, utilisation, trading states, playbooks and approvals, profiles,
budgets, what-if, explain, cases, models, concentration, brokers, liquidity, attribution, reports, health, settings.

Why it exists: the Risk page's 19 tabs read and act through these routes; every write goes through the riskintel
modules (audited, four-eyes where LIVE) and every read is no-store (risk figures must never come from a cache).
Purpose: thin routes under /api/trading/risk/... next to the existing limits, kill switches, VaR and stress routes.
Must never: change a limit, state or order except through riskintel / trading.risk / trading.oms; return a secret;
let a viewer act (reads: operator; acts: Risk approver, or Trading ops for tightening and halting).
Dependencies: riskintel.*, operator_auth, config_store. Consumers: ui (Risk page), integration clients.
Architectural position: API layer for Stage 5.
"""
from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from . import config_store as store
from .config_api import parse
from .operator_auth import Principal, current_user, require_operator, require_role
from .riskintel import analytics, cases, correlation, depth, explain, models, monitor, playbooks, profile, settings, span, states, whatif
from .trading_api import _j, _no_store

router = APIRouter(prefix='/api/trading/risk', tags=['risk-intelligence'])
_risk = require_role('RISK_APPROVER')
_ops_or_risk = require_role('TRADING_OPS', 'RISK_APPROVER')
Book = Literal['BROKER', 'PAPER']


class Reason(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


class Decision(Reason):
    approve: bool


class ModelIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['PARAMETRIC', 'BACKTEST', 'STRESSED', 'REVERSE_STRESS', 'GAP', 'MONTE_CARLO']
    account_id: UUID
    mode: Book | None = None
    confidence: float | None = Field(default=None, ge=90, le=99.9)
    window: int | None = Field(default=None, ge=30, le=1000)
    bars: int | None = Field(default=None, ge=60, le=2000)
    loss_pct: float | None = Field(default=None, gt=0, le=100)
    paths: int | None = Field(default=None, ge=500, le=20000)
    seed: int | None = Field(default=None, ge=1, le=2_000_000_000)
    distribution: Literal['NORMAL', 'STUDENT_T'] | None = None
    df: int | None = Field(default=None, ge=3, le=30)


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    values: dict
    reason: str = Field(min_length=5, max_length=500)


def _read(fn):
    with store.transaction('read') as db:
        return _j(fn(db))


@router.get('/cockpit')
def cockpit(response: Response, mode: Book | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: analytics.cockpit(db, mode))


@router.get('/utilisation')
def utilisation(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': [store.clean(r) for r in db.execute(
        '''SELECT u.*, a.code AS account, CASE u.scope WHEN 'ACCOUNT' THEN a.code WHEN 'INSTRUMENT' THEN (SELECT symbol FROM cfg_instruments WHERE id=u.target_id)
                    WHEN 'STRATEGY' THEN (SELECT code FROM cfg_strategies WHERE id=u.target_id) WHEN 'DESK' THEN (SELECT name FROM ws_workspaces WHERE id=u.target_id)
                    WHEN 'BROKER' THEN (SELECT name FROM cfg_providers WHERE id=u.target_id) WHEN 'USER' THEN (SELECT username FROM cfg_users WHERE id=u.target_id)
                    WHEN 'DEPLOYMENT' THEN (SELECT s.code || ' · ' || i.symbol FROM cfg_deployments d JOIN cfg_strategies s ON s.id=d.strategy_id
                                            JOIN cfg_instruments i ON i.id=d.instrument_id WHERE d.id=u.target_id) END AS target_name,
               (SELECT code FROM cfg_accounts WHERE id=u.account_id) AS account_code
           FROM risk_utilisation u LEFT JOIN cfg_accounts a ON a.id=u.target_id ORDER BY u.pct DESC''').fetchall()]})


@router.get('/events')
def events(response: Response, kind: str | None = None, limit: int = Query(200, ge=1, le=2000), _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': [store.clean(r) for r in db.execute(
        'SELECT * FROM risk_events WHERE %s::text IS NULL OR kind=%s ORDER BY at DESC LIMIT %s', (kind, kind, limit)).fetchall()]})


# ----- trading states -----

@router.get('/states')
def state_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': states.listing(db), 'ranks': states.RANK})


@router.post('/states', status_code=201)
def state_set(payload: dict, user: Principal = Depends(_ops_or_risk)):
    data = parse(states.StateIn, payload)
    with store.transaction('write') as db:
        row = states.set_state(db, user.username, data)
    if data.state in ('HALTED', 'FLATTEN') and data.cancel_working != 'NONE':
        playbooks.execute_deferred([{'op': 'CANCEL', 'scope': data.scope, 'target_id': str(data.target_id) if data.target_id else None,
                                     'adding_only': data.cancel_working == 'RISK_ADDING', 'reason': data.reason}])
    return _j(row)


@router.post('/states/{state_id}/release')
def state_release(state_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(states.release(user.username, state_id, parse(Reason, payload).reason))


# ----- playbooks and approvals -----

@router.get('/playbooks')
def playbook_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('write') as db:   # seeds the built-ins on first read
        return _j({'items': playbooks.listing(db), 'actions': list(playbooks.ACTIONS), 'events': list(playbooks.EVENTS)})


@router.post('/playbooks', status_code=201)
def playbook_add(payload: dict, user: Principal = Depends(_risk)):
    return _j(playbooks.save(user.username, parse(playbooks.PlaybookIn, payload)))


@router.put('/playbooks/{playbook_id}')
def playbook_change(playbook_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(playbooks.save(user.username, parse(playbooks.PlaybookIn, payload), playbook_id))


@router.delete('/playbooks/{playbook_id}', status_code=204)
def playbook_remove(playbook_id: UUID, reason: str = Query(min_length=5, max_length=500), user: Principal = Depends(_risk)):
    playbooks.delete(user.username, playbook_id, reason)
    return Response(status_code=204)


@router.get('/playbooks/{code}/simulate')
def playbook_simulate(code: str, response: Response, scope: str = 'FIRM', target_id: UUID | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: playbooks.simulate(db, code, scope, target_id))


@router.get('/actions')
def action_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'waiting': playbooks.approvals(db), 'history': playbooks.history(db)})


@router.post('/actions/{action_id}/decide')
def action_decide(action_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    d = parse(Decision, payload)
    return _j(playbooks.decide(user.username, action_id, d.approve, d.reason))


# ----- profile and budgets -----

@router.get('/profile')
def profile_get(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'presets': profile.PRESETS, 'versions': profile.versions(db), 'mode': settings.get(db)['mode']})


@router.post('/profile/preview')
def profile_preview(payload: dict, _: str = Depends(require_operator)):
    data = parse(profile.ProfileIn, payload)
    return _read(lambda db: profile.preview(db, data))


@router.post('/profile', status_code=201)
def profile_save(payload: dict, user: Principal = Depends(_risk)):
    return _j(profile.save_version(user.username, parse(profile.ProfileIn, payload)))


@router.post('/profile/{version}/apply')
def profile_apply(version: int, payload: dict, user: Principal = Depends(_risk)):
    return _j(profile.apply(user.username, version, parse(Reason, payload).reason))


@router.get('/budgets')
def budget_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': profile.budgets(db)})


@router.post('/budgets', status_code=201)
def budget_add(payload: dict, user: Principal = Depends(_risk)):
    return _j(profile.save_budget(user.username, parse(profile.BudgetIn, payload)))


@router.put('/budgets/{budget_id}')
def budget_change(budget_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(profile.save_budget(user.username, parse(profile.BudgetIn, payload), budget_id))


@router.delete('/budgets/{budget_id}', status_code=204)
def budget_remove(budget_id: UUID, reason: str = Query(min_length=5, max_length=500), user: Principal = Depends(_risk)):
    profile.delete_budget(user.username, budget_id, reason)
    return Response(status_code=204)


@router.post('/budgets/{budget_id}/apply')
def budget_apply(budget_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(profile.apply_budget(user.username, budget_id, parse(Reason, payload).reason))


# ----- what-if and explain -----

@router.post('/whatif')
def whatif_run(payload: dict, user: Principal = Depends(current_user)):
    """Any signed-in user (an observer can ask what a trade would do; nothing is kept or sent)."""
    return _j(whatif.run(user.username, parse(whatif.WhatIfIn, payload)))


@router.get('/whatif')
def whatif_saved(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': whatif.saved(db)})


@router.get('/explain/{decision_id}')
def explain_decision(decision_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        d = db.execute('SELECT * FROM risk_decisions WHERE id=%s OR order_id=%s ORDER BY at DESC LIMIT 1', (str(decision_id), str(decision_id))).fetchone()
        if not d:
            raise HTTPException(404, 'Decision not found.')
        text = d.get('explain') or explain.explain(d['approved'], d['reasons'] or [], soft=(d['inputs'] or {}).get('soft_warnings'))
        return _j({'decision': store.clean(d), 'explain': text, 'lines': [explain.sentence(r) for r in d['reasons'] or []]})


# ----- cases -----

@router.get('/cases')
def case_list(response: Response, status: Literal['OPEN', 'ACKNOWLEDGED', 'CLOSED'] | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': cases.listing(db, status)})


@router.get('/cases/{case_id}')
def case_get(case_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: cases.detail(db, case_id))


@router.post('/cases', status_code=201)
def case_open(payload: dict, user: Principal = Depends(_ops_or_risk)):
    class CaseIn(BaseModel):
        model_config = ConfigDict(extra='forbid')
        title: str = Field(min_length=5, max_length=200)
        severity: Literal['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'] = 'MEDIUM'
        scope: str | None = None
        target_id: UUID | None = None
    d = parse(CaseIn, payload)
    with store.transaction('write') as db:
        return _j(cases.open_case(db, user.username, title=d.title, severity=d.severity, scope=d.scope, target_id=d.target_id, source={}))


@router.post('/cases/{case_id}')
def case_update(case_id: UUID, payload: dict, user: Principal = Depends(_ops_or_risk)):
    return _j(cases.update(user.username, case_id, parse(cases.CaseUpdate, payload)))


# ----- models and analytics -----

@router.post('/models')
def model_run(payload: dict, user: Principal = Depends(_ops_or_risk)):
    d = parse(ModelIn, payload)
    params = {k: v for k, v in d.model_dump(exclude={'kind', 'account_id', 'mode'}).items() if v is not None}
    return _j(models.run(user.username, d.kind, d.account_id, d.mode, params))


@router.get('/models')
def model_history(response: Response, account_id: UUID | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': models.history(db, account_id)})


@router.get('/concentration')
def concentration(response: Response, mode: Book | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': analytics.concentration(db, mode)})


@router.get('/brokers')
def brokers(response: Response, mode: Book | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': analytics.brokers(db, mode)})


@router.get('/liquidity')
def liquidity(response: Response, mode: Book | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': analytics.liquidity(db, mode)})


@router.get('/attribution')
def attribution(response: Response, mode: Book | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': analytics.attribution(db, mode)})


@router.get('/reports')
def report_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': analytics.reports(db)})


@router.post('/reports', status_code=201)
def report_make(user: Principal = Depends(_ops_or_risk)):
    with store.transaction('write') as db:
        return _j(analytics.save_report(db, user.username, 'ON_DEMAND'))


@router.get('/reports/{report_id}')
def report_get(report_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        r = analytics.report(db, report_id)
    if not r:
        raise HTTPException(404, 'Report not found.')
    return _j(r)


# ----- health, monitor and settings -----

@router.get('/health')
def health(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        out = monitor.health(db)
        out['recent'] = [store.clean(r) for r in db.execute('SELECT * FROM risk_monitor_runs ORDER BY at DESC LIMIT 30').fetchall()]
    return _j(out)


@router.post('/monitor/run')
def monitor_run(user: Principal = Depends(_ops_or_risk)):
    return _j(monitor.tick(f'manual:{user.username}'))


# ----- 1.29.0: SPAN margin, order-book depth, correlation -----

@router.get('/span')
def span_get(response: Response, account_id: UUID | None = None, mode: Book | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        out = {'params': span.params(db), 'gate': bool((settings.get(db).get('india_span') or {}).get('gate'))}
        if account_id:
            r = span.compute(db, account_id, mode)
            r.pop('total_exact', None)
            out['margin'] = r
        return _j(out)


@router.put('/span/params')
def span_params(payload: dict, user: Principal = Depends(_risk)):
    return _j(span.save_params(user.username, parse(span.ParamsIn, payload)))


@router.get('/depth')
def depth_view(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': depth.view(db), 'settings': settings.get(db).get('depth')})


@router.post('/depth', status_code=201)
def depth_post(payload: dict, user: Principal = Depends(require_role('TRADING_OPS'))):
    """Order-book depth from a source the collector does not read (an MT5 market book, a gateway client)."""
    return _j(depth.post(user.username, parse(depth.DepthIn, payload)))


@router.get('/correlation')
def correlation_view(response: Response, account_id: UUID, mode: Book | None = None, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: correlation.book(db, account_id, mode))


@router.get('/settings')
def settings_get(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'values': settings.get(db), 'defaults': settings.DEFAULTS, 'modes': list(settings.MODES)})


@router.put('/settings')
def settings_put(payload: dict, user: Principal = Depends(_risk)):
    d = parse(SettingsIn, payload)
    return _j(settings.save(user.username, d.values, d.reason))
