"""HTTP API for strategy intelligence (1.30.0): the strategy case cockpit, stage gates and approvals, research
(robustness, regime, capacity, research log, leaderboard), live health and decay, decisions and context, champion /
challenger, strategy portfolio, options structures, the assistant, settings and the monitor.

Why it exists: the Strategies page's intelligence tabs read and act through these routes; every write goes through the
stratintel modules (audited; four-eyes where the mode asks); every read is no-store.
Purpose: thin routes under /api/strategy-intel.
Must never: approve a version, activate a deployment or place an order (those stay in the strategy registry, the
deployment lifecycle and the order engine); let a viewer act (reads: operator; acts: Trading ops or Risk approver;
LIVE moves, allocations and settings: Risk approver).
Dependencies: stratintel.*, operator_auth, config_store. Consumers: ui (Strategies page), integration clients.
Architectural position: API layer for Stage 4.
"""
from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from . import config_store as store
from .config_api import parse
from .operator_auth import Principal, require_operator, require_role
from .stratintel import cases, explain, gates, live, options, portfolio, research, settings
from .trading_api import _j, _no_store

router = APIRouter(prefix='/api/strategy-intel', tags=['strategy-intelligence'])
_risk = require_role('RISK_APPROVER')
_act = require_role('TRADING_OPS', 'RISK_APPROVER')


