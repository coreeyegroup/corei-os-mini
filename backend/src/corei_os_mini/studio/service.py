"""Strategy Studio service (1.31.0, DEC-180): one strategy from idea to run on one definition — create, edit with
revisions, next version, preview with the value of every condition, go live through the one run service, overrides with
an expiry, the decision pipeline per run, and desks shown as groups of runs.

Why it exists: the Studio was a scanner and a draft editor beside the platform; a strategy built there needed a hand-off,
a graph approval and manual version and deployment steps on other pages. Every step now happens here, on the version
itself, through the same registry rules (validation, DRAFT-only edits, approval, activation by a Risk approver, the
1.30.0 gates).
Purpose: create(); detail(); save_definition(); next_version(); preview(); go_live(); set_pipeline(); overrides (create,
end, expire_due); groups().
Must never: bypass the strategy registry (every write goes through its functions or its rules); edit an approved version;
activate a run without the Risk approver role and the gates; let an override outlive its expiry; place an order.
Dependencies: strategy_registry, trading_api (pilot), trading.handoff, trading.backtest / algorithms, intel.engine,
studio.definition / views / research, stratintel.cases / gates. Consumers: studio_api, stratintel.live (expiry).
Architectural position: Stage 4 application service.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from ..operator_auth import Principal
from . import definition as defn
from . import views

PIPELINE_STAGES = ('logic', 'timeframe_confirm', 'selection_policy', 'desk_decision', 'regime_check', 'risk_sizing')
PIPELINE_DEFAULT = {'logic': 'ON', 'timeframe_confirm': 'ON', 'selection_policy': 'ADVISORY', 'desk_decision': 'ADVISORY', 'regime_check': 'ON',
                    'risk_sizing': 'ON'}
LOCKED = {'logic': 'ON', 'risk_sizing': 'ON'}   # risk can always block; the logic is the strategy


def _j(x):
    return json.loads(json.dumps(x, default=str))


def _user(actor: str, roles: frozenset) -> Principal:
    return Principal(username=actor, roles=roles)


# ---------- create ----------

class CreateIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_]{1,31}$')
    name: str = Field(min_length=1, max_length=120)
    source: Literal['BLANK', 'GUIDED', 'DESCRIBE', 'COPY', 'DEFINITION'] = 'GUIDED'
    guided: views.GuidedIn | None = None
    text: str = Field('', max_length=2000)
    copy_version_id: UUID | None = None
    definition: defn.Definition | None = None
    hypothesis: str = Field('', max_length=2000)
    expected_regime: str = Field('', max_length=500)
    failure_condition: str = Field('', max_length=1000)


def create(actor: str, roles: frozenset, data: CreateIn) -> dict:
    from .. import strategy_registry as reg
    if data.source == 'GUIDED':
        d = views.guided(data.guided or views.GuidedIn(idea='TREND_FOLLOW'))
    elif data.source == 'DESCRIBE':
        if len(data.text.strip()) < 10:
            raise HTTPException(422, 'Describe the idea in a sentence or two.')
        d = defn.Definition.model_validate(views.ai_draft(data.text)['definition'])
    elif data.source == 'COPY':
        with store.transaction('read') as db:
            v = db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s', (str(data.copy_version_id),)).fetchone()
            if not v:
                raise HTTPException(404, 'Version to copy not found.')
            d = defn.from_version(db, dict(v))
    elif data.source == 'DEFINITION':
        if not data.definition:
            raise HTTPException(422, 'Give the definition.')
        d = data.definition
    else:
        d = views.guided(views.GuidedIn(idea='TREND_FOLLOW'))
    algorithm, params = defn.compose(d)
    out = reg.create_strategy({'code': data.code, 'name': data.name, 'description': d.notes[:2000], 'status': 'ACTIVE',
                               'applies_to': d.universe.applies_to or None,
                               'first_version': {'algorithm': algorithm, 'parameters': params, 'notes': 'Created in Strategy Studio'}},
                              Response(), _user(actor, roles))
    vid = out['draft_version']['id']
    with store.transaction('write') as db:
        v = dict(db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s', (vid,)).fetchone())
        h = defn.store(db, v, d)
        _revision(db, v['id'], d, h, data.source if data.source in ('GUIDED',) else ('ASSISTANT' if data.source == 'DESCRIBE' else 'IMPORT'),
                  'created', actor)
        from ..stratintel import cases
        cases.ensure(db)
        if data.hypothesis or data.expected_regime or data.failure_condition:
            db.execute('UPDATE si_cases SET hypothesis=%s, expected_regime=%s, failure_condition=%s, updated_at=now() WHERE strategy_id=%s',
                       (data.hypothesis, data.expected_regime, data.failure_condition, out['id']))
            cases.event(db, out['id'], 'NOTE', actor, 'idea recorded in Strategy Studio')
    return {'strategy': out, 'version_id': vid, 'hash': h}


def _revision(db, version_id, d: defn.Definition, h: str, view: str, note: str, actor: str) -> int:
    n = db.execute('SELECT coalesce(max(number), 0) + 1 AS n FROM studio_revisions WHERE strategy_version_id=%s', (str(version_id),)).fetchone()['n']
    db.execute('INSERT INTO studio_revisions(id, strategy_version_id, number, definition, hash, view, note, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
               (uuid4(), str(version_id), n, Jsonb(_j(d.model_dump(mode='json'))), h, view, note[:500], actor))
    return n


# ---------- read ----------

def detail(db, version_id: UUID) -> dict:
    from . import research
    v = db.execute('SELECT v.*, s.code, s.name, s.applies_to, s.status AS strategy_status FROM cfg_strategy_versions v JOIN cfg_strategies s ON s.id=v.strategy_id WHERE v.id=%s',
                   (str(version_id),)).fetchone()
    if not v:
        raise HTTPException(404, 'Strategy version not found.')
    v = dict(v)
    d = defn.from_version(db, v)
    h = defn.logic_hash(db, v)
    bt = db.execute('SELECT id, algorithm, parameters, metrics, created_at FROM tr_backtests WHERE strategy_version_id=%s ORDER BY created_at DESC LIMIT 1',
                    (str(version_id),)).fetchone()
    tested = None
    if bt:
        th = defn.tested_hash(db, dict(bt), v['strategy_id'])
        tested = {'backtest_id': str(bt['id']), 'at': bt['created_at'].isoformat(), 'same_logic': th == h, 'tested_hash': th,
                  'metrics': {k: (bt['metrics'] or {}).get(k) for k in ('trades', 'net_pnl', 'sharpe', 'max_drawdown_pct', 'win_rate_pct')}}
    revs = [store.clean(r) for r in db.execute('SELECT id, number, hash, view, note, created_by, created_at FROM studio_revisions WHERE strategy_version_id=%s '
                                               'ORDER BY number DESC LIMIT 50', (str(version_id),)).fetchall()]
    versions = [store.clean(r) for r in db.execute('SELECT id, number, state, algorithm, approved_by, created_at FROM cfg_strategy_versions WHERE strategy_id=%s '
                                                   'ORDER BY number DESC', (str(v['strategy_id']),)).fetchall()]
    case = db.execute('SELECT * FROM si_cases WHERE strategy_id=%s', (str(v['strategy_id']),)).fetchone()
    gates = {r['gate']: r['passed'] for r in db.execute('SELECT DISTINCT ON (gate) gate, passed FROM si_gate_results WHERE strategy_id=%s '
                                                        'ORDER BY gate, at DESC', (str(v['strategy_id']),)).fetchall()}
    runs = [store.clean(r) for r in db.execute("""SELECT d.id, d.version, d.mode, d.status, d.weight, d.pilot, d.pipeline, i.symbol, a.code AS account_code, m.health, m.decay
                                                  FROM cfg_deployments d JOIN cfg_instruments i ON i.id=d.instrument_id JOIN cfg_accounts a ON a.id=d.account_id
                                                  LEFT JOIN si_live_metrics m ON m.deployment_id=d.id WHERE d.strategy_id=%s AND d.status <> 'ENDED'
                                                  ORDER BY d.created_at""", (str(v['strategy_id']),)).fetchall()]
    from ..stratintel import readiness as _readiness
    ready = _readiness.answer(db, v['strategy_id']) if case else None   # 1.49.0: the same answer as every other screen
    return {'version': store.clean(v), 'definition': d.model_dump(mode='json'), 'hash': h, 'views': defn.views(d), 'editable': v['state'] == 'DRAFT' and v['strategy_status'] != 'ARCHIVED', 'strategy_status': v['strategy_status'],   # 1.37.0: archived = read-only
            'tested': tested, 'revisions': revs, 'versions': versions, 'trials': research.trials(db, v['strategy_id']),
            'case': store.clean(case) if case else None, 'gates': gates, 'runs': runs,
            'next_action': ready['next_step'] if ready else None, 'readiness': ready, 'gate_states': ready['gates'] if ready else None,
            'protect': defn.protect(d)}


# ---------- save ----------

class SaveIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    definition: defn.Definition
    view: Literal['GUIDED', 'RULES', 'GRAPH', 'CODE', 'OPTIONS', 'ASSISTANT', 'IMPORT'] = 'CODE'
    note: str = Field('', max_length=500)
    version: int = Field(ge=1, description="The strategy version's row version you edited (optimistic lock)")


def save_definition(actor: str, roles: frozenset, version_id: UUID, data: SaveIn) -> dict:
    from .. import strategy_registry as reg
    d = data.definition
    algorithm, params = defn.compose(d)
    with store.transaction('read') as db:
        v = db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s', (str(version_id),)).fetchone()
        if not v:
            raise HTTPException(404, 'Strategy version not found.')
        if v['state'] != 'DRAFT':
            raise HTTPException(422, 'Only a DRAFT version is edited; make the next version to change an approved one.')
    after = reg.update_version(version_id, {'version': data.version, 'algorithm': algorithm, 'parameters': params,
                                            'notes': (data.note or v['notes'] or '')[:2000]}, Response(), _user(actor, roles))
    with store.transaction('write') as db:
        s = db.execute('SELECT * FROM cfg_strategies WHERE id=%s FOR UPDATE', (str(v['strategy_id']),)).fetchone()
        want = list(d.universe.applies_to or [])
        if sorted(want) != sorted(list(s['applies_to'] or [])):
            applies = reg._applies(db, want or None)
            new = db.execute('UPDATE cfg_strategies SET applies_to=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *',
                             (applies, str(s['id']))).fetchone()
            store.audit(db, actor, 'UPDATE', 'strategy', s['id'], store.clean(dict(s)), store.clean(dict(new)), 'universe changed in Strategy Studio')
        v2 = dict(db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s', (str(version_id),)).fetchone())
        h = defn.store(db, v2, d)
        n = _revision(db, version_id, d, h, data.view, data.note, actor)
        store.audit(db, actor, 'SAVE_STUDIO_DEFINITION', 'strategy version', version_id, None, {'revision': n, 'hash': h, 'view': data.view}, data.note)
    return {'version': after, 'hash': h, 'revision': n}


def next_version(actor: str, roles: frozenset, version_id: UUID, note: str) -> dict:
    from .. import strategy_registry as reg
    with store.transaction('read') as db:
        v = db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s', (str(version_id),)).fetchone()
        if not v:
            raise HTTPException(404, 'Strategy version not found.')
        d = defn.from_version(db, dict(v))
    params = dict(v['parameters'])
    for k in ('definition', 'graph_hash'):   # re-pinned from the approved graph by the registry
        if v['algorithm'] == 'GRAPH':
            params.pop(k, None)
    new = reg.create_version(v['strategy_id'], {'algorithm': v['algorithm'], 'parameters': params, 'notes': f"from v{v['number']}: {note}"[:2000]},
                             Response(), _user(actor, roles))
    with store.transaction('write') as db:
        nv = dict(db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s', (new['id'],)).fetchone())
        h = defn.store(db, nv, d)
        _revision(db, nv['id'], d, h, 'IMPORT', f"copied from v{v['number']}", actor)
    return {'version': new, 'hash': h}


# ---------- preview / why per condition ----------

class PreviewIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: UUID | None = None
    broker_symbol: str | None = Field(None, max_length=64)
    bars: int = Field(200, ge=20, le=5000)
    definition: defn.Definition | None = None   # preview unsaved edits


def _conditions(params: dict, row: dict, prev: dict) -> list[dict]:
    from ..trading.algorithms import Condition, _holds, _value
    out = []
    for group in ('long_entry', 'long_exit', 'short_entry', 'short_exit'):
        for c in params.get(group) or []:
            cond = Condition.model_validate(c)
            a, x = row.get(cond.field), _value(cond.value, row)
            out.append({'group': group, 'rule': f'{cond.field} {cond.op.lower().replace("_", " ")} {cond.value}',
                        'left': None if a is None else round(float(a), 6), 'right': None if x is None else round(float(x), 6),
                        'holds': _holds(cond, row, prev)})
    return out


def preview(db, version_id: UUID, data: PreviewIn) -> dict:
    from ..intel import engine
    from ..trading import algorithms, backtest
    from . import research
    v = db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s', (str(version_id),)).fetchone()
    if not v:
        raise HTTPException(404, 'Strategy version not found.')
    v = dict(v)
    d = data.definition or defn.from_version(db, v)
    algorithm, params = defn.compose(d)
    if algorithm == 'GRAPH':
        params = {**v['parameters'], **{k: x for k, x in params.items() if k in ('timeframe', 'direction', 'allowed_regimes', 'blocked_volatility', 'confirm')}}
    from ..strategy_registry import validate_parameters
    params = validate_parameters(algorithm, params)
    account, symbol = (str(data.account_id), data.broker_symbol) if data.account_id and data.broker_symbol else research._source(db, d, v)
    tf = params['timeframe']
    need = data.bars + algorithms.warmup(algorithm, params)
    now = d.test_settings.range_to or datetime.now(timezone.utc)   # the end of a fixed test window, else now
    bars, source = backtest.load_bars(db, account, symbol, tf, now - timedelta(minutes=engine.MINUTES[tf] * need * 3), now)
    bars = bars[-need:]
    if len(bars) < 20:
        raise HTTPException(409, f'Only {len(bars)} closed {tf} bars of {symbol}: collect more data or choose another source.')
    custom = [x for x in engine.custom_definitions() if tf in (x.get('timeframes') or engine.TIMEFRAMES)]
    market = engine.market_of(db, account, symbol)
    rows = engine.features(bars, tf, custom, market)
    from . import context
    rows = context.enrich(db, account, symbol, bars, rows, tf, market)
    walk = algorithms.run(algorithm, params, bars, rows)
    out = []
    start = max(1, len(bars) - data.bars)
    for i in range(start, len(bars)):
        item = {'bar_time': bars[i]['bar_time'].isoformat(), 'close': str(bars[i]['close']), 'target': walk[i]['target'],
                'change': walk[i]['change'], 'reason': walk[i]['reason']}
        if algorithm == 'RULES':
            item['conditions'] = _conditions(params, rows[i], rows[i - 1])
        out.append(item)
    changes = [x for x in out if x['change']]
    last = out[-1] if out else None
    nearest = None
    if algorithm == 'RULES' and last and last['target'] == 'FLAT':   # the entry group closest to holding on the last bar
        groups = {}
        for c in last['conditions']:
            if c['group'].endswith('entry'):
                groups.setdefault(c['group'], []).append(c)
        if groups:
            g, cs = max(groups.items(), key=lambda kv: sum(1 for c in kv[1] if c['holds']) / len(kv[1]))
            nearest = {'group': g, 'holding': sum(1 for c in cs if c['holds']), 'of': len(cs), 'missing': [c['rule'] for c in cs if not c['holds']]}
    return {'algorithm': algorithm, 'timeframe': tf, 'source': {'account_id': account, 'broker_symbol': symbol, 'bars_source': source},
            'bars': out, 'changes': len(changes), 'now': last, 'nearest_miss': nearest,
            'note': 'Closed bars only, the same algorithm code as the runtime and the backtest; conditions shown with their values on each bar.'}


# ---------- go live: the one run service ----------

class GoLiveIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    instrument_id: UUID
    account_id: UUID
    data_mapping_id: UUID
    mode: Literal['PAPER', 'BROKER'] = 'PAPER'
    run_as: Literal['NORMAL', 'SHADOW'] = 'NORMAL'     # SHADOW: decisions recorded, never ordered (a draft or a challenger)
    pilot_max_quantity: Decimal | None = Field(None, gt=0)
    pilot_max_loss: Decimal | None = Field(None, gt=0)
    timeframe: Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] | None = None
    sizing: dict | None = None
    pipeline: dict | None = None
    activate: bool = False
    reason: str = Field(min_length=5, max_length=500)


def go_live(actor: str, roles: frozenset, version_id: UUID, data: GoLiveIn, origin: str = 'STUDIO') -> dict:
    """Create the run (deployment) from the definition's defaults, through the registry: the same checks as Strategies ›
    Deployments. Activation, if asked, needs the Risk approver role and passes the 1.30.0 gates and every activation rule."""
    from .. import strategy_registry as reg
    with store.transaction('read') as db:
        v = db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s', (str(version_id),)).fetchone()
        if not v:
            raise HTTPException(404, 'Strategy version not found.')
        d = defn.from_version(db, dict(v))
    if data.run_as == 'SHADOW' and data.mode != 'PAPER':
        raise HTTPException(422, 'A shadow run is a paper run.')
    pipe = validate_pipeline(data.pipeline or {})   # before anything is created
    payload = {'strategy_id': str(v['strategy_id']), 'strategy_version_id': str(version_id), 'instrument_id': str(data.instrument_id),
               'account_id': str(data.account_id), 'data_mapping_id': str(data.data_mapping_id), 'mode': data.mode, 'timeframe': data.timeframe,
               'note': f'Strategy Studio: {data.reason}'[:1000], 'role': 'SHADOW' if data.run_as == 'SHADOW' else 'RUN', 'origin': origin}
    sizing = data.sizing or d.sizing
    if sizing:
        payload['sizing'] = sizing
    if defn.protect(d):
        payload['protect'] = defn.protect(d)
    user = _user(actor, roles)
    dep = reg.create_deployment(payload, Response(), user)
    with store.transaction('write') as db:
        db.execute('UPDATE cfg_deployments SET pipeline=%s WHERE id=%s', (Jsonb(pipe), dep['id']))
    applied = {'execution': None, 'risk': []}
    if d.execution and data.run_as != 'SHADOW':   # 1.32.0 (SI-8): the strategy's execution layer becomes the run's hand-off policy
        applied['execution'] = apply_execution(actor, dep['id'], d.execution, data.reason)
    if d.risk:   # 1.32.0 (SI-8): the strategy's risk layer becomes STRATEGY-scope risk limits (tightening applies, loosening asks a second person)
        applied['risk'] = apply_risk(actor, v['strategy_id'], d.risk, data.reason)
    if data.pilot_max_quantity or data.pilot_max_loss:
        from ..trading_api import deployment_pilot
        deployment_pilot(dep['id'], {'max_quantity': str(data.pilot_max_quantity) if data.pilot_max_quantity else None,
                                     'max_loss': str(data.pilot_max_loss) if data.pilot_max_loss else None, 'reason': data.reason}, user)
    activated = None
    if data.activate:
        with store.transaction('read') as db:
            row = db.execute('SELECT version FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone()
        activated = reg.transition(dep['id'], 'activate', {'version': row['version'], 'reason': data.reason}, Response(), user)
    with store.transaction('read') as db:
        final = store.clean(db.execute('SELECT * FROM cfg_deployments WHERE id=%s', (dep['id'],)).fetchone())
    return {'deployment': final, 'activated': bool(activated), 'applied': applied}


EXEC_KEYS = ('handoff', 'order_type', 'limit_mode', 'limit_offset_ticks', 'time_in_force', 'approval_minutes')


def apply_execution(actor: str, deployment_id, execution: dict, reason: str) -> dict:
    from ..trading import handoff
    pol = {k: v for k, v in execution.items() if k in EXEC_KEYS}
    if not pol:
        return {'skipped': f"no hand-off fields in the execution layer ({', '.join(EXEC_KEYS)})"}
    with store.transaction('read') as db:
        ver = db.execute('SELECT version FROM cfg_deployments WHERE id=%s', (str(deployment_id),)).fetchone()['version']
    out = handoff.set_policy(actor, deployment_id, handoff.PolicyIn(**pol, version=ver, reason=f'strategy execution layer: {reason}'[:500]))
    return {k: out.get('execution', {}).get(k) for k in pol} if isinstance(out, dict) else pol


def apply_risk(actor: str, strategy_id, risk: dict, reason: str) -> list[dict]:
    """Each {kind: value} of the risk layer as a STRATEGY limit: created if missing, changed if different. A loosening on a
    live account goes to a second person (the risk module's four-eyes); nothing here bypasses it."""
    from ..trading import risk as rk
    kinds = set(rk.LimitIn.model_fields['kind'].annotation.__args__)
    out = []
    for kind, value in risk.items():
        if kind not in kinds or isinstance(value, (dict, list)):
            out.append({'kind': kind, 'result': 'skipped: not a strategy limit kind'})
            continue
        with store.transaction('read') as db:
            cur = db.execute("SELECT id, value, version FROM risk_limits WHERE scope='STRATEGY' AND target_id=%s AND kind=%s ORDER BY created_at LIMIT 1",
                             (str(strategy_id), kind)).fetchone()
        try:
            data = rk.LimitIn(scope='STRATEGY', target_id=strategy_id, kind=kind, value=Decimal(str(value)), note='from the strategy definition',
                              reason=f'strategy risk layer: {reason}'[:500])
            if not cur:
                rk.save_limit(actor, data)
                out.append({'kind': kind, 'result': 'created', 'value': str(value)})
            elif Decimal(str(cur['value'])) != Decimal(str(value)):
                r = rk.save_limit(actor, data, cur['id'], cur['version'])
                out.append({'kind': kind, 'result': 'pending second person' if isinstance(r, dict) and r.get('status') == 'PENDING' else 'updated',
                            'value': str(value)})
            else:
                out.append({'kind': kind, 'result': 'unchanged'})
        except HTTPException as exc:
            out.append({'kind': kind, 'result': f'refused: {exc.detail}'})
    return out


def validate_pipeline(p: dict) -> dict:
    out = dict(PIPELINE_DEFAULT)
    for k, val in (p or {}).items():
        if k not in PIPELINE_STAGES:
            raise HTTPException(422, f'Unknown pipeline stage {k}; stages: {", ".join(PIPELINE_STAGES)}.')
        if val not in ('ON', 'ADVISORY', 'OFF'):
            raise HTTPException(422, f'{k}: ON, ADVISORY or OFF.')
        if k in LOCKED and val != LOCKED[k]:
            raise HTTPException(422, f'{k} is always ON: risk can always block, and the logic is the strategy.')
        out[k] = val
    return out


def set_pipeline(actor: str, deployment_id: UUID, pipeline: dict, reason: str) -> dict:
    with store.transaction('write') as db:
        before = db.execute('SELECT * FROM cfg_deployments WHERE id=%s FOR UPDATE', (str(deployment_id),)).fetchone()
        if not before:
            raise HTTPException(404, 'Deployment not found.')
        pipe = validate_pipeline(pipeline)
        after = db.execute('UPDATE cfg_deployments SET pipeline=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *',
                           (Jsonb(pipe), str(deployment_id))).fetchone()
        store.audit(db, actor, 'UPDATE_DECISION_PIPELINE', 'deployment', deployment_id, {'pipeline': before['pipeline']}, {'pipeline': pipe}, reason)
        return store.clean(after)


def pipeline_of(dep: dict) -> dict:
    return {**PIPELINE_DEFAULT, **(dep.get('pipeline') or {}), **LOCKED}


# ---------- overrides (SI-27) ----------

class OverrideIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    deployment_id: UUID
    kind: Literal['WEIGHT', 'PAUSE', 'NOTE']
    weight: Decimal | None = Field(None, gt=0, le=100)
    hours: int = Field(24, ge=1, le=24 * 30)
    reason: str = Field(min_length=5, max_length=500)


def override(actor: str, data: OverrideIn) -> dict:
    from ..stratintel import cases
    from ..stratintel import settings as sis
    with store.transaction('write') as db:
        max_h = int(sis.get(db).get('override_max_hours', 24 * 30))
        if data.hours > max_h:
            raise HTTPException(422, f'An override lasts at most {max_h} hours.')
        d = db.execute('SELECT * FROM cfg_deployments WHERE id=%s FOR UPDATE', (str(data.deployment_id),)).fetchone()
        if not d:
            raise HTTPException(404, 'Deployment not found.')
        if db.execute("SELECT 1 FROM si_overrides WHERE deployment_id=%s AND status='ACTIVE' AND kind=%s", (str(d['id']), data.kind)).fetchone():
            raise HTTPException(409, f'An active {data.kind.lower()} override exists: end it first.')
        previous, value = {}, {}
        if data.kind == 'WEIGHT':
            if data.weight is None:
                raise HTTPException(422, 'Give the weight.')
            if d['mode'] == 'BROKER' and data.weight > Decimal(d['weight']):
                raise HTTPException(409, 'Raising a real-money run by override is refused: use the strategy portfolio (four-eyes) or the deployment.')
            previous, value = {'weight': str(d['weight'])}, {'weight': str(data.weight)}
            db.execute('UPDATE cfg_deployments SET weight=%s, version=version+1, updated_at=now() WHERE id=%s', (data.weight, str(d['id'])))
        elif data.kind == 'PAUSE':
            if d['status'] != 'ACTIVE':
                raise HTTPException(409, 'Only an active run can be paused by override.')
            previous, value = {'status': 'ACTIVE'}, {'status': 'PAUSED'}
            db.execute("UPDATE cfg_deployments SET status='PAUSED', version=version+1, updated_at=now() WHERE id=%s", (str(d['id']),))
        row = db.execute("""INSERT INTO si_overrides(id, deployment_id, kind, value, previous, reason, created_by, expires_at)
                            VALUES (%s,%s,%s,%s,%s,%s,%s, now() + make_interval(hours => %s)) RETURNING *""",
                         (uuid4(), str(d['id']), data.kind, Jsonb(value), Jsonb(previous), data.reason, actor, data.hours)).fetchone()
        store.audit(db, actor, 'CREATE_OVERRIDE', 'deployment', d['id'], previous, value, data.reason)
        cases.event(db, d['strategy_id'], 'NOTE', actor, f'override {data.kind.lower()} for {data.hours} h: {data.reason}', data={'override_id': str(row['id'])})
        return store.clean(row)


def _undo(db, o: dict, actor: str, status: str) -> None:
    d = db.execute('SELECT * FROM cfg_deployments WHERE id=%s FOR UPDATE', (str(o['deployment_id']),)).fetchone()
    if d and o['kind'] == 'WEIGHT' and Decimal(str(d['weight'])) == Decimal(str(o['value'].get('weight'))):
        db.execute('UPDATE cfg_deployments SET weight=%s, version=version+1, updated_at=now() WHERE id=%s', (Decimal(o['previous']['weight']), str(d['id'])))
    if d and o['kind'] == 'PAUSE' and d['status'] == 'PAUSED':
        # never resumed automatically: the run stays paused and the owner is told (resuming is an activation by a Risk approver)
        from ..stratintel import cases
        cases.event(db, d['strategy_id'], 'NOTE', actor, 'pause override ended: the run stays paused until a Risk approver activates it')
    db.execute('UPDATE si_overrides SET status=%s, ended_at=now(), ended_by=%s WHERE id=%s', (status, actor, str(o['id'])))
    store.audit(db, actor, 'END_OVERRIDE' if status == 'ENDED' else 'EXPIRE_OVERRIDE', 'deployment', o['deployment_id'], o['value'], o['previous'], o['reason'])


def end_override(actor: str, override_id: UUID) -> dict:
    with store.transaction('write') as db:
        o = db.execute("SELECT * FROM si_overrides WHERE id=%s AND status='ACTIVE' FOR UPDATE", (str(override_id),)).fetchone()
        if not o:
            raise HTTPException(404, 'No active override with that id.')
        _undo(db, dict(o), actor, 'ENDED')
        return store.clean(db.execute('SELECT * FROM si_overrides WHERE id=%s', (str(override_id),)).fetchone())


def expire_due(db, actor: str = 'strategy-monitor') -> int:
    rows = db.execute("SELECT * FROM si_overrides WHERE status='ACTIVE' AND expires_at <= now() FOR UPDATE").fetchall()
    for o in rows:
        _undo(db, dict(o), actor, 'EXPIRED')
    return len(rows)


def overrides(db) -> list[dict]:
    return [store.clean(r) for r in db.execute("""SELECT o.*, s.code, i.symbol FROM si_overrides o JOIN cfg_deployments d ON d.id=o.deployment_id
                                                  JOIN cfg_strategies s ON s.id=d.strategy_id JOIN cfg_instruments i ON i.id=d.instrument_id
                                                  ORDER BY o.created_at DESC LIMIT 200""").fetchall()]


# ---------- desks as groups of runs (SI-5) ----------

def groups(db) -> list[dict]:
    """Every desk (My Workspaces) with the runs it owns — a desk is a named group of deployments; runs outside a desk are
    listed as 'Strategy Studio and Strategies'."""
    out = []
    try:
        desks = db.execute('SELECT id, name FROM ws_workspaces ORDER BY name').fetchall()
    except Exception:  # noqa: BLE001 - desks are optional
        desks = []
    owned = set()
    for w in desks:
        runs = db.execute("""SELECT d.id, d.mode, d.status, s.code, i.symbol, a.code AS account_code FROM ws_runs r JOIN cfg_deployments d ON d.id=r.deployment_id
                             JOIN cfg_strategies s ON s.id=d.strategy_id JOIN cfg_instruments i ON i.id=d.instrument_id JOIN cfg_accounts a ON a.id=d.account_id
                             WHERE r.workspace_id=%s AND d.status <> 'ENDED'""", (str(w['id']),)).fetchall()
        owned |= {str(r['id']) for r in runs}
        out.append({'group': w['name'], 'desk_id': str(w['id']), 'runs': [store.clean(r) for r in runs]})
    rest = db.execute("""SELECT d.id, d.mode, d.status, s.code, i.symbol, a.code AS account_code FROM cfg_deployments d JOIN cfg_strategies s ON s.id=d.strategy_id
                         JOIN cfg_instruments i ON i.id=d.instrument_id JOIN cfg_accounts a ON a.id=d.account_id WHERE d.status <> 'ENDED' ORDER BY s.code""").fetchall()
    out.append({'group': 'Strategy Studio and Strategies', 'desk_id': None, 'runs': [store.clean(r) for r in rest if str(r['id']) not in owned]})
    return out


# ---------- F&O contract rule (U5) ----------

def resolve_contract(db, rule: defn.ContractRule, forward: Decimal | None = None) -> dict:
    """The contract a rule points at today, from the instrument master (read-only). The runtime trades the deployment's
    instrument; when this differs from it a roll is due (1.32.0: studio.rolls rolls a flat paper run by itself and proposes
    every other roll to a person)."""
    kind = 'FUTURE' if rule.instrument == 'FUTURE' else 'OPTION'
    rows = db.execute("""SELECT id, symbol, expiry, strike, option_type, lot_size FROM cfg_instruments WHERE underlying=%s AND asset_class=%s
                         AND expiry >= current_date + %s AND (%s = 'FUTURE' OR option_type=%s) ORDER BY expiry, strike""",
                      (rule.underlying, kind, rule.roll_days_before_expiry, kind, rule.instrument)).fetchall()
    if not rows:
        return {'found': False, 'detail': f'No {rule.instrument} contracts of {rule.underlying} in the instrument master (sync the broker catalogue).'}
    expiries = sorted({r['expiry'] for r in rows})
    monthly = [e for e in expiries if not any(x.month == e.month and x > e for x in expiries)]
    pick = {'NEAREST_WEEKLY': expiries[0], 'NEAREST_MONTHLY': (monthly or expiries)[0],
            'NEXT_MONTHLY': (monthly[1:] or monthly or expiries)[0]}[rule.expiry]
    cands = [r for r in rows if r['expiry'] == pick]
    if kind == 'OPTION' and forward is not None:
        strikes = sorted({Decimal(r['strike']) for r in cands if r['strike'] is not None})
        if strikes:
            atm = min(strikes, key=lambda k: abs(k - forward))
            i = strikes.index(atm) + (rule.offset_steps if rule.strike == 'OFFSET_STEPS' else 0)
            k = strikes[max(0, min(len(strikes) - 1, i))]
            cands = [r for r in cands if r['strike'] is not None and Decimal(r['strike']) == k] or cands
    r = cands[0]
    return {'found': True, 'instrument': store.clean(r), 'expiry': str(pick),
            'note': 'Resolved from the instrument master now; a roll is a new run on the next contract (automatic for a flat paper run, a person decides otherwise).'}
