"""HTTP API of Strategy Studio (1.31.0, DEC-180): create a strategy, edit its one definition in any view, preview it with
every condition's value, run every kind of research as one job, go live through the one run service, set the decision
pipeline and overrides, see desks as groups of runs, and run options structures on paper.

Why it exists: the Studio page reads and acts through these routes; writes go through studio.* and the strategy registry
(audited, DRAFT-only edits, activation by a Risk approver behind the gates); reads are no-store.
Purpose: thin routes under /api/studio.
Must never: approve a version (Strategies › approval stays the place), place an order, or let a viewer act (reads:
operator; acts: Trading ops or Risk approver; activation, pipeline OFF stages and structure resolution: as the registry
and the role checks say).
Dependencies: studio.*, stratintel, operator_auth, config_store, calc.store. Consumers: ui (Strategy Studio), agents.
Architectural position: API layer for Stage 4.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from . import config_store as store
from .config_api import parse
from .operator_auth import Principal, require_operator, require_role
from .studio import definition as defn
from .studio import research, service, structures, views
from .trading_api import _j, _no_store

router = APIRouter(prefix='/api/studio', tags=['strategy-studio-v2'])
_act = require_role('TRADING_OPS', 'RISK_APPROVER')
_risk = require_role('RISK_APPROVER')


class Reason(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=500)


class DescribeIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=10, max_length=2000)
    use_ai: bool = True


class NextIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    note: str = Field('', max_length=500)


class ToGraphIn(Reason):
    code: str = Field(pattern=r'^[A-Z][A-Z0-9_]{1,59}$')


class ResearchIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version_id: UUID
    kind: Literal['BACKTEST', 'OTHER_MARKETS', 'ROBUSTNESS', 'REGIME', 'CAPACITY', 'OPTIMISE', 'WALK_FORWARD', 'FUNNEL']
    params: dict = Field(default_factory=dict)


class PipelineIn(Reason):
    pipeline: dict


class ResolveIn(Reason):
    leg: int = Field(ge=0, le=20)
    outcome: Literal['FILLED', 'NOT_FILLED']
    price: Decimal | None = Field(None, gt=0)
    # 1.48.0 (EX-06): what was seen at the broker, or why nothing could be seen; the same rule as Execution › Unknown
    evidence: Literal['BROKER_LOOKUP', 'BROKER_STATEMENT', 'BROKER_TERMINAL', 'BROKER_CONFIRMATION', 'NONE']
    observed: str | None = Field(None, max_length=1000)
    no_evidence_reason: str | None = Field(None, max_length=1000)


class ContractIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    rule: defn.ContractRule
    forward: Decimal | None = Field(None, gt=0)


def _read(fn, write: bool = False):
    with store.transaction('write' if write else 'read') as db:
        return _j(fn(db))


@router.get('/overview')
def overview(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    from .stratintel import cases
    from .trading.algorithms import ALGORITHMS

    def go(db):
        return {'strategies': cases.listing(db), 'ideas': [{'code': k, 'description': v[0]} for k, v in views.IDEAS.items()],
                'algorithms': [{'code': k, 'label': v['label'], 'equation': v.get('equation')} for k, v in ALGORITHMS.items()],
                'pipeline': {'stages': list(service.PIPELINE_STAGES), 'default': service.PIPELINE_DEFAULT, 'locked': list(service.LOCKED)},
                'research_kinds': list(research.KINDS)}
    return _read(go, write=True)


@router.post('/strategies', status_code=201)
def create(payload: dict, user: Principal = Depends(_act)):
    return _j(service.create(user.username, user.roles, parse(service.CreateIn, payload)))


@router.post('/describe')
def describe(payload: dict, _: Principal = Depends(require_operator)):
    data = parse(DescribeIn, payload)
    return views.ai_draft(data.text) if data.use_ai else views.describe(data.text) | {'source': 'RULE_READER'}


@router.post('/guided')
def guided(payload: dict, _: Principal = Depends(require_operator)):
    return views.guided(parse(views.GuidedIn, payload)).model_dump(mode='json')


@router.get('/versions/{version_id}')
def version_detail(version_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: service.detail(db, version_id))


@router.put('/versions/{version_id}/definition')
def save(version_id: UUID, payload: dict, user: Principal = Depends(_act)):
    return _j(service.save_definition(user.username, user.roles, version_id, parse(service.SaveIn, payload)))


@router.post('/versions/{version_id}/validate')
def validate(version_id: UUID, payload: dict, _: Principal = Depends(require_operator)):
    """Check an unsaved definition: the composed algorithm and parameters, and the views it can be shown in."""
    from .strategy_registry import validate_parameters
    d = parse(defn.Definition, payload)
    algorithm, params = defn.compose(d)
    try:
        validate_parameters(algorithm, params)
        problems = []
    except Exception as exc:  # noqa: BLE001 - the registry's own message
        problems = [str(getattr(exc, 'detail', exc))]
    return {'valid': not problems, 'problems': problems, 'algorithm': algorithm, 'parameters': params, 'views': defn.views(d), 'protect': defn.protect(d)}


@router.post('/versions/{version_id}/next', status_code=201)
def next_version(version_id: UUID, payload: dict, user: Principal = Depends(_act)):
    return _j(service.next_version(user.username, user.roles, version_id, parse(NextIn, payload).note))


@router.post('/versions/{version_id}/preview')
def preview(version_id: UUID, payload: dict, response: Response, _: Principal = Depends(require_operator)):
    _no_store(response)
    data = parse(service.PreviewIn, payload)
    return _read(lambda db: service.preview(db, version_id, data))


@router.get('/versions/{version_id}/revisions/{number}')
def revision(version_id: UUID, number: int, response: Response, _: str = Depends(require_operator)):
    _no_store(response)

    def go(db):
        r = db.execute('SELECT * FROM studio_revisions WHERE strategy_version_id=%s AND number=%s', (str(version_id), number)).fetchone()
        from fastapi import HTTPException
        if not r:
            raise HTTPException(404, 'Revision not found.')
        return store.clean(r)
    return _read(go)


@router.post('/versions/{version_id}/to-graph', status_code=201)
def to_graph(version_id: UUID, payload: dict, user: Principal = Depends(_act)):
    """Rules → a STRATEGY_RULE calculation graph draft (approve it in Calculation graphs, then make a GRAPH version)."""
    from .calc import store as calc_store
    data = parse(ToGraphIn, payload)
    with store.transaction('write') as db:
        v = db.execute('SELECT v.*, s.code AS scode FROM cfg_strategy_versions v JOIN cfg_strategies s ON s.id=v.strategy_id WHERE v.id=%s',
                       (str(version_id),)).fetchone()
        from fastapi import HTTPException
        if not v:
            raise HTTPException(404, 'Strategy version not found.')
        d = defn.from_version(db, dict(v))
        if d.logic.algorithm != 'RULES':
            raise HTTPException(422, 'Only RULES logic converts to a graph (other algorithms are already a single block).')
        definition = views.rules_to_graph(d, f"{v['scode']} v{v['number']}")
        g = calc_store.create(db, user.username, data.code, f"{v['scode']} v{v['number']} rules", 'STRATEGY_RULE',
                              f"Converted in Strategy Studio from {v['scode']} v{v['number']}", definition, '', data.reason)
        return _j({'graph': {**g, 'code': data.code, 'purpose': 'STRATEGY_RULE'}, 'next': 'Approve the graph in Calculation graphs, then make a version with algorithm GRAPH pointing at it.'})


@router.post('/contract')
def contract(payload: dict, response: Response, _: Principal = Depends(require_operator)):
    _no_store(response)
    data = parse(ContractIn, payload)
    return _read(lambda db: service.resolve_contract(db, data.rule, data.forward))


# ----- research jobs -----

@router.post('/research', status_code=201)
def research_run(payload: dict, user: Principal = Depends(_act)):
    data = parse(ResearchIn, payload)
    return _j(research.run(user.username, data.version_id, data.kind, data.params))


@router.get('/research')
def research_list(response: Response, strategy_id: UUID | None = None, version_id: UUID | None = None, limit: int = Query(200, ge=1, le=2000),
                  _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': research.jobs(db, strategy_id, version_id, limit)}, write=True)


# ----- runs -----

@router.post('/versions/{version_id}/go-live', status_code=201)
def go_live(version_id: UUID, payload: dict, user: Principal = Depends(_act)):
    return _j(service.go_live(user.username, user.roles, version_id, parse(service.GoLiveIn, payload)))


@router.put('/deployments/{deployment_id}/pipeline')
def pipeline(deployment_id: UUID, payload: dict, user: Principal = Depends(_act)):
    data = parse(PipelineIn, payload)
    return _j(service.set_pipeline(user.username, deployment_id, data.pipeline, data.reason))


@router.post('/deployments/{deployment_id}/roll')
def roll(deployment_id: UUID, user: Principal = Depends(_risk)):
    from .studio import rolls
    return _j(rolls.roll_now(user.username, deployment_id, user.roles))


@router.get('/groups')
def groups(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': service.groups(db)})


@router.get('/overrides')
def overrides(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': service.overrides(db)})


@router.post('/overrides', status_code=201)
def override(payload: dict, user: Principal = Depends(_act)):
    return _j(service.override(user.username, parse(service.OverrideIn, payload)))


@router.post('/overrides/{override_id}/end')
def end_override(override_id: UUID, user: Principal = Depends(_act)):
    return _j(service.end_override(user.username, override_id))


# ----- options structures on paper -----

@router.get('/structures')
def structure_runs(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return _read(lambda db: {'items': structures.runs(db)})


@router.post('/structures', status_code=201)
def structure_open(payload: dict, user: Principal = Depends(_act)):
    return _j(structures.open_run(user.username, parse(structures.RunIn, payload), user.roles))


@router.post('/structures/{run_id}/adjust')
def structure_adjust(run_id: UUID, payload: dict, user: Principal = Depends(_act)):
    return _j(structures.adjust(user.username, run_id, parse(structures.AdjustIn, payload)))


@router.post('/structures/{run_id}/resolve')
def structure_resolve(run_id: UUID, payload: dict, user: Principal = Depends(_risk)):
    d = parse(ResolveIn, payload)
    from .trading import oms as _oms
    _oms.check_evidence(d)
    return _j(structures.resolve_leg(user.username, run_id, d.leg, d.outcome, d.price, d.reason,
                                     {'evidence': d.evidence, 'observed': d.observed, 'no_evidence_reason': d.no_evidence_reason}))


@router.post('/structures/{run_id}/close')
def structure_close(run_id: UUID, payload: dict, user: Principal = Depends(_act)):
    return _j(structures.close(user.username, run_id, parse(Reason, payload).reason))