class Reason(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


class Decision(Reason):
    approve: bool


class Outcome(Reason):
    outcome: Literal['KEEP', 'ENDED', 'PROMOTE']


class SettingsIn(Reason):
    values: dict


class AskIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    question: str = Field('', max_length=500)


def _read(fn, write: bool = False):
    with store.transaction('write' if write else 'read') as db:
        return _j(fn(db))


# ----- cockpit and cases -----

@router.get('/cases')
def case_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    from .stratintel import readiness
    return _read(lambda db: {'items': cases.listing(db), 'stages': list(cases.ORDER), 'gates': gates.NAMES,
                             'runs': readiness.runs_line(db)}, write=True)   # creates missing cases


@router.get('/cases/{strategy_id}')
def case_detail(strategy_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: cases.detail(db, strategy_id), write=True)


@router.put('/cases/{strategy_id}')
def case_update(strategy_id: UUID, payload: dict, user: Principal = Depends(_act)):
    return _j(cases.update(user.username, strategy_id, parse(cases.CaseIn, payload)))


@router.post('/cases/{strategy_id}/move')
def case_move(strategy_id: UUID, payload: dict, user: Principal = Depends(_act)):
    return _j(cases.move(user.username, strategy_id, parse(cases.MoveIn, payload), 'RISK_APPROVER' in user.roles))


@router.post('/cases/{strategy_id}/waive')
def case_waive(strategy_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    return _j(cases.waive(user.username, strategy_id, parse(cases.WaiverIn, payload)))


@router.post('/cases/{strategy_id}/candidate')
def case_candidate(strategy_id: UUID, payload: dict, user: Principal = Depends(_act)):
    """1.49.0: name the candidate version and the Paper run that is its record (or return both to the rule)."""
    return _j(cases.set_candidate(user.username, strategy_id, parse(cases.CandidateIn, payload)))


@router.get('/readiness')
def readiness_list(response: Response, _: str = Depends(require_operator)):
    """1.49.0: the one readiness answer of every strategy (state, next step, reasons, gate states), read by the Strategy
    book, Strategies & evidence, Studio and the desks."""
    from .stratintel import readiness
    _no_store(response)
    return _read(lambda db: store.clean(readiness.listing(db)), write=True)   # creates missing cases


@router.get('/runs-line')
def runs_line(response: Response, _: str = Depends(require_operator)):
    """1.49.0 (T12, readiness part): one sentence about what is running, from the run records."""
    from .stratintel import readiness
    _no_store(response)
    return _read(lambda db: readiness.runs_line(db))


@router.get('/readiness/{strategy_id}')
def readiness_one(strategy_id: UUID, response: Response, _: str = Depends(require_operator)):
    from .stratintel import readiness
    _no_store(response)
    return _read(lambda db: store.clean(readiness.answer(db, strategy_id)), write=True)


@router.get('/cases/{strategy_id}/history')
def case_history(strategy_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': cases.history(db, strategy_id)})


@router.post('/cases/{strategy_id}/gates')
def case_gates(strategy_id: UUID, user: Principal = Depends(_act)):
    return _read(lambda db: {'items': gates.evaluate_all(db, strategy_id, user.username)}, write=True)


@router.post('/cases/{strategy_id}/gates/{gate}')
def case_gate(strategy_id: UUID, gate: Literal['G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6'], user: Principal = Depends(_act)):
    return _read(lambda db: gates.evaluate(db, strategy_id, gate, user.username), write=True)


@router.post('/cases/{strategy_id}/assistant')
def case_assistant(strategy_id: UUID, payload: dict, user: Principal = Depends(_act)):
    return _j(explain.assistant(user.username, strategy_id, parse(AskIn, payload).question))


# ----- research -----

@router.post('/research/robustness/{backtest_id}')
def run_robustness(backtest_id: UUID, user: Principal = Depends(_act)):
    return _j(research.robustness(user.username, backtest_id))


@router.post('/research/regime/{backtest_id}')
def run_regime(backtest_id: UUID, user: Principal = Depends(_act)):
    return _j(research.regime(user.username, backtest_id))


@router.post('/research/capacity/{strategy_id}')
def run_capacity(strategy_id: UUID, user: Principal = Depends(_act)):
    return _j(research.capacity(user.username, strategy_id))


@router.get('/research/log')
def research_log(response: Response, strategy_id: UUID | None = None, limit: int = Query(300, ge=1, le=2000), _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': research.log(db, strategy_id, limit)})


@router.get('/research/leaderboard')
def research_leaderboard(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(research.leaderboard)


# ----- live -----

@router.get('/live')
def live_metrics(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': [store.clean(r) for r in db.execute(
        """SELECT m.*, s.code, i.symbol, a.code AS account_code, d.mode, d.status, d.pilot IS NOT NULL AS pilot FROM si_live_metrics m
           JOIN cfg_deployments d ON d.id=m.deployment_id JOIN cfg_strategies s ON s.id=d.strategy_id JOIN cfg_instruments i ON i.id=d.instrument_id
           JOIN cfg_accounts a ON a.id=d.account_id ORDER BY m.health, s.code""").fetchall()]})


@router.get('/traces/{deployment_id}')
def decision_traces(deployment_id: UUID, response: Response, limit: int = Query(100, ge=1, le=500), _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: explain.traces(db, deployment_id, limit))


@router.get('/context/{deployment_id}')
def market_context(deployment_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: explain.context(db, deployment_id))


@router.get('/monitor')
def monitor_health(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(live.health)


@router.post('/monitor/run')
def monitor_run(user: Principal = Depends(_act)):
    return _j(live.tick(f'manual:{user.username}'))


# ----- champion / challenger -----

@router.get('/challengers')
def challenger_list(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': portfolio.challengers(db)})


@router.post('/challengers', status_code=201)
def challenger_start(payload: dict, user: Principal = Depends(_act)):
    return _j(portfolio.start_challenger(user.username, parse(portfolio.ChallengerIn, payload)))


@router.post('/challengers/{challenger_id}/evaluate')
def challenger_evaluate(challenger_id: UUID, user: Principal = Depends(_act)):
    return _j(portfolio.evaluate_challenger(user.username, challenger_id))


@router.post('/challengers/{challenger_id}/end')
def challenger_end(challenger_id: UUID, payload: dict, user: Principal = Depends(_act)):
    data = parse(Outcome, payload)
    return _j(portfolio.end_challenger(user.username, challenger_id, data.outcome, data.reason))


# ----- strategy portfolio -----

@router.get('/portfolio')
def portfolio_book(response: Response, days: int | None = Query(None, ge=10, le=1000), _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {**portfolio.book(db, days), 'proposals': portfolio.proposals(db)})


@router.post('/portfolio/proposals', status_code=201)
def portfolio_propose(payload: dict, user: Principal = Depends(_act)):
    return _j(portfolio.propose(user.username, parse(portfolio.ProposeIn, payload)))


@router.post('/portfolio/proposals/{proposal_id}/decide')
def portfolio_decide(proposal_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    d = parse(Decision, payload)
    return _j(portfolio.decide(user.username, proposal_id, d.approve, d.reason))


# ----- options structures -----

@router.get('/options/catalogue')
def options_catalogue(_: str = Depends(require_operator)):
    return {'items': [{'code': k, 'description': v} for k, v in options.CATALOGUE.items()]}


@router.post('/options/preview')
def options_preview(payload: dict, response: Response, _: Principal = Depends(require_operator)):
    _no_store(response)
    data = parse(options.PreviewIn, payload)
    return _read(lambda db: options.preview(db, data))


# ----- settings -----

@router.get('/settings')
def settings_get(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    def both(db):   # 1.49.0 (D10): the two Retail / Professional / Institutional policies are shown with their own name and value
        from .trading import governance
        return {'values': settings.get(db), 'defaults': settings.DEFAULTS, 'modes': list(settings.MODES),
                'policy_name': 'Strategy gates (stage moves G0–G6)',
                'other_policy': {'name': 'Strategy evidence profile (version approval)', 'value': governance.evidence_policy(db)['profile'],
                                 'where': 'Risk › Limits'}}
    return _read(both)


@router.put('/settings')
def settings_put(payload: dict, user: Principal = Depends(_risk)):
    d = parse(SettingsIn, payload)
    return _j(settings.save(user.username, d.values, d.reason))
