"""Workspace control desks: one shared, owner-held workspace that runs Input → Processing → Output with Start/Pause/Stop.

Why it exists: My Workspace could save a layout and launch a read-only scan, but it could not run anything, and two desks
could drive the same strategy on the same account. A control desk turns its settings into runs (deployments), starts,
pauses and stops only those runs, and shows what they did.
Purpose: Config (input sources, instruments, timeframes; processing strategies, sizing, protection; output environment,
hand-off, accounts, order type, stop policy); plan() — the runs the config implies and every check, each with why and a
fix; start() — create runs it owns and/or adopt existing deployments the operator confirmed; pause / resume / stop with
the desk's stop policy (keep, cancel working orders, close its positions — the last asks to confirm); emergency stop
through scoped kill switches; changes to a running desk are staged, reviewed and applied; results per desk; a saved
per-user layout can be imported. 0.72.0: Observe runs a draft version as a shadow (recorded, never ordered); pipeline()
and promote() show each desk strategy's stage and run its next step (backtest on the desk's bars, approval under the
Strategies rules); the plan's readiness names scoped kill switches, accounts without limits and a missing alert channel.
0.75.0: pairs outside a strategy's `applies_to` are left out of the plan with a warning.
Responsibilities: one controller per deployment (database unique index); the same activation rules as Strategies
(Risk approver; structural blockers hold a run; on LIVE a different person starts than the one who last changed the
config); every deployment change and the desk change audited in the same transaction.
Must never: send, modify or cancel an order itself (cancels and closes go through trading.oms, which runs the risk check);
resend or cancel an order whose outcome is UNKNOWN (it is listed for resolution instead); turn on LIVE or DEMO order
sending (cfg_execution_controls is read, never written); touch a run it only watches or a run another desk controls.
Dependencies: config_store, strategy_registry (deployment readiness), trading.oms, trading.risk, trading.handoff,
trading.workspaces (timeframes and saved layouts), strategy_studio / strategy_scan_runs (the test run).
Consumers: trading_api (/api/trading/desks/*), the My Workspaces UI.
Architectural position: a workspace layer over Stages 3–8; feeds, engines, risk and brokers stay shared.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .. import config_store as store
from ..strategy_registry import Protect, Sizing, _deployment as registry_deployment
from . import handoff, oms, risk
from .decision import DecisionCfg, ai_status
from .ideas import Selection
from .workspaces import Layouts, PREF_KEY, Timeframe

Environment = Literal['OBSERVE', 'PAPER', 'DEMO', 'LIVE']
Handoff = Literal['SIGNAL_ONLY', 'APPROVE', 'AUTO']
StopPolicy = Literal['KEEP', 'CANCEL_ORDERS', 'CLOSE_POSITIONS']
Template = Literal['CUSTOM', 'INSTRUMENT', 'SCANNER', 'MULTI_STRATEGY', 'ACCOUNT', 'RESEARCH', 'EXECUTION', 'OPTIONS']
STRUCTURAL = ('STRATEGY_RETIRED', 'VERSION_NOT_APPROVED', 'INSTRUMENT_INACTIVE', 'NO_TRADING_SYMBOL_ON_ACCOUNT_CONNECTION', 'PAPER_ACCOUNT_IS_SIMULATED',
              'DATA_SOURCE_INACTIVE')
CONTROL = ('OWNED', 'ADOPTED')
HEALTH_OK = ('LIVE', 'CLOSED', 'WAITING')
HEALTH_FAIL = ('INVALID_SYMBOL', 'ERROR')
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


from ..fno.options_engine import Settings as OptionsSettings   # noqa: E402 - the Options desk's processing settings


class InputCfg(_Strict):
    sources: list[UUID] = Field(default_factory=list, max_length=10)        # data connections, first = primary
    instruments: list[UUID] = Field(default_factory=list, max_length=200)
    timeframes: list[Timeframe] = Field(default_factory=list, max_length=10)  # empty: any strategy timeframe
    # 0.82.0: an instrument pinned to one data connection (its prices come only from there: no fall-back to the others).
    # Not pinned: the first chosen source that carries it. A pinned connection need not be in `sources`.
    pins: dict[UUID, UUID] = Field(default_factory=dict, max_length=200)


ConfirmTf = Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1']
RANK = {'OBSERVE': 0, 'PAPER': 1, 'DEMO': 2, 'LIVE': 3}


class StrategyPick(_Strict):
    strategy_id: UUID
    version_id: UUID | None = None   # None: the latest approved version
    # 0.80.0: other timeframes whose trend must agree before an entry. The strategy itself runs on its version's timeframe
    # (the one its backtest and paper evidence are for); another entry timeframe is another version.
    confirm: list[ConfirmTf] = Field(default_factory=list, max_length=4)

    @model_validator(mode='after')
    def _once(self) -> 'StrategyPick':
        if len(set(self.confirm)) != len(self.confirm):
            raise ValueError('Each confirmation timeframe can be chosen once.')
        return self


class ProcessingCfg(_Strict):
    strategies: list[StrategyPick] = Field(default_factory=list, max_length=100)
    sizing: Sizing = Field(default_factory=Sizing)
    protect: Protect = Field(default_factory=Protect)
    signal_expiry_bars: int = Field(2, ge=1, le=500)
    selection: Selection = Field(default_factory=Selection)   # 0.73.0: what to pass, which one, when, how much
    decision: DecisionCfg = Field(default_factory=DecisionCfg)  # 0.82.0: engine recipe, AI analyst, route to execution
    # 0.91.0 Options desk (India): underlyings, expiry rule, volatility view, structures, strikes, sizing, exits, gates
    options: OptionsSettings | None = None


class OutputCfg(_Strict):
    environment: Environment = 'OBSERVE'   # the highest of environments (kept for every reader of one environment)
    # 0.80.0: several environments at once. Each account runs in the highest chosen environment it can: a DEMO or LIVE
    # account in its own environment when chosen, else Paper, else Observe. Empty (older settings): [environment].
    environments: list[Environment] = Field(default_factory=list, max_length=4)
    handoff: Handoff = 'APPROVE'
    accounts: list[UUID] = Field(default_factory=list, max_length=20)
    order_type: Literal['MARKET', 'LIMIT'] = 'MARKET'
    approval_minutes: int = Field(10, ge=1, le=1440)
    stop_policy: StopPolicy = 'KEEP'

    @model_validator(mode='after')
    def _envs(self) -> 'OutputCfg':
        if len(set(self.environments)) != len(self.environments):
            raise ValueError('Each environment can be chosen once.')
        self.environments = sorted(self.environments or [self.environment], key=RANK.get)
        self.environment = self.environments[-1]
        return self


def env_for(envs: list[str], account_env: str | None) -> str | None:
    """The environment an account runs in: its own DEMO / LIVE when chosen, else Paper, else Observe; None: none fits."""
    if account_env in ('DEMO', 'LIVE') and account_env in envs:
        return account_env
    return next((e for e in ('PAPER', 'OBSERVE') if e in envs), None)


class Config(_Strict):
    input: InputCfg = Field(default_factory=InputCfg)
    processing: ProcessingCfg = Field(default_factory=ProcessingCfg)
    output: OutputCfg = Field(default_factory=OutputCfg)

    @model_validator(mode='after')
    def _unique(self) -> 'Config':
        for label, values in (('source', self.input.sources), ('instrument', self.input.instruments),
                              ('timeframe', self.input.timeframes), ('account', self.output.accounts),
                              ('strategy', [p.strategy_id for p in self.processing.strategies])):
            if len(set(values)) != len(values):
                raise ValueError(f'Each {label} can be chosen once.')
        return self


class DeskIn(_Strict):
    name: Name
    shared: bool = True
    template: Template = 'CUSTOM'
    config: Config = Field(default_factory=Config)


class DeskUpdate(DeskIn):
    version: int = Field(ge=1)


class StartIn(_Strict):
    version: int = Field(ge=1)
    adopt: list[UUID] = Field(default_factory=list, max_length=2000)   # existing deployments the operator confirmed to adopt
    reason: str = Field('Started from the workspace', min_length=5, max_length=500)


class ActIn(_Strict):
    version: int = Field(ge=1)
    reason: str = Field(min_length=5, max_length=500)


class StopIn(ActIn):
    policy: StopPolicy | None = None     # None: the desk's stop policy
    confirm_close: bool = False          # CLOSE_POSITIONS sends closing orders: asked again


def mode_of(env: str) -> str:
    return 'PAPER' if env in ('OBSERVE', 'PAPER') else 'BROKER'


def execution_of(out: OutputCfg, env: str | None = None) -> dict:
    return {**handoff.DEFAULT, 'handoff': 'SIGNAL_ONLY' if (env or out.environment) == 'OBSERVE' else out.handoff,
            'order_type': out.order_type, 'approval_minutes': out.approval_minutes}


# ---------- reading ----------

def _row(db, desk_id: UUID, user, lock: bool = False) -> dict:
    row = db.execute('SELECT * FROM ws_workspaces WHERE id=%s' + (' FOR UPDATE' if lock else ''), (str(desk_id),)).fetchone()
    if not row or (not row['shared'] and row['owner'] != user.username and not user.has('ADMIN')):
        raise HTTPException(404, 'Workspace not found.')
    return dict(row)


def _check_version(row: dict, version: int) -> None:
    if row['version'] != version:
        raise HTTPException(409, 'This workspace was changed by someone else. Reload it before acting.')


def _runs(db, desk_id) -> list[dict]:
    return [dict(r) for r in db.execute("""
        SELECT r.deployment_id, r.role, r.prior_status, r.added_by, r.added_at, d.status, d.mode, d.version,
               s.code AS strategy_code, v.number AS version_number, COALESCE(d.timeframe, v.parameters->>'timeframe') AS timeframe,
               i.symbol, a.code AS account_code, COALESCE(r.run_environment, CASE
                   WHEN d.mode='BROKER' AND (w.config->'output'->'environments' ? c.environment
                        OR w.config->'output'->>'environment'=c.environment) THEN c.environment
                   WHEN d.mode='PAPER' AND (w.config->'output'->'environments' ? 'PAPER'
                        OR w.config->'output'->>'environment'='PAPER') THEN 'PAPER'
                   WHEN d.mode='PAPER' AND (w.config->'output'->'environments' ? 'OBSERVE'
                        OR w.config->'output'->>'environment'='OBSERVE') THEN 'OBSERVE' END) AS environment,
               c.environment AS account_environment, r.activation_hold, COALESCE(d.execution->>'handoff', 'AUTO') AS handoff,
               t.last_run_at, t.last_error, t.last_bar_time, t.last_evaluation
        FROM ws_runs r JOIN ws_workspaces w ON w.id=r.workspace_id
        JOIN cfg_deployments d ON d.id=r.deployment_id JOIN cfg_strategies s ON s.id=d.strategy_id
        JOIN cfg_strategy_versions v ON v.id=d.strategy_version_id JOIN cfg_instruments i ON i.id=d.instrument_id
        JOIN cfg_accounts a ON a.id=d.account_id JOIN cfg_connections c ON c.id=a.connection_id
        LEFT JOIN tr_runtime_state t ON t.deployment_id=d.id
        WHERE r.workspace_id=%s ORDER BY s.code, i.symbol, a.code""", (str(desk_id),)).fetchall()]


def _summary(db, desk_ids: list) -> dict:
    """Today's figures and what needs attention, per desk, from its runs (controlled and watched)."""
    if not desk_ids:
        return {}
    day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = db.execute("""
        SELECT r.workspace_id,
               count(*) FILTER (WHERE r.role IN ('OWNED','ADOPTED')) AS controlled,
               count(*) FILTER (WHERE r.role='WATCH') AS watched,
               count(*) FILTER (WHERE r.role IN ('OWNED','ADOPTED') AND d.status='ACTIVE') AS active,
               count(*) FILTER (WHERE r.role IN ('OWNED','ADOPTED') AND d.status <> 'ACTIVE' AND r.activation_hold IS NOT NULL) AS held,
               count(*) FILTER (WHERE t.last_error IS NOT NULL AND t.last_error <> '') AS errors,
               (SELECT count(*) FROM tr_signals s WHERE s.deployment_id = ANY(array_agg(r.deployment_id)) AND s.created_at >= %s) AS signals_today,
               (SELECT count(*) FROM oms_orders o WHERE o.deployment_id = ANY(array_agg(r.deployment_id)) AND o.created_at >= %s) AS orders_today,
               (SELECT count(*) FROM tr_intents x WHERE x.deployment_id = ANY(array_agg(r.deployment_id)) AND x.outcome='PENDING') AS approvals_waiting,
               (SELECT count(*) FROM oms_orders o WHERE o.deployment_id = ANY(array_agg(r.deployment_id)) AND o.state='UNKNOWN') AS unknown_orders,
               (SELECT count(*) FROM pf_positions p WHERE p.deployment_id = ANY(array_agg(r.deployment_id)) AND p.quantity <> 0) AS open_positions
        FROM ws_runs r JOIN cfg_deployments d ON d.id=r.deployment_id LEFT JOIN tr_runtime_state t ON t.deployment_id=d.id
        WHERE r.workspace_id = ANY(%s) GROUP BY r.workspace_id""", (day, day, [str(i) for i in desk_ids])).fetchall()
    return {str(r['workspace_id']): store.clean(dict(r)) for r in rows}


def public(db, row: dict, summary: dict | None = None) -> dict:
    s = summary if summary is not None else _summary(db, [row['id']]).get(str(row['id']), {})
    attention = []
    if s.get('unknown_orders'):
        attention.append(f"{s['unknown_orders']} order(s) with an unknown outcome: resolve them in Execution")
    if s.get('approvals_waiting'):
        attention.append(f"{s['approvals_waiting']} decision(s) waiting for approval")
    if s.get('errors'):
        attention.append(f"{s['errors']} run(s) reported an error")
    if row['staged']:
        attention.append('Changes are staged: review and apply')
    run_state = row['state']
    if run_state == 'RUNNING' and s.get('active', 0) < s.get('controlled', 0):
        run_state = 'PARTIAL' if s.get('active') else 'HELD'
        attention.append(f"{s['controlled'] - s.get('active', 0)} controlled run(s) inactive. Review the Runs tab.")
    elif run_state == 'PAUSED' and s.get('held'):
        run_state = 'HELD'
        attention.append(f"{s['held']} controlled run(s) held. Review the Runs tab.")
    return {**store.clean(row), 'run_state': run_state, 'summary': s, 'attention': attention}


def listing(db, user) -> list[dict]:
    rows = [dict(r) for r in db.execute('SELECT * FROM ws_workspaces WHERE shared OR owner=%s OR %s ORDER BY name, created_at',
                                         (user.username, user.has('ADMIN'))).fetchall()]
    sums = _summary(db, [r['id'] for r in rows])
    return [public(db, r, sums.get(str(r['id']), {})) for r in rows]


def detail(db, desk_id: UUID, user) -> dict:
    row = _row(db, desk_id, user)
    return {**public(db, row), 'runs': [store.clean(r) for r in _runs(db, desk_id)]}


def catalogue(db) -> dict:
    """Everything a desk can choose from, with the facts its choices depend on."""
    return {
        'sources': [store.clean(dict(r)) for r in db.execute(
            """SELECT c.id, c.code, c.name, c.environment, c.purpose, c.status, p.code AS provider_code FROM cfg_connections c
               JOIN cfg_providers p ON p.id=c.provider_id WHERE c.purpose IN ('MARKET_DATA','BOTH') ORDER BY c.code""").fetchall()],
        'instruments': [store.clean(dict(r)) for r in db.execute(
            "SELECT id, symbol, name, asset_class, status FROM cfg_instruments ORDER BY symbol").fetchall()],
        'strategies': [store.clean(dict(r)) for r in db.execute(
            """SELECT s.id, s.code, s.name, s.status, s.applies_to, v.id AS approved_version_id, v.number AS approved_version,
                      v.parameters->>'timeframe' AS timeframe, v.algorithm,
                      (SELECT json_agg(json_build_object('id', x.id, 'number', x.number, 'state', x.state, 'timeframe', x.parameters->>'timeframe')
                                       ORDER BY x.number DESC) FROM cfg_strategy_versions x WHERE x.strategy_id=s.id AND x.state <> 'RETIRED') AS versions
               FROM cfg_strategies s LEFT JOIN LATERAL (SELECT id, number, parameters, algorithm FROM cfg_strategy_versions
                    WHERE strategy_id=s.id AND state='APPROVED' ORDER BY number DESC LIMIT 1) v ON true
               ORDER BY s.code""").fetchall()],
        'accounts': [store.clean(dict(r)) for r in db.execute(
            """SELECT a.id, a.code, a.name, a.status, a.trading_permission, c.code AS connection_code, c.environment, c.purpose
               FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id ORDER BY a.code""").fetchall()],
        'controls': {k: {'trading_enabled': v['trading_enabled']} for k, v in store.execution_controls(db).items()},
        # 0.82.0: which connections carry each instrument's prices (for "from any source" or "pinned to one"), and the AI analyst
        'feeds': {str(r['instrument_id']): r['connections'] for r in db.execute(
            """SELECT instrument_id, json_agg(DISTINCT connection_id) AS connections FROM cfg_symbol_mappings
               WHERE usage IN ('MARKET_DATA','BOTH') AND status='ACTIVE' GROUP BY instrument_id""").fetchall()},
        'ai': ai_status(),
    }


class LibraryStrategyIn(_Strict):
    kind: str = Field(min_length=2, max_length=40, pattern=r'^[A-Z0-9_]+$')
    timeframe: Timeframe


def library_strategy(db, user, data: LibraryStrategyIn) -> dict:
    """0.71.2: a strategy-library signal as a desk strategy. Reuses LIB_<FORMULA>_<TF> when it exists, else creates it with a
    DRAFT SIGNAL_BLEND version of that one formula (validated like any version: SIGNAL role, collected data, a value on the
    timeframe), audited in this transaction. It runs on a desk only after a Risk approver approves the version, as every strategy."""
    from ..strategy_registry import validate_parameters
    from . import strategy_lib
    code = f'LIB_{data.kind}_{data.timeframe}'
    row = db.execute('SELECT * FROM cfg_strategies WHERE code=%s', (code,)).fetchone()
    if row:
        if row['status'] != 'ACTIVE':
            raise HTTPException(422, f'{code} is retired: reactivate it in Strategies to use it again.')
        return {**store.clean(row), 'created': False}
    e = strategy_lib.get(data.kind)
    parameters = validate_parameters('SIGNAL_BLEND', {'timeframe': data.timeframe, 'components': [{'kind': data.kind, 'weight': 1}], 'entry': 40, 'exit': 10})
    row = db.execute('INSERT INTO cfg_strategies(id, code, name, description, status) VALUES (%s,%s,%s,%s,%s) RETURNING *',
                     (uuid4(), code, f"{e['no']}. {e['label']} ({data.timeframe})", f"Strategy library: {e['equation']}"[:1000], 'ACTIVE')).fetchone()
    store.audit(db, user.username, 'CREATE', 'strategy', row['id'], None, row, 'Added to a workspace desk from the strategy library')
    ver = db.execute('INSERT INTO cfg_strategy_versions(id, strategy_id, number, algorithm, parameters, notes, created_by) '
                     "VALUES (%s,%s,1,'SIGNAL_BLEND',%s,%s,%s) RETURNING *",
                     (uuid4(), row['id'], Jsonb(parameters), f"From the strategy library: {e['no']}. {e['label']}", user.username)).fetchone()
    store.audit(db, user.username, 'CREATE', 'strategy version', ver['id'], None, ver, 'Draft from the strategy library')
    return {**store.clean(row), 'created': True}


class EngineStrategyIn(_Strict):
    """0.82.0: the engine's chosen signals as a strategy that originates entries itself (after backtest and approval)."""
    name: str = Field(min_length=3, max_length=80)
    timeframe: Timeframe = 'H1'
    components: list[dict] = Field(min_length=1, max_length=12)   # [{kind, weight}] from the strategy library
    entry: float = Field(40, gt=0, le=100)
    exit: float = Field(10, ge=0, lt=100)


def engine_strategy(db, user, data: EngineStrategyIn) -> dict:
    """A desk engine's signal blend as a governed strategy: created with a DRAFT SIGNAL_BLEND version (validated like any
    version), audited; it originates orders only once backtested and approved, as every strategy (model governance)."""
    from ..strategy_registry import validate_parameters
    parameters = validate_parameters('SIGNAL_BLEND', {'timeframe': data.timeframe, 'entry': data.entry, 'exit': data.exit,
                                                      'components': [{'kind': c.get('kind'), 'weight': c.get('weight', 1)} for c in data.components]})
    digest = hashlib.sha256(json.dumps(parameters, sort_keys=True, default=str).encode()).hexdigest()[:6].upper()
    code = f'ENG_{digest}_{data.timeframe}'
    row = db.execute('SELECT * FROM cfg_strategies WHERE code=%s', (code,)).fetchone()
    if row:
        return {**store.clean(row), 'created': False}
    row = db.execute('INSERT INTO cfg_strategies(id, code, name, description, status) VALUES (%s,%s,%s,%s,%s) RETURNING *',
                     (uuid4(), code, data.name, 'Decision engine signal blend: ' + ', '.join(f"{c['kind']}×{c['weight']}" for c in parameters['components']),
                      'ACTIVE')).fetchone()
    store.audit(db, user.username, 'CREATE', 'strategy', row['id'], None, row, 'Created from a desk decision engine')
    ver = db.execute("INSERT INTO cfg_strategy_versions(id, strategy_id, number, algorithm, parameters, notes, created_by) "
                     "VALUES (%s,%s,1,'SIGNAL_BLEND',%s,%s,%s) RETURNING *",
                     (uuid4(), row['id'], Jsonb(parameters), 'Draft from a desk decision engine', user.username)).fetchone()
    store.audit(db, user.username, 'CREATE', 'strategy version', ver['id'], None, ver, 'Draft from a desk decision engine')
    return {**store.clean(row), 'created': True}


# ---------- the strategy pipeline (0.72.0): draft → backtest → evidence → approved, from the desk ----------

class PromoteIn(_Strict):
    strategy_id: UUID
    step: Literal['BACKTEST', 'APPROVE']
    days: int | None = Field(None, ge=1, le=3650)            # BACKTEST: history window; None = the evidence profile's minimum
    spread_ticks: int = Field(0, ge=0, le=100000)            # BACKTEST: costs charged (the profile may require them)
    commission_per_lot: Decimal = Field(Decimal(0), ge=0, max_digits=20, decimal_places=6)
    version: int | None = Field(None, ge=1)                  # APPROVE: the strategy version's row version (stale-safe)
    exception: str | None = Field(None, min_length=5, max_length=500)   # APPROVE without evidence, where the profile allows


def _desk_cfg(desk: dict) -> Config:
    return Config.model_validate(desk['staged'] or desk['config'])


def _target_version(db, strategy_id: str, pinned) -> dict | None:
    """The version the pipeline moves on: the pinned one, else the newest that is not retired."""
    return db.execute("""SELECT v.*, s.code FROM cfg_strategy_versions v JOIN cfg_strategies s ON s.id=v.strategy_id
                         WHERE v.strategy_id=%s AND (v.id=%s::uuid OR (%s::uuid IS NULL AND v.state <> 'RETIRED')) ORDER BY v.number DESC LIMIT 1""",
                      (strategy_id, str(pinned) if pinned else None, str(pinned) if pinned else None)).fetchone()


def _source(db, cfg: Config) -> dict | None:
    """Where the desk's bars are collected (account + broker symbol) for a backtest: its instruments on its sources."""
    r = db.execute("""SELECT p.account_id, p.broker_symbol FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id
                      WHERE p.instrument_id = ANY(%s) AND a.connection_id = ANY(%s) AND p.status <> 'ARCHIVED'
                      ORDER BY array_position(%s::uuid[], a.connection_id), p.created_at LIMIT 1""",
                   ([str(i) for i in cfg.input.instruments], [str(c) for c in cfg.input.sources], [str(c) for c in cfg.input.sources])).fetchone()
    return {'account_id': str(r['account_id']), 'broker_symbol': r['broker_symbol']} if r else None


def pipeline(db, user, desk_id: UUID) -> dict:
    """Each desk strategy's stage, the evidence checks still unmet, and the one next step."""
    from . import governance
    desk = _row(db, desk_id, user)
    cfg = _desk_cfg(desk)
    src = _source(db, cfg)
    items = []
    for pick in cfg.processing.strategies:
        v = _target_version(db, str(pick.strategy_id), pick.version_id)
        if not v:
            continue
        ev = governance.evidence(db, v['id'])
        unmet = [f"{c['code'].lower().replace('_', ' ')}: {c['found']} (need {c['need']}). {c['fix']}" for c in ev['checks'] if not c['ok']]
        live_unmet = [f"{c['code'].lower().replace('_', ' ')}: {c['found']} (need {c['need']}). {c['fix']}" for c in ev['live_checks'] if not c['ok']]
        nxt = ('RETIRED' if v['state'] == 'RETIRED' else 'PAPER_RECORD' if v['state'] == 'APPROVED' and live_unmet
               else 'READY' if v['state'] == 'APPROVED' else 'APPROVE' if ev['ok_for_approval'] else 'BACKTEST')
        items.append({'strategy_id': str(pick.strategy_id), 'code': v['code'], 'version_id': str(v['id']), 'number': v['number'],
                      'version': v['version'], 'state': v['state'], 'stage': ev['stage'], 'timeframe': ev['timeframe'], 'next': nxt,
                      'unmet': unmet, 'live_unmet': live_unmet, 'backtest': ev['backtest'],
                      'exception_allowed': bool(ev['policy']['allow_exception'])})
    pol = governance.evidence_policy(db)
    return {'items': items, 'source': src, 'profile': pol['profile'], 'min_history_days': pol['min_history_days'],
            'require_costs': pol['require_costs'], 'environment': cfg.output.environment}


def promote(user, desk_id: UUID, data: PromoteIn) -> dict:
    """One step for one desk strategy: BACKTEST (its own parameters on the desk's collected bars, costs charged) or APPROVE
    (on evidence, or a recorded exception where the profile allows; the Risk approver role). Uses the same rules as Strategies."""
    from datetime import timedelta
    from . import backtest
    from ..strategy_registry import approve
    with store.transaction('read') as db:
        desk = _row(db, desk_id, user)
        cfg = _desk_cfg(desk)
        pick = next((p for p in cfg.processing.strategies if p.strategy_id == data.strategy_id), None)
        if not pick:
            raise HTTPException(404, 'This strategy is not in the workspace.')
        v = _target_version(db, str(pick.strategy_id), pick.version_id)
        if not v:
            raise HTTPException(422, 'This strategy has no version to promote.')
        src = _source(db, cfg)
        from . import governance
        days = data.days or max(int(governance.evidence_policy(db)['min_history_days'] or 0), 30)
    if data.step == 'BACKTEST':
        if not user.has('TRADING_OPS', 'RISK_APPROVER'):
            raise HTTPException(403, 'A backtest needs the Trading operations or Risk approver role.')
        if not src:
            raise HTTPException(422, 'No collected bars for this workspace: start a collection plan for one of its instruments on one of its sources (Market data).')
        end = datetime.now(timezone.utc)   # the history window to read; not a trading decision
        qty = cfg.processing.sizing.quantity if cfg.processing.sizing.method == 'FIXED_QTY' and cfg.processing.sizing.quantity else Decimal(1)
        backtest.run(user.username, backtest.BacktestIn(strategy_version_id=v['id'], account_id=src['account_id'], broker_symbol=src['broker_symbol'],
                                                        range_from=end - timedelta(days=days), range_to=end, quantity=qty,
                                                        spread_ticks=data.spread_ticks, commission_per_lot=data.commission_per_lot))
    else:
        if not user.has('RISK_APPROVER'):
            raise HTTPException(403, 'Approving a version needs the Risk approver role.')
        if data.version is None:
            raise HTTPException(422, 'Send the version you are approving (it may have changed).')
        approve(user.username, v['id'], data.version, data.exception)
    with store.transaction('read') as db:
        out = pipeline(db, user, desk_id)
    return next(i for i in out['items'] if i['strategy_id'] == str(data.strategy_id))


# ---------- trade ideas (0.73.0): per instrument, the trend on every timeframe and each strategy's plan ----------

def _by_expected_r(row: dict) -> tuple:
    """Expected R descending; 0 is a number (ranks above a loss), only a missing value goes last; code breaks ties."""
    r = (row.get('idea') or {}).get('expected_r')
    return (r is None, -(r or 0), row.get('code') or '')


class DecideIn(_Strict):
    config: Config | None = None          # the settings on screen (unsaved); None: the desk's saved settings
    ask_ai: bool = False
    instruments: list[UUID] = Field(default_factory=list, max_length=50)   # empty: every instrument with a price source


def decision_board(db, user, desk_id: UUID, data: DecideIn) -> dict:
    """0.82.0: per instrument, the collected intelligence (market state, signal and strategy scores), the engine's decision
    with its plan and measured odds, and — when asked and the role is not off — the AI analyst's answer, each AI answer
    recorded in tr_decisions. Nothing is ordered or changed."""
    from . import decision as dec
    desk = _row(db, desk_id, user)
    cfg = data.config or _desk_cfg(desk)
    pl = plan(db, cfg, desk_id)
    want = {str(i) for i in data.instruments}
    rows, asked = [], 0
    for iid, f in pl['feeds'].items():
        if want and iid not in want:
            continue
        p = db.execute("""SELECT p.account_id FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id
                          WHERE a.connection_id=%s AND p.broker_symbol=%s AND p.status <> 'ARCHIVED' ORDER BY p.created_at LIMIT 1""",
                       (f['connection_id'], f['broker_symbol'])).fetchone()
        src = (str(p['account_id']), f['broker_symbol']) if p else None   # the collected bars of that source
        row = {'instrument_id': iid, 'symbol': f['symbol'], 'source': f['connection'], 'source_name': f.get('connection_name') or f['connection'], 'broker_symbol': f['broker_symbol'], 'pinned': f['pinned']}
        if not src:
            rows.append({**row, 'note': 'No collection plan for this symbol on its source (Market data).'})
            continue
        ask = data.ask_ai and asked < 10   # shortcut: at most 10 analyst calls a press, to bound cost and time
        try:
            r = dec.evaluate(db, cfg.processing.decision, src[0], src[1], iid, ask=ask)
        except HTTPException as e:
            rows.append({**row, 'note': str(e.detail)})
            continue
        asked += 1 if ask else 0
        ev = r['engine']
        # 0.86.0: every board evaluation is logged (append-only, outcome INFO), once per desk, instrument and set of inputs;
        # an AI answer is always logged.
        seen = not ask and db.execute("""SELECT 1 FROM tr_decisions WHERE desk_id=%s AND instrument_id=%s AND deployment_id IS NULL
                                         AND engine->>'input_fingerprint'=%s LIMIT 1""", (str(desk_id), iid, ev.get('input_fingerprint'))).fetchone()
        if not seen:
            dec.record(db, actor=user.username, symbol=f['symbol'], cfg=cfg.processing.decision, outcome='INFO',
                       reasons=list(ev.get('holds') or [])[:5], ev=ev, ai=r['ai'], desk_id=desk_id, instrument_id=iid)
        rows.append({**row, 'engine': {k: ev[k] for k in ('decision', 'score', 'agreement', 'holds', 'groups', 'components', 'market', 'plan',
                                                          'bar_time', 'timeframe', 'close', 'method', 'input_fingerprint', 'program', 'notes')},
                     'odds': ev['calibration'].get('now'), 'levels': ev['levels'], 'ai': r['ai'],
                     'verdict': {s: dec.verdict(cfg.processing.decision, s, ev, r['ai'] if ask else None) for s in ('BUY', 'SELL')}})
    return {'route': cfg.processing.decision.route, 'ai_role': cfg.processing.decision.ai.role, 'ai_status': dec.ai_status(),
            'timeframe': cfg.processing.decision.engine.timeframe, 'rows': rows, 'asked_ai': asked}


def ideas_board(db, user, desk_id: UUID) -> dict:
    """Per instrument of the desk: trend strength per timeframe and the probability of the combination; per strategy its
    current position, strength, entry / stop / target / R:R, measured hit rate and expected R, and the selection verdict
    (conflicts aside), ranked by expected R. Read-only: nothing is ordered or changed."""
    from . import algorithms, ideas, runtime
    from .common import data_source
    desk = _row(db, desk_id, user)
    cfg = _desk_cfg(desk)
    sel = cfg.processing.selection
    pl = plan(db, cfg, desk_id)
    out: dict[str, dict] = {}
    seen = set()
    for r in pl['runs']:
        k = (r['strategy_id'], r['instrument_id'])
        if k in seen:
            continue
        seen.add(k)
        m = db.execute('SELECT connection_id, account_id FROM cfg_symbol_mappings WHERE id=%s', (r['data_mapping_id'],)).fetchone()
        src = data_source(db, {'data_connection_id': m['connection_id'], 'data_symbol': r['data_symbol'],
                               'data_mapping_account': m['account_id'], 'account_id': r['account_id']}) if m else None
        inst = out.setdefault(r['instrument_id'], {'instrument_id': r['instrument_id'], 'symbol': r['symbol'], 'source': src and list(src),
                                                   'mtf': None, 'strategies': []})
        if not src:
            inst['note'] = 'No collection plan for this symbol on its data source (Market data).'
            continue
        v = db.execute('SELECT algorithm, parameters FROM cfg_strategy_versions WHERE id=%s', (r['version_id'],)).fetchone()
        params = dict(v['parameters'] or {})
        tf = params.get('timeframe', 'H1')
        market = ideas.engine.market_of(db, src[0], src[1])
        if inst['mtf'] is None:
            inst['mtf'] = ideas.mtf(db, src[0], src[1], tf, sel.horizon_bars, market, r.get('confirm', []))
        row = {'strategy_id': r['strategy_id'], 'code': r['strategy_code'], 'version': r['version_number'], 'version_state': r['version_state'],
               'timeframe': tf}
        bars, rows = runtime.series(db, src, tf)
        if len(bars) < algorithms.warmup(v['algorithm'], params) + 2:
            inst['strategies'].append({**row, 'position': None, 'note': f'warming up: {len(bars)} {tf} bars'})
            continue
        walk = algorithms.run(v['algorithm'], params, bars, rows)
        at = next((i for i in range(len(walk) - 1, -1, -1) if walk[i]['change']), None)
        pos = walk[-1]['target']
        row.update({'position': pos, 'since_bars': (len(walk) - 1 - at) if at is not None else None,
                    'strength': walk[at]['strength'] if at is not None else 0, 'reason': walk[at]['reason'] if at is not None else ''})
        if pos in ('LONG', 'SHORT'):
            dep = {'selection': {**sel.model_dump(), 'confirm': r.get('confirm', [])}, 'parameters': params, 'algorithm': v['algorithm'], 'instrument_id': r['instrument_id'],
                   'account_id': r['account_id']}
            idea = json.loads(json.dumps(ideas.build(db, dep, src, 'BUY' if pos == 'LONG' else 'SELL', row['strength'], bars, rows), default=str))
            idea.pop('scorecard', None)
            row['idea'] = idea
            run_sel = ideas.selection(dep['selection'])
            row['held'] = ideas.verdict(idea, run_sel) if sel.enabled else ideas.confirmed(idea, run_sel)
        inst['strategies'].append(row)
    for inst in out.values():
        inst['strategies'].sort(key=_by_expected_r)
    return {'selection': sel.model_dump(), 'environment': cfg.output.environment, 'instruments': list(out.values()),
            'checked_at': datetime.now(timezone.utc).isoformat()}


ENV_WORDS = {'OBSERVE': 'Observe: decisions are recorded as signals only; nothing is ordered.',
             'PAPER': 'Paper: orders are simulated by COREI at live prices; nothing reaches a broker.',
             'DEMO': 'Broker DEMO: real orders to the demo account.', 'LIVE': 'LIVE: real orders with real money.'}


# ---------- the plan: what a config implies, and every check ----------

def plan(db, cfg: Config, desk_id=None) -> dict:
    checks: list[dict] = []

    def check(stage, status, title, detail='', fix='', view=''):
        checks.append({'stage': stage, 'status': status, 'title': title, 'detail': detail, 'fix': fix, 'view': view})

    env = cfg.output.environment   # the highest chosen; envs: all of them
    envs = cfg.output.environments
    mode = mode_of(env)
    from .. import platform_mode
    operating = platform_mode.get(db)['operating']
    # 0.74.0: the approval rule that actually applies (the server's own _four_eyes), not a fixed sentence.
    approval = {'operating': operating, 'live_start': 'SELF' if operating == 'SOLO' else 'SECOND_PERSON',
                'source': 'Setup › Platform mode', 'live_orders': 'the LIVE four-eyes order policy (Risk › Limits)'}
    src_ids = [str(s) for s in cfg.input.sources]
    pins = {str(k): str(v) for k, v in cfg.input.pins.items()}
    sources = {str(r['id']): dict(r) for r in db.execute('SELECT id, code, name, status, purpose FROM cfg_connections WHERE id = ANY(%s)',
                                                          (list(dict.fromkeys(src_ids + list(pins.values()))),)).fetchall()}
    pin_ok = {c for c in set(pins.values()) if c in sources and sources[c]['status'] == 'ACTIVE' and sources[c]['purpose'] != 'TRADING'}
    usable_src = [s for s in src_ids if s in sources and sources[s]['status'] == 'ACTIVE' and sources[s]['purpose'] != 'TRADING']
    bad_src = [sources[s]['code'] if s in sources else s for s in src_ids if s not in usable_src]
    if not src_ids and not pins:
        check('Input', 'FAIL', 'Choose at least one data source', 'Without a data source no run has prices or bars.',
              'Add a source under Input → Data sources.', 'Market data')
    elif not usable_src and not pin_ok:
        check('Input', 'FAIL', 'No usable data source', f"Inactive or trading-only: {', '.join(bad_src)}.",
              'Activate the connection in Setup, or choose another source.', 'Configuration')
    elif usable_src:
        check('Input', 'WARN' if bad_src else 'PASS', f"Sources · {', '.join(sources[s]['code'] for s in usable_src)}",
              f"Left out (inactive or trading-only): {', '.join(bad_src)}." if bad_src else 'First source is primary; the others are backups for instruments it does not carry.')

    ins_ids = [str(i) for i in cfg.input.instruments]
    instruments = {str(r['id']): dict(r) for r in db.execute('SELECT id, symbol, status FROM cfg_instruments WHERE id = ANY(%s)',
                                                              (ins_ids,)).fetchall()}
    mappings: dict[str, dict] = {}
    for m in db.execute("""SELECT id, connection_id, instrument_id, broker_symbol FROM cfg_symbol_mappings
                           WHERE instrument_id = ANY(%s) AND connection_id = ANY(%s) AND usage IN ('MARKET_DATA','BOTH') AND status='ACTIVE'""",
                        (ins_ids, list(set(usable_src) | pin_ok))).fetchall():
        mappings.setdefault(str(m['instrument_id']), {})[str(m['connection_id'])] = dict(m)
    data: dict[str, dict] = {}
    no_map, inactive, pinned_bad = [], [], []
    for i in ins_ids:
        if i not in instruments or instruments[i]['status'] != 'ACTIVE':
            inactive.append(instruments.get(i, {}).get('symbol', i))
            continue
        if i in pins:   # 0.82.0: pinned to one connection, no fall-back
            found = mappings.get(i, {}).get(pins[i]) if pins[i] in pin_ok else None
            if not found:
                pc = sources.get(pins[i], {}).get('code', pins[i])
                pinned_bad.append(f"{instruments[i]['symbol']} → {pc}" + ('' if pins[i] in pin_ok else ' (inactive or trading-only)'))
        else:
            found = next((mappings[i][s] for s in usable_src if s in mappings.get(i, {})), None)
        if found:
            data[i] = found
        elif i not in pins:
            no_map.append(instruments[i]['symbol'])
    if pinned_bad:
        check('Input', 'WARN', f'{len(pinned_bad)} pinned instrument(s) have no price on their pinned source', '; '.join(pinned_bad[:8]),
              'Map the symbol on that connection in Setup → Symbols, or pin another source (Input → Instruments → source).', 'Configuration')
    if pins and data:
        n = sum(1 for i in data if i in pins)
        if n:
            check('Input', 'PASS', f'{n} instrument(s) pinned to a source', '; '.join(f"{instruments[i]['symbol']} → {sources[pins[i]]['code']}" for i in data if i in pins)[:400])
    if not ins_ids:
        check('Input', 'FAIL', 'Choose at least one instrument', fix='Add instruments under Input → Instruments.')
    elif not data:
        check('Input', 'FAIL', 'No instrument has a price source', f"No market-data symbol on the chosen sources for: {', '.join(no_map + inactive)}.",
              'Map the instrument on a source connection in Setup → Symbols, or add a source that carries it.', 'Configuration')
    else:
        left = no_map + inactive
        check('Input', 'WARN' if left else 'PASS', f'Instruments · {len(data)} of {len(ins_ids)} have a price source',
              (f"Left out: {', '.join(no_map)} (no market-data symbol on these sources)" if no_map else '')
              + (f"{'; ' if no_map else ''}inactive: {', '.join(inactive)}" if inactive else ''),
              'Map the missing symbols in Setup → Symbols.' if left else '', 'Configuration' if left else '')

    # Market data health, per instrument on its chosen source (Stage 1 plan health).
    if data:
        plans = db.execute("""SELECT p.instrument_id, a.connection_id, p.code, p.status, h.state, h.detail
                              FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id
                              LEFT JOIN md_plan_health h ON h.plan_id=p.id
                              WHERE p.instrument_id = ANY(%s) AND p.status <> 'ARCHIVED'""", (list(data),)).fetchall()
        failing, waiting, missing = [], [], []
        for i, m in data.items():
            mine = [p for p in plans if str(p['instrument_id']) == i and str(p['connection_id']) == str(m['connection_id'])]
            sym = instruments[i]['symbol']
            if any(p['status'] == 'ACTIVE' and p['state'] in HEALTH_OK for p in mine):
                continue
            bad = [p for p in mine if p['state'] in HEALTH_FAIL]
            if bad:
                failing.append(f"{sym} ({bad[0]['code']}: {bad[0]['detail'] or bad[0]['state'].lower().replace('_', ' ')})")
            elif mine:
                waiting.append(f"{sym} ({(mine[0]['state'] or mine[0]['status']).lower().replace('_', ' ')})")
            else:
                missing.append(sym)
        if failing:
            check('Market data', 'FAIL', 'A collection plan can never receive a price', '; '.join(failing),
                  'Fix the symbol or the error in Market data, or remove the instrument here.', 'Market data')
        if waiting or missing:
            check('Market data', 'WARN', 'Some instruments have no live feed yet',
                  '; '.join(([f"No collection plan: {', '.join(missing)}"] if missing else []) + ([f"Not live: {', '.join(waiting)}"] if waiting else [])),
                  'Create or start a collection plan in Market data; runs evaluate only on bars that arrive.', 'Market data')
        if not (failing or waiting or missing):
            check('Market data', 'PASS', 'Every instrument has a live (or closed-market) feed')

    # Strategies: approved versions; in Observe also a draft (0.72.0 shadow: its decisions are recorded, never ordered).
    # The timeframe must be one of the desk's.
    strat_ids = [str(p.strategy_id) for p in cfg.processing.strategies]
    strategies = {str(r['id']): dict(r) for r in db.execute('SELECT id, code, status, applies_to FROM cfg_strategies WHERE id = ANY(%s)',
                                                             (strat_ids,)).fetchall()}
    versions = {str(r['id']): dict(r) for r in db.execute(
        """SELECT id, strategy_id, number, state, parameters->>'timeframe' AS timeframe FROM cfg_strategy_versions WHERE strategy_id = ANY(%s)""",
        (strat_ids,)).fetchall()}
    chosen: dict[str, dict] = {}
    out_strats = []
    for p in cfg.processing.strategies:
        sid = str(p.strategy_id)
        s = strategies.get(sid)
        if not s or s['status'] != 'ACTIVE':
            out_strats.append(f"{s['code'] if s else sid}: retired")
            continue
        mine = [v for v in versions.values() if str(v['strategy_id']) == sid]
        latest = (lambda state: max((x for x in mine if x['state'] == state), key=lambda x: x['number'], default=None))
        v = versions.get(str(p.version_id)) if p.version_id else latest('APPROVED') or (latest('DRAFT') if env == 'OBSERVE' else None)
        if not v or str(v['strategy_id']) != sid:
            out_strats.append(f"{s['code']}: no approved version" + (' (Observe can run its draft as a shadow)' if latest('DRAFT') else ''))
            continue
        if v['state'] != 'APPROVED' and not (env == 'OBSERVE' and v['state'] == 'DRAFT'):
            out_strats.append(f"{s['code']} v{v['number']}: {v['state'].lower()}, not approved"
                              + (' (Observe can run it as a shadow; approve it in the Strategy pipeline below)' if v['state'] == 'DRAFT' else ''))
            continue
        tf = v['timeframe'] or 'H1'
        if cfg.input.timeframes and tf not in cfg.input.timeframes:
            out_strats.append(f"{s['code']} v{v['number']}: runs on {tf}, not one of this workspace's timeframes")
            continue
        chosen[sid] = {**v, 'code': s['code'], 'timeframe': tf, 'applies_to': s.get('applies_to'),
                       'confirm': [t for t in p.confirm if t != tf]}
    if not strat_ids:
        check('Processing', 'FAIL', 'Choose at least one strategy', fix='Add strategies under Processing → Strategies.', view='Strategies')
    elif not chosen:
        check('Processing', 'FAIL', 'No strategy can run', '; '.join(out_strats),
              'Backtest and approve it in the Strategy pipeline below (or run it in Observe first), or add its timeframe under Input → Timeframes.',
              'Strategies')
    else:
        shadows = [f"{v['code']} v{v['number']}" for v in chosen.values() if v['state'] == 'DRAFT']
        check('Processing', 'WARN' if out_strats else 'PASS', f'Strategies · {len(chosen)} of {len(strat_ids)} in scope'
              + (f' · {len(shadows)} shadow' if shadows else ''),
              '; '.join((['Left out: ' + '; '.join(out_strats)] if out_strats else [])
                        + ([f"Shadow (draft, decisions recorded, never ordered): {', '.join(shadows)}"] if shadows else []))
              or ('Each strategy runs on its approved version\'s own timeframe.'
                  + ''.join(f" {v['code']}: {v['timeframe']}, confirmed on {', '.join(v['confirm'])}." for v in chosen.values() if v['confirm'])),
              'Backtest and approve it in the Strategy pipeline below, or add its timeframe.' if out_strats else '', 'Strategies' if out_strats else '')

    # 0.82.0 decision: the engine recipe must be valid; an AI role that can hold needs the analyst configured on the server.
    dc = cfg.processing.decision
    if dc.route != 'STRATEGY' or dc.ai.role != 'OFF':
        from . import execution_intel
        try:
            execution_intel.check_formula(dc.engine)
            words = {'STRATEGY': 'strategy signals go on; the engine and AI are recorded only',
                     'ENGINE_CONFIRM': 'a strategy entry needs the engine on the same side',
                     'ENGINE_AND_AI': 'a strategy entry needs the engine and the AI analyst on the same side'}[dc.route]
            ins_used = len(dc.engine.signals) + len(dc.engine.library_signals) + len(dc.engine.strategies) + len(dc.engine.library_strategies)
            check('Processing', 'PASS', f"Decision · {dc.route.replace('_', ' ').lower()} · AI {dc.ai.role.lower()}",
                  f"{words}. Engine: {dc.engine.method.lower()}, |score| ≥ {dc.engine.min_score}, market"
                  f"{' + higher timeframes' if dc.engine.use_htf else ''} + {ins_used} signal / strategy input(s). Exits always pass.")
        except HTTPException as e:
            check('Processing', 'FAIL', 'Decision engine formula is invalid', str(e.detail), 'Fix the formula under Processing → Decision engine.')
        st = ai_status()
        needs_ai = dc.route == 'ENGINE_AND_AI' or dc.ai.role in ('CONFIRM', 'VETO')
        if (needs_ai or dc.ai.role == 'ADVISE') and not st['configured']:
            check('Processing', 'FAIL' if needs_ai and dc.ai.on_failure == 'HOLD' else 'WARN', 'AI analyst is not configured on the server',
                  st['why'] + ('. Every entry would be held (the desk holds on failure).' if needs_ai and dc.ai.on_failure == 'HOLD' else '. Entries go on without it.'),
                  'The server owner sets COREI_AI_PROVIDER, COREI_AI_MODEL and COREI_AI_KEY_FILE, or choose AI: off.')

    # Accounts: environment must match; order sending must be on for DEMO / LIVE (read only — never switched here).
    acc_ids = [str(a) for a in cfg.output.accounts]
    accounts = {str(r['id']): dict(r) for r in db.execute(
        """SELECT a.id, a.code, a.status, a.trading_permission, a.connection_id, c.environment, c.purpose
           FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id = ANY(%s)""", (acc_ids,)).fetchall()}
    usable_acc, bad_acc, acc_env = [], [], {}
    for a in acc_ids:
        r = accounts.get(a)
        e = env_for(envs, r['environment']) if r else None
        why = ('not found' if not r else 'market-data-only connection' if r['purpose'] == 'MARKET_DATA' else 'inactive' if r['status'] != 'ACTIVE'
               else f"a {r['environment']} account" if e is None else '')
        if e in ('DEMO', 'LIVE') and r and not why and r['trading_permission'] == 'DISABLED':
            why = 'trading permission disabled'
        if why:
            bad_acc.append(f"{r['code'] if r else a}: {why}")
        else:
            usable_acc.append(a)
            acc_env[a] = e
    used_envs = sorted(set(acc_env.values()), key=RANK.get)
    if not acc_ids:
        check('Output', 'FAIL', 'Choose at least one account',
              'Every run is booked to an account' + (' (Observe and Paper send nothing to it).' if mode == 'PAPER' else '.'),
              'Add an account under Output → Accounts.')
    elif not usable_acc:
        check('Output', 'FAIL', f"No account can be used for {' / '.join(e.title() for e in envs)}", '; '.join(bad_acc),
              'Choose an account of the right environment, or change the environment.', 'Configuration')
    else:
        check('Output', 'WARN' if bad_acc else 'PASS', f"Accounts · {', '.join(accounts[a]['code'] for a in usable_acc)}",
              ('Left out: ' + '; '.join(bad_acc)) if bad_acc else
              (ENV_WORDS[used_envs[0]] if len(used_envs) == 1 else
               ' '.join(f"{ENV_WORDS[e]} ({', '.join(accounts[a]['code'] for a in usable_acc if acc_env[a] == e)})" for e in used_envs)))
    controls = store.execution_controls(db)
    for be in (e for e in used_envs if e in ('DEMO', 'LIVE')):
        if not controls.get(be, {}).get('trading_enabled'):
            check('Output', 'FAIL', f'{be} order sending is off',
                  'LIVE order sending is an owner control; a workspace never turns it on.' if be == 'LIVE' else 'DEMO order sending is off in Controls.',
                  'An authorised owner switches it on in Setup → Controls, or choose Observe or Paper.', 'Configuration')
    if usable_acc and data and chosen:
        from . import setup_gates
        for ge in dict.fromkeys('PAPER' if mode_of(e) == 'PAPER' else e for e in used_envs):   # one gate run per environment
            tag = f" · {ge.title()}" if len(used_envs) > 1 else ''
            gates = setup_gates.check(db, ge, accounts=[a for a in usable_acc if (mode_of(acc_env[a]) == 'PAPER') == (ge == 'PAPER')
                                                        and (ge == 'PAPER' or acc_env[a] == ge)], instruments=list(data),
                                      strategies=[sid for sid, v in chosen.items() if v['state'] == 'APPROVED'])   # a shadow draft orders nothing
            for b in gates['blocking']:
                check('Setup', 'FAIL', f"Setup gate: {b['name']} ({b['level'].lower()}){tag}", '; '.join(i['text'] for i in b['items'][:4]),
                      b['items'][0]['fix'] + (' Or ask for an override in Setup.' if b['level'] != 'HARD' else ' This gate is hard: no override.'), 'Setup')
            for w in gates['warnings']:
                check('Setup', 'WARN', f"Setup gate: {w['name']}{tag}", '; '.join(i['text'] for i in w['items'][:4]), w['items'][0]['fix'], 'Setup')
            for o in gates['overridden']:
                check('Setup', 'WARN', f"Setup gate: {o['name']} overridden until {str(o['until'])[:16]}{tag}",
                      '; '.join(i['text'] for i in o['items'][:4]))
    if 'LIVE' in used_envs:
        from . import readiness
        live = readiness.live_policy(db)
        if not live['ok']:
            check('Risk', 'FAIL', 'The pre-LIVE policy is not met', '; '.join(u['detail'] for u in live['unmet']),
                  'Meet each rule (Risk › Limits, Execution, Setup › Users and Alerts) or record an exception where allowed.', 'Risk')
        from . import governance
        # 1.25.0 (G-04): the same per-instrument, per-timeframe evidence as activating one deployment on LIVE.
        from ..strategy_registry import applicable
        gaps = list(dict.fromkeys(g for v in chosen.values() for i in data
                                  if applicable(v.get('applies_to'), instruments[i]['symbol'])
                                  for g in [governance.live_evidence_gap(db, v['id'], i, v['timeframe'])] if g))
        if gaps:
            check('Processing', 'FAIL', 'Strategies without LIVE evidence', '; '.join(gaps),
                  'Run them on Paper until the paper record is met (Strategies › Evidence).', 'Strategies')
        if approval['live_start'] == 'SELF':
            check('Output', 'PASS', 'LIVE start · SOLO operating mode',
                  'You may start it yourself (Setup › Platform mode is SOLO); every LIVE order still follows the LIVE order policy.')
        else:
            check('Output', 'WARN', 'LIVE needs a second person',
                  'TEAM operating mode: a different person must start this workspace than the one who last changed its settings; '
                  'every LIVE order also follows the LIVE four-eyes policy.')

    # Risk: limits are inherited from the risk stage and can never be loosened here.
    limits = db.execute('SELECT kind, scope, target_id FROM risk_limits WHERE enabled').fetchall()
    kills = db.execute("SELECT scope, target_id, reason FROM risk_kill_switches WHERE engaged").fetchall()
    if any(k['scope'] == 'FIRM' for k in kills):
        check('Risk', 'WARN', 'The firm-wide kill switch is engaged', 'Runs start, but every order is refused until it is released.', view='Risk')
    if mode == 'BROKER' and not limits:
        check('Risk', 'WARN', 'No risk limits are set', 'Every order still passes the risk check, but nothing caps size or loss.',
              'Set limits in Risk (daily loss, position size).', 'Risk')
    else:
        check('Risk', 'PASS', f'Risk · {len(limits)} limit(s) apply',
              'Inherited from Risk; a workspace can never loosen them. Every order passes the pre-trade check.')
    if env != 'OBSERVE':   # 0.72.0 readiness: what else stands between a decision and an order (Observe orders nothing)
        covered = {str(x['target_id']) for x in limits if x['scope'] == 'ACCOUNT'}
        bare = [accounts[a]['code'] for a in usable_acc if a not in covered]
        if bare and not any(x['scope'] == 'FIRM' for x in limits) and not (mode == 'BROKER' and not limits):   # that case warned above
            check('Risk', 'WARN', 'Accounts without a risk limit', f"No firm or account limit covers: {', '.join(bare)}.",
                  'Set limits for them in Risk › Limits (or a firm-wide limit).', 'Risk')
        if not db.execute("SELECT 1 FROM cfg_alert_channels WHERE status='ACTIVE' LIMIT 1").fetchone():
            check('Risk', 'WARN', 'No alert channel', 'Kill switches, rejected orders and unknown order outcomes alert nobody.',
                  'Add an e-mail, Telegram or webhook channel in Settings › Alerts.', 'Settings')

    # The runs: strategy × instrument × account, one deployment per combination.
    runs: list[dict] = []
    if chosen and data and usable_acc:
        trading = {(str(r['connection_id']), str(r['instrument_id'])) for r in db.execute(
            """SELECT connection_id, instrument_id FROM cfg_symbol_mappings WHERE usage IN ('TRADING','BOTH') AND status='ACTIVE'
               AND instrument_id = ANY(%s)""", (list(data),)).fetchall()}
        existing = {(str(r['strategy_id']), str(r['instrument_id']), str(r['account_id'])): dict(r) for r in db.execute(
            """SELECT d.id, d.strategy_id, d.instrument_id, d.account_id, d.status, d.mode, d.strategy_version_id,
                      w.id AS desk_id, w.name AS desk_name, r.role,
                      EXISTS (SELECT 1 FROM pf_positions p WHERE p.deployment_id=d.id AND p.mode='BROKER' AND p.quantity <> 0) AS broker_open,
                      EXISTS (SELECT 1 FROM oms_orders o WHERE o.deployment_id=d.id AND o.mode='BROKER' AND o.state = ANY(%s)) AS broker_orders
               FROM cfg_deployments d LEFT JOIN ws_runs r ON r.deployment_id=d.id AND r.role IN ('OWNED','ADOPTED')
               LEFT JOIN ws_workspaces w ON w.id=r.workspace_id
               WHERE d.strategy_id = ANY(%s) AND d.instrument_id = ANY(%s) AND d.account_id = ANY(%s)
                 AND d.timeframe IS NULL   -- 1.19.0: a desk runs the version's own timeframe; overrides are separate runs""",
            (list(oms.OPEN), list(chosen), list(data), usable_acc)).fetchall()}
        no_trade, not_applicable = [], []
        for sid, v in chosen.items():
            for i, m in data.items():
                if v.get('applies_to') and instruments[i]['symbol'] not in v['applies_to']:   # 0.75.0: enforced applicability
                    not_applicable.append(f"{v['code']} × {instruments[i]['symbol']}")
                    continue
                for a in usable_acc:
                    renv = acc_env[a]
                    rmode = mode_of(renv)
                    base = {'strategy_id': sid, 'strategy_code': v['code'], 'version_id': str(v['id']), 'version_number': v['number'], 'version_state': v['state'],
                            'timeframe': v['timeframe'], 'confirm': v['confirm'], 'instrument_id': i, 'symbol': instruments[i]['symbol'], 'account_id': a,
                            'account_code': accounts[a]['code'], 'data_mapping_id': str(m['id']), 'data_symbol': m['broker_symbol'],
                            'environment': renv, 'mode': rmode}
                    if rmode == 'BROKER' and (str(accounts[a]['connection_id']), i) not in trading:
                        no_trade.append(f"{instruments[i]['symbol']} on {accounts[a]['code']}")
                        continue
                    e = existing.get((sid, i, a))
                    if not e:
                        runs.append({**base, 'action': 'CREATE', 'reason': 'New run owned by this workspace'})
                    elif e['status'] == 'ENDED':
                        runs.append({**base, 'action': 'SKIP', 'deployment_id': str(e['id']),
                                     'reason': 'An ended deployment holds this combination; delete it in Strategies to run it here'})
                    elif e['desk_id'] and str(e['desk_id']) == str(desk_id):
                        runs.append({**base, 'action': 'KEEP', 'deployment_id': str(e['id']), 'status': e['status'], 'role': e['role'],
                                     'reason': 'Already run by this workspace'})
                    elif e['desk_id']:
                        runs.append({**base, 'action': 'WATCH', 'deployment_id': str(e['id']), 'controlled_by': e['desk_name'],
                                     'reason': f"Runs in “{e['desk_name']}”: only one workspace may control it; watched here"})
                    elif e['mode'] != rmode and e['mode'] == 'BROKER' and (e['broker_open'] or e['broker_orders']):
                        runs.append({**base, 'action': 'WATCH', 'deployment_id': str(e['id']),
                                     'reason': 'An existing broker deployment with an open broker position or working order: close them '
                                               'before it can move to paper; watched here'})
                    elif e['mode'] != rmode:
                        target = {'PAPER': 'paper', 'BROKER': f"broker {renv}"}[rmode]
                        runs.append({**base, 'action': 'ADOPT', 'deployment_id': str(e['id']), 'status': e['status'],
                                     'switch_mode': True, 'from_mode': e['mode'],
                                     'reason': f"An existing {e['mode'].lower()} deployment outside any workspace: adopt it and move it to "
                                               f"{target} to run it here (asked at Start), or leave it watched"})
                    else:
                        runs.append({**base, 'action': 'ADOPT', 'deployment_id': str(e['id']), 'status': e['status'],
                                     'reason': f"An existing {e['status'].lower()} deployment outside any workspace: adopt it to control it here, or watch it"})
        if no_trade:
            check('Output', 'WARN', 'Some instruments cannot be traded on some accounts',
                  'No trading symbol on the account connection: ' + ', '.join(no_trade[:12]) + (' …' if len(no_trade) > 12 else ''),
                  'Map the trading symbol in Setup → Symbols.', 'Configuration')
        if not_applicable:
            check('Processing', 'WARN', f'{len(not_applicable)} strategy × instrument pair(s) left out: not applicable',
                  '; '.join(not_applicable[:8]) + ('…' if len(not_applicable) > 8 else ''),
                  "The strategy is limited to other instruments (Setup › Strategies › Runs only on).", 'Strategies')
        _size_check(db, cfg, runs, instruments, accounts, check)
        watched = [r for r in runs if r['action'] == 'WATCH' and r.get('controlled_by')]
        if watched:
            check('Ownership', 'WARN', f'{len(watched)} run(s) are controlled by another workspace',
                  '; '.join(f"{r['strategy_code']} × {r['symbol']} × {r['account_code']} in “{r['controlled_by']}”" for r in watched[:6]),
                  'They are watched here. Stop them there, or remove them from that workspace, to run them here.')
        adoptable = [r for r in runs if r['action'] == 'ADOPT']
        if adoptable:
            moving = [r for r in adoptable if r.get('switch_mode')]
            check('Ownership', 'WARN', f'{len(adoptable)} existing deployment(s) can be adopted',
                  'Start asks you to confirm each one; unconfirmed ones are watched, not changed.'
                  + (f" {len(moving)} of them run in another mode ({', '.join(sorted({r['from_mode'].lower() for r in moving}))}); adopting moves "
                     f"them to {'paper' if mode == 'PAPER' else 'broker ' + env}." if moving else ''),
                  'Tick them in the Start window to run them from this workspace.')
        if not watched and not adoptable:
            check('Ownership', 'PASS', 'No other workspace controls these runs')
    if env != 'OBSERVE':
        in_scope = {'ACCOUNT': {a: accounts[a]['code'] for a in usable_acc}, 'INSTRUMENT': {i: instruments[i]['symbol'] for i in data},
                    'STRATEGY': {sid: v['code'] for sid, v in chosen.items()},
                    'DEPLOYMENT': {r['deployment_id']: f"{r['strategy_code']} × {r['symbol']} × {r['account_code']}" for r in runs if r.get('deployment_id')}}
        held = [f"{k['scope'].lower()} {in_scope[k['scope']][str(k['target_id'])]}: {k['reason']}" for k in kills
                if k['scope'] != 'FIRM' and str(k['target_id']) in in_scope.get(k['scope'], {})]
        if held:
            check('Risk', 'WARN', f'{len(held)} kill switch(es) hold orders here', '; '.join(held[:6]),
                  'Fix the cause, then release it with a reason in Risk › Kill switches.', 'Risk')
    controllable = [r for r in runs if r['action'] in ('CREATE', 'KEEP', 'ADOPT')]
    if chosen and data and usable_acc and not controllable:
        why = '; '.join(f"{r['strategy_code']} × {r['symbol']} × {r['account_code']}: {r['reason']}" for r in runs[:6]) \
            or 'No instrument can be traded on these accounts (no trading symbol).'
        check('Ownership', 'FAIL', 'Nothing to run', why,
              'Stop it in the workspace that controls it, delete an ended deployment in Strategies, or map the trading symbol.', 'Strategies')
    order = {'FAIL': 0, 'WARN': 1, 'PASS': 2}
    checks.sort(key=lambda c: (['Setup', 'Input', 'Market data', 'Processing', 'Risk', 'Output', 'Ownership'].index(c['stage']), order[c['status']]))
    return {
        'checks': checks, 'runs': runs, 'approval': approval, 'ready': not any(c['status'] == 'FAIL' for c in checks) and bool(controllable),
        'environment': env, 'environments': envs, 'account_environments': {a: acc_env[a] for a in usable_acc},
        'mode': mode, 'handoff': execution_of(cfg.output)['handoff'],
        'feeds': {i: {'symbol': instruments[i]['symbol'], 'mapping_id': str(m['id']), 'connection_id': str(m['connection_id']),
                      'connection': sources.get(str(m['connection_id']), {}).get('code'),
                      'connection_name': sources.get(str(m['connection_id']), {}).get('name'), 'broker_symbol': m['broker_symbol'], 'pinned': i in pins}
                  for i, m in data.items()},
        'coverage': {'instruments': [len(data), len(ins_ids)], 'strategies': [len(chosen), len(strat_ids)],
                     'accounts': [len(usable_acc), len(acc_ids)], 'timeframes': sorted({v['timeframe'] for v in chosen.values()}),
                     'create': sum(r['action'] == 'CREATE' for r in runs), 'keep': sum(r['action'] == 'KEEP' for r in runs),
                     'adopt': sum(r['action'] == 'ADOPT' for r in runs), 'watch': sum(r['action'] == 'WATCH' for r in runs),
                     'skip': sum(r['action'] == 'SKIP' for r in runs)},
        'checked_at': datetime.now(timezone.utc).isoformat(),
    }


def _size_check(db, cfg: Config, runs: list[dict], instruments: dict, accounts: dict, check) -> None:
    """A fixed size that every order would breach is a configuration error, not a market event: say so before Start."""
    from .common import D, fx_rate, quote
    from .risk import applicable
    sz = cfg.processing.sizing
    if sz.method != 'FIXED_QTY' or not sz.quantity:
        return
    qty = D(sz.quantity)
    seen, refused, notes = set(), [], []
    for r in runs:
        if r['action'] not in ('CREATE', 'KEEP', 'ADOPT') or (r['instrument_id'], r['account_id']) in seen:
            continue
        seen.add((r['instrument_id'], r['account_id']))
        lim = applicable(db, {'ACCOUNT': r['account_id'], 'INSTRUMENT': r['instrument_id'], 'STRATEGY': r['strategy_id']})
        ins = db.execute('SELECT symbol, contract_size, quote_currency FROM cfg_instruments WHERE id=%s', (r['instrument_id'],)).fetchone()
        if 'MAX_ORDER_QTY' in lim and qty > D(lim['MAX_ORDER_QTY']['value']):
            refused.append(f"{ins['symbol']} on {r['account_code']}: {qty.normalize()} lots > order limit {D(lim['MAX_ORDER_QTY']['value']).normalize()}")
        q = quote(db, r['account_id'], r['instrument_id'])
        if q and q.get('mid'):
            ccy = db.execute('SELECT base_currency FROM cfg_accounts WHERE id=%s', (r['account_id'],)).fetchone()['base_currency'] or 'USD'
            rate = fx_rate(db, ins['quote_currency'], ccy)
            if rate is not None:
                value = (qty * (D(ins['contract_size']) or 1) * q['mid'] * rate).quantize(D('0.01'))
                notes.append(f"{ins['symbol']}: {qty.normalize()} lots ≈ {value.normalize()} {ccy}")
                if 'MAX_ORDER_NOTIONAL' in lim and value > D(lim['MAX_ORDER_NOTIONAL']['value']):
                    refused.append(f"{ins['symbol']} on {r['account_code']}: order value {value.normalize()} {ccy} > limit "
                                   f"{D(lim['MAX_ORDER_NOTIONAL']['value']).normalize()} {ccy}")
    if refused:
        check('Risk', 'FAIL', 'Every order would be refused by a risk limit', '; '.join(refused),
              'Reduce the quantity under Processing → Sizing, or use Risk % of equity sizing.')
    elif notes:
        check('Risk', 'PASS', 'Order size fits the limits', '; '.join(notes[:6]))


# ---------- writing ----------

def _audit_desk(db, actor, action, before, after, reason=''):
    store.audit(db, actor, action, 'workspace', (after or before)['id'], before, after, reason)


def create(db, user, data: DeskIn) -> dict:
    row = dict(db.execute("""INSERT INTO ws_workspaces(id, name, owner, shared, template, config, config_by)
                             VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                          (uuid4(), data.name, user.username, data.shared, data.template,
                           Jsonb(data.config.model_dump(mode='json')), user.username)).fetchone())
    _audit_desk(db, user.username, 'CREATE', None, row)
    return public(db, row)


def _may_edit(row: dict, user) -> None:
    if row['owner'] != user.username and not user.has('ADMIN', 'TRADING_OPS', 'RISK_APPROVER'):
        raise HTTPException(403, 'Only the owner, trading operations or a risk approver can change this workspace.')


def update(db, user, desk_id: UUID, data: DeskUpdate) -> dict:
    """A stopped desk changes at once; a running or paused desk stages the change for review and apply."""
    before = _row(db, desk_id, user, lock=True)
    _check_version(before, data.version)
    _may_edit(before, user)
    if data.shared is False and before['owner'] != user.username:
        raise HTTPException(403, 'Only the owner can make a workspace private.')
    cfg = Jsonb(data.config.model_dump(mode='json'))
    if before['state'] == 'STOPPED':
        after = db.execute("""UPDATE ws_workspaces SET name=%s, shared=%s, template=%s, config=%s, config_by=%s, staged=NULL, staged_by=NULL,
                              version=version+1, updated_at=now() WHERE id=%s RETURNING *""",
                           (data.name, data.shared, data.template, cfg, user.username, str(desk_id))).fetchone()
        _audit_desk(db, user.username, 'UPDATE', before, dict(after))
    else:
        same = data.config.model_dump(mode='json') == before['config']
        after = db.execute("""UPDATE ws_workspaces SET name=%s, shared=%s, template=%s, staged=%s, staged_by=%s,
                              version=version+1, updated_at=now() WHERE id=%s RETURNING *""",
                           (data.name, data.shared, data.template, None if same else cfg, None if same else user.username, str(desk_id))).fetchone()
        _audit_desk(db, user.username, 'STAGE' if not same else 'UPDATE', before, dict(after),
                    'Staged while running: applies only after review' if not same else '')
    return public(db, dict(after))


def _diff(a, b, path='') -> list[dict]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            out += _diff(a.get(k), b.get(k), f'{path}.{k}' if path else k)
        return out
    return [] if a == b else [{'setting': path, 'running': a, 'staged': b}]


def review(db, user, desk_id: UUID) -> dict:
    row = _row(db, desk_id, user)
    if not row['staged']:
        return {'changes': [], 'plan': None}
    staged = Config.model_validate(row['staged'])
    return {'changes': _diff(row['config'], row['staged']), 'plan': plan(db, staged, desk_id), 'staged_by': row['staged_by']}


def discard(db, user, desk_id: UUID, version: int) -> dict:
    before = _row(db, desk_id, user, lock=True)
    _check_version(before, version)
    after = db.execute('UPDATE ws_workspaces SET staged=NULL, staged_by=NULL, version=version+1, updated_at=now() WHERE id=%s RETURNING *',
                       (str(desk_id),)).fetchone()
    _audit_desk(db, user.username, 'DISCARD_STAGED', before, dict(after))
    return public(db, dict(after))


def validate(db, user, desk_id: UUID, staged: bool = False) -> dict:
    row = _row(db, desk_id, user, lock=True)
    cfg = Config.model_validate(row['staged'] if staged and row['staged'] else row['config'])
    result = plan(db, cfg, desk_id)
    db.execute('UPDATE ws_workspaces SET last_check=%s WHERE id=%s', (Jsonb(json.loads(json.dumps(result, default=str))), str(desk_id)))
    return result


def _set_status(db, dep_id, status: str, actor: str, reason: str) -> dict:
    before = dict(db.execute('SELECT * FROM cfg_deployments WHERE id=%s FOR UPDATE', (str(dep_id),)).fetchone())
    if before['status'] == status:
        return before
    after = dict(db.execute('UPDATE cfg_deployments SET status=%s, version=version+1, updated_at=now()'
                            + (', activated_by=%s, activated_at=now()' if status == 'ACTIVE' else '') + ' WHERE id=%s RETURNING *',
                            (status, actor, str(dep_id)) if status == 'ACTIVE' else (status, str(dep_id))).fetchone())
    store.audit(db, actor, {'ACTIVE': 'ACTIVATE', 'PAUSED': 'PAUSE'}.get(status, status), 'deployment', dep_id, before, after, reason)
    return after


def _activate(db, dep_id, actor: str, reason: str, env: str | None, *, resume: bool = False) -> dict | None:
    """Activate the run in its assigned environment or report the hold and the next action."""
    db.execute('SELECT 1 FROM cfg_deployments WHERE id=%s FOR UPDATE', (str(dep_id),))
    current = registry_deployment(db, UUID(str(dep_id)))
    if current['status'] == 'ENDED':
        return {'why': 'This deployment has ended.', 'fix': 'Replace it from the desk settings and apply the changes.'}
    structural = [b for b in current['blockers'] if b in (*STRUCTURAL, 'STRATEGY_NOT_APPLICABLE', 'TRADING_SYMBOL_INACTIVE')]
    if structural:
        sections = {'STRATEGY_RETIRED': 'Strategies', 'VERSION_NOT_APPROVED': 'Strategies', 'STRATEGY_NOT_APPLICABLE': 'Strategies',
                    'INSTRUMENT_INACTIVE': 'Setup › Instruments', 'NO_TRADING_SYMBOL_ON_ACCOUNT_CONNECTION': 'Setup › Symbols',
                    'TRADING_SYMBOL_INACTIVE': 'Setup › Symbols', 'PAPER_ACCOUNT_IS_SIMULATED': 'Output › Accounts',
                    'DATA_SOURCE_INACTIVE': 'Input › Sources and Setup › Symbols'}
        return {'why': ', '.join(b.replace('_', ' ').lower() for b in structural),
                'fix': 'Review ' + ', '.join(dict.fromkeys(sections[b] for b in structural)) + '.'}
    if env is None or mode_of(env) != current['mode'] or (env in ('DEMO', 'LIVE') and current['environment'] != env):
        return {'why': 'The deployment no longer matches the desk’s saved run environment.',
                'fix': 'Review the account and deployment mode, then apply the desk settings.'}
    if env == 'OBSERVE' and handoff.policy(current)['handoff'] != 'SIGNAL_ONLY':
        return {'why': 'The Observe run has a hand-off that can create orders.',
                'fix': 'Set the deployment hand-off to Signal only, then retry.'}
    from .. import platform_mode
    if env == 'LIVE' and not platform_mode.second_person_ok(db, current['proposed_by'], actor):
        return {'why': 'On LIVE, a different person must activate the deployment than the one who proposed it.',
                'fix': 'Ask a different Risk approver to retry the held LIVE run.'}
    if env == 'LIVE':
        from . import governance
        gap = governance.live_evidence_gap(db, current['strategy_version_id'], current['instrument_id'], current.get('timeframe'))
        if gap:
            return {'why': gap, 'fix': 'Complete the required Paper record in Strategies › Evidence.'}
    if resume and env in ('DEMO', 'LIVE'):
        from . import readiness, setup_gates
        if not store.execution_controls(db).get(env, {}).get('trading_enabled'):
            return {'why': f'{env} order sending is off.', 'fix': 'Review order sending in Setup › Controls.'}
        if env == 'LIVE':
            status = readiness.live_policy(db)
            if not status['ok']:
                return {'why': ' '.join(item['detail'] for item in status['unmet']),
                        'fix': 'Review the local LIVE policy in Setup › Controls.'}
        gates = setup_gates.check(db, env, accounts=[current['account_id']], instruments=[current['instrument_id']],
                                  strategies=[current['strategy_id']])
        if gates['blocking']:
            items = [item for group in gates['blocking'] for item in group['items']]
            return {'why': ' '.join(item['text'] for item in items),
                    'fix': ' '.join(dict.fromkeys(item['fix'] for item in items))}
    _set_status(db, dep_id, 'ACTIVE', actor, reason)
    return None


def _converge(db, desk: dict, cfg: Config, result: dict, actor: str, adopt: set[str], activate: bool, reason: str) -> dict:
    """Make the desk's runs match its plan: create, update, adopt, watch, and let go of runs no longer in it."""
    out = {'created': [], 'adopted': [], 'watched': [], 'activated': [], 'held': [], 'released': [], 'updated': []}
    sizing, protect = cfg.processing.sizing.model_dump(), cfg.processing.protect.model_dump(exclude_none=True)
    base_sel = cfg.processing.selection.model_dump()
    wanted = set()
    for r in result['runs']:
        env, mode = r['environment'], r['mode']   # 0.80.0: each run in its account's environment
        execution = execution_of(cfg.output, env)
        dc = cfg.processing.decision
        sel = {**base_sel, 'confirm': r.get('confirm', []),
               'decision': dc.model_dump(mode='json') if dc.route != 'STRATEGY' or dc.ai.role != 'OFF' else None}
        if r['action'] == 'CREATE':
            from . import governance   # 1.25.0 (G-06): a desk's deployment also records its evidence run
            ev = governance.evidence(db, r['version_id'], str(r['instrument_id']))['backtest'] if r.get('version_id') else None
            row = dict(db.execute("""INSERT INTO cfg_deployments(id, strategy_id, strategy_version_id, instrument_id, account_id, data_mapping_id,
                                         note, proposed_by, mode, sizing, signal_expiry_bars, protect, execution, selection, status,
                                         evidence_backtest_id, evidence_source)
                                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'PROPOSED',%s,%s) RETURNING *""",
                                  (uuid4(), r['strategy_id'], r['version_id'], r['instrument_id'], r['account_id'], r['data_mapping_id'],
                                   f"Workspace: {desk['name']}"[:1000], desk['config_by'], mode, Jsonb(sizing), cfg.processing.signal_expiry_bars,
                                   Jsonb(protect), Jsonb(execution), Jsonb(sel), ev['id'] if ev else None, 'MATCHED' if ev else None)).fetchone())
            store.audit(db, actor, 'PROPOSE', 'deployment', row['id'], None, row, f"Created by workspace {desk['name']}")
            db.execute("INSERT INTO ws_runs(workspace_id, deployment_id, role, added_by) VALUES (%s,%s,'OWNED',%s)", (str(desk['id']), str(row['id']), actor))
            out['created'].append(str(row['id']))
            wanted.add(str(row['id']))
            dep_id = str(row['id'])
        elif r['action'] == 'KEEP':
            dep_id = r['deployment_id']
            wanted.add(dep_id)
            if r.get('role') == 'OWNED':
                before = dict(db.execute('SELECT * FROM cfg_deployments WHERE id=%s FOR UPDATE', (dep_id,)).fetchone())
                change = {'strategy_version_id': r['version_id'], 'data_mapping_id': r['data_mapping_id'], 'mode': mode,
                          'sizing': sizing, 'signal_expiry_bars': cfg.processing.signal_expiry_bars, 'protect': protect, 'execution': execution,
                          'selection': sel}
                if any((str(before[k]) if k in ('strategy_version_id', 'data_mapping_id') else before[k]) != v for k, v in change.items()):
                    after = dict(db.execute("""UPDATE cfg_deployments SET strategy_version_id=%s, data_mapping_id=%s, mode=%s, sizing=%s,
                                                  signal_expiry_bars=%s, protect=%s, execution=%s, selection=%s, version=version+1, updated_at=now()
                                               WHERE id=%s RETURNING *""",
                                            (r['version_id'], r['data_mapping_id'], mode, Jsonb(sizing), cfg.processing.signal_expiry_bars,
                                             Jsonb(protect), Jsonb(execution), Jsonb(sel), dep_id)).fetchone())
                    store.audit(db, actor, 'UPDATE', 'deployment', dep_id, before, after, f"Workspace {desk['name']} settings applied")
                    out['updated'].append(dep_id)
        elif r['action'] == 'ADOPT' and r['deployment_id'] in adopt:
            dep_id = r['deployment_id']
            db.execute("""INSERT INTO ws_runs(workspace_id, deployment_id, role, prior_status, added_by) VALUES (%s,%s,'ADOPTED',%s,%s)
                          ON CONFLICT (workspace_id, deployment_id) DO UPDATE SET role='ADOPTED', prior_status=EXCLUDED.prior_status,
                                                                                added_by=EXCLUDED.added_by, added_at=now()""",
                       (str(desk['id']), dep_id, r['status'], actor))
            store.audit(db, actor, 'ADOPT', 'deployment', dep_id, None, {'workspace': str(desk['id']), 'prior_status': r['status']},
                        f"Adopted by workspace {desk['name']} with confirmation")
            if r.get('switch_mode') or env == 'OBSERVE':
                before = dict(db.execute('SELECT * FROM cfg_deployments WHERE id=%s FOR UPDATE', (dep_id,)).fetchone())
                execution = ({**before['execution'], 'handoff': 'SIGNAL_ONLY'} if env == 'OBSERVE' else before['execution'])
                after = dict(db.execute('UPDATE cfg_deployments SET mode=%s, execution=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *',
                                        (mode, Jsonb(execution), dep_id)).fetchone())
                store.audit(db, actor, 'UPDATE', 'deployment', dep_id, before, after,
                            f"Applied {env} scope on adoption by workspace {desk['name']} (confirmed)")
                out['updated'].append(dep_id)
            out['adopted'].append(dep_id)
            wanted.add(dep_id)
        elif r['action'] in ('ADOPT', 'WATCH'):
            db.execute("""INSERT INTO ws_runs(workspace_id, deployment_id, role, added_by) VALUES (%s,%s,'WATCH',%s)
                          ON CONFLICT (workspace_id, deployment_id) DO NOTHING""", (str(desk['id']), r['deployment_id'], actor))
            out['watched'].append(r['deployment_id'])
            wanted.add(r['deployment_id'])
            continue
        else:
            continue
        held = _activate(db, dep_id, actor, reason, env) if activate else None
        _record_activation(db, desk['id'], dep_id, env, held)
        if held:
            out['held'].append({'deployment_id': dep_id, 'run': f"{r['strategy_code']} × {r['symbol']} × {r['account_code']}",
                                'environment': env, **held})
        elif activate:
            out['activated'].append(dep_id)
    for link in db.execute('SELECT r.deployment_id, r.role, d.status FROM ws_runs r JOIN cfg_deployments d ON d.id=r.deployment_id '
                           'WHERE r.workspace_id=%s', (str(desk['id']),)).fetchall():
        dep_id = str(link['deployment_id'])
        if dep_id in wanted:
            continue
        if link['role'] in CONTROL and link['status'] == 'ACTIVE':
            _set_status(db, dep_id, 'PAUSED', actor, f"Removed from workspace {desk['name']}")
        db.execute('DELETE FROM ws_runs WHERE workspace_id=%s AND deployment_id=%s', (str(desk['id']), dep_id))
        store.audit(db, actor, 'RELEASE', 'deployment', dep_id, {'workspace': str(desk['id']), 'role': link['role']}, None,
                    f"No longer in workspace {desk['name']}")
        out['released'].append(dep_id)
    return out


def _record_activation(db, desk_id, dep_id, env: str | None, hold: dict | None) -> None:
    db.execute('UPDATE ws_runs SET run_environment=%s, activation_hold=%s WHERE workspace_id=%s AND deployment_id=%s',
               (env, Jsonb(hold) if hold else None, str(desk_id), str(dep_id)))


def _four_eyes(db, result: dict, actor: str, settings_by: str) -> None:
    from .. import platform_mode
    if 'LIVE' in result['account_environments'].values() and not platform_mode.second_person_ok(db, settings_by, actor):
        raise HTTPException(422, 'On LIVE a different person must start or apply this workspace than the one who last changed its settings.')


def start(db, user, desk_id: UUID, data: StartIn) -> dict:
    desk = _row(db, desk_id, user, lock=True)
    _check_version(desk, data.version)
    if desk['state'] == 'RUNNING':
        raise HTTPException(409, 'This workspace is already running.')
    if desk['staged']:
        raise HTTPException(409, 'Changes are staged. Apply or discard them before starting.')
    cfg = Config.model_validate(desk['config'])
    result = plan(db, cfg, desk_id)
    if not result['ready']:
        raise HTTPException(422, {'message': 'Fix the failed checks before starting.', 'plan': json.loads(json.dumps(result, default=str))})
    _four_eyes(db, result, user.username, desk['config_by'])
    adopt = {str(a) for a in data.adopt}
    unknown = adopt - {r['deployment_id'] for r in result['runs'] if r['action'] == 'ADOPT'}
    if unknown:
        raise HTTPException(409, 'A deployment to adopt is no longer adoptable. Validate again.')
    if not any(r['action'] in ('CREATE', 'KEEP') for r in result['runs']) and not adopt:
        raise HTTPException(422, 'Nothing would run: every run here already exists outside this workspace. '
                                 'Tick the deployments to adopt in the Start window.')
    done = _converge(db, desk, cfg, result, user.username, adopt, True, data.reason)
    after = dict(db.execute("""UPDATE ws_workspaces SET state='RUNNING', state_reason=%s, state_by=%s, state_at=now(), last_check=%s,
                               version=version+1, updated_at=now() WHERE id=%s RETURNING *""",
                            (data.reason, user.username, Jsonb(json.loads(json.dumps(result, default=str))), str(desk_id))).fetchone())
    _audit_desk(db, user.username, 'START', desk, after, data.reason)
    return {**public(db, after), 'result': done}


def apply_staged(db, user, desk_id: UUID, data: StartIn) -> dict:
    desk = _row(db, desk_id, user, lock=True)
    _check_version(desk, data.version)
    if not desk['staged']:
        raise HTTPException(409, 'Nothing is staged.')
    cfg = Config.model_validate(desk['staged'])
    result = plan(db, cfg, desk_id)
    if not result['ready']:
        raise HTTPException(422, {'message': 'The staged settings fail validation.', 'plan': json.loads(json.dumps(result, default=str))})
    _four_eyes(db, result, user.username, desk['staged_by'])
    adopt = {str(a) for a in data.adopt}
    staged_desk = {**desk, 'config_by': desk['staged_by']}
    done = _converge(db, staged_desk, cfg, result, user.username, adopt, desk['state'] == 'RUNNING', data.reason)
    after = dict(db.execute("""UPDATE ws_workspaces SET config=staged, config_by=staged_by, staged=NULL, staged_by=NULL, last_check=%s,
                               version=version+1, updated_at=now() WHERE id=%s RETURNING *""",
                            (Jsonb(json.loads(json.dumps(result, default=str))), str(desk_id))).fetchone())
    _audit_desk(db, user.username, 'APPLY_STAGED', desk, after, data.reason)
    return {**public(db, after), 'result': done}


def _controlled(db, desk_id) -> list[dict]:
    return [dict(r) for r in db.execute("""SELECT d.id, d.status, d.mode, d.proposed_by, d.account_id, d.instrument_id, d.strategy_id
                                           FROM ws_runs r JOIN cfg_deployments d ON d.id=r.deployment_id
                                           WHERE r.workspace_id=%s AND r.role IN ('OWNED','ADOPTED')""", (str(desk_id),)).fetchall()]


def pause(db, user, desk_id: UUID, data: ActIn) -> dict:
    desk = _row(db, desk_id, user, lock=True)
    _check_version(desk, data.version)
    if desk['state'] != 'RUNNING':
        raise HTTPException(409, 'Only a running workspace can be paused.')
    paused = [str(d['id']) for d in _controlled(db, desk_id) if d['status'] == 'ACTIVE']
    for dep in paused:
        _set_status(db, dep, 'PAUSED', user.username, f"Workspace {desk['name']} paused: {data.reason}")
    db.execute("UPDATE ws_runs SET activation_hold=NULL WHERE workspace_id=%s AND role IN ('OWNED','ADOPTED') "
               "AND activation_hold IS NOT NULL", (str(desk_id),))
    after = dict(db.execute("""UPDATE ws_workspaces SET state='PAUSED', state_reason=%s, state_by=%s, state_at=now(), version=version+1,
                               updated_at=now() WHERE id=%s RETURNING *""", (data.reason, user.username, str(desk_id))).fetchone())
    _audit_desk(db, user.username, 'PAUSE', desk, after, data.reason)
    return {**public(db, after), 'result': {'paused': paused}}


def resume(db, user, desk_id: UUID, data: ActIn) -> dict:
    desk = _row(db, desk_id, user, lock=True)
    _check_version(desk, data.version)
    if desk['state'] not in ('PAUSED', 'RUNNING'):
        raise HTTPException(409, 'Only a paused workspace or its held runs can be resumed.')
    from .. import platform_mode
    out = {'activated': [], 'held': []}
    runs = [run for run in _runs(db, desk_id) if run['role'] in CONTROL]
    retry = desk['state'] == 'RUNNING'
    if retry and not any(run['activation_hold'] and run['status'] != 'ACTIVE' for run in runs):
        raise HTTPException(409, 'This workspace has no held runs to retry.')
    for run in runs:
        if run['status'] == 'ACTIVE' or (retry and not run['activation_hold']):
            continue
        dep_id, env = str(run['deployment_id']), run['environment']
        if env == 'LIVE' and not platform_mode.second_person_ok(db, desk['config_by'], user.username):
            held = {'why': 'On LIVE, a different person must resume the run than the one who last edited the desk.',
                    'fix': 'Ask a different Risk approver to retry the held LIVE run.'}
        else:
            held = _activate(db, dep_id, user.username, f"Workspace {desk['name']} resumed: {data.reason}", env, resume=True)
        _record_activation(db, desk_id, dep_id, env, held)
        if held:
            out['held'].append({'deployment_id': dep_id, 'run': f"{run['strategy_code']} × {run['symbol']} × {run['account_code']}",
                                'environment': env, **held})
        else:
            out['activated'].append(dep_id)
    state = 'RUNNING' if out['activated'] or any(run['status'] == 'ACTIVE' for run in runs) else 'PAUSED'
    after = dict(db.execute("""UPDATE ws_workspaces SET state=%s, state_reason=%s, state_by=%s, state_at=now(), version=version+1,
                               updated_at=now() WHERE id=%s RETURNING *""", (state, data.reason, user.username, str(desk_id))).fetchone())
    _audit_desk(db, user.username, 'RESUME', desk, after, data.reason)
    return {**public(db, after), 'result': out}


def stop(db, user, desk_id: UUID, data: StopIn) -> tuple[dict, dict]:
    """Stop new decisions (pause every controlled run). Returns the desk and the follow-up the policy asks for; the caller
    runs it after this transaction commits, through trading.oms."""
    desk = _row(db, desk_id, user, lock=True)
    _check_version(desk, data.version)
    if desk['state'] == 'STOPPED':
        raise HTTPException(409, 'This workspace is already stopped.')
    policy = data.policy or Config.model_validate(desk['config']).output.stop_policy
    if policy == 'CLOSE_POSITIONS' and not data.confirm_close:
        raise HTTPException(422, "Closing this workspace's positions sends closing orders. Confirm to continue.")
    deps = _controlled(db, desk_id)
    for d in deps:
        if d['status'] == 'ACTIVE':
            _set_status(db, d['id'], 'PAUSED', user.username, f"Workspace {desk['name']} stopped: {data.reason}")
    after = dict(db.execute("""UPDATE ws_workspaces SET state='STOPPED', state_reason=%s, state_by=%s, state_at=now(), version=version+1,
                               updated_at=now() WHERE id=%s RETURNING *""", (data.reason, user.username, str(desk_id))).fetchone())
    _audit_desk(db, user.username, 'STOP', desk, after, f'{policy}: {data.reason}')
    return public(db, after), {'policy': policy, 'deployments': [str(d['id']) for d in deps], 'reason': data.reason}


def stop_follow_up(actor: str, follow: dict) -> dict:
    """Cancel working orders (never one with an UNKNOWN outcome) and, if asked, close positions — each through trading.oms,
    which checks risk and audits. Runs after the stop has committed, so the runs are already paused."""
    out = {'cancelled': [], 'cancel_failed': [], 'unknown': [], 'close_orders': [], 'close_failed': []}
    if follow['policy'] == 'KEEP' or not follow['deployments']:
        return out
    with store.transaction('read') as db:
        orders = db.execute('SELECT id, state FROM oms_orders WHERE deployment_id = ANY(%s) AND state = ANY(%s) ORDER BY created_at',
                            (follow['deployments'], list(oms.OPEN))).fetchall()
    for o in orders:
        if o['state'] == 'UNKNOWN':
            out['unknown'].append(str(o['id']))   # resolved by querying the broker or an operator, never cancelled blind
            continue
        if o['state'] == 'REPLACE_PENDING':   # an amendment awaits the broker's answer: looked up, not cancelled blind
            out['unknown'].append(str(o['id']))
            continue
        if o['state'] == 'CANCEL_PENDING':
            continue
        try:
            oms.cancel(actor, o['id'], f"Workspace stop: {follow['reason']}"[:500])
            out['cancelled'].append(str(o['id']))
        except HTTPException as exc:
            out['cancel_failed'].append({'order_id': str(o['id']), 'why': str(exc.detail)})
    if follow['policy'] == 'CLOSE_POSITIONS':
        with store.transaction('write') as db:
            rows = db.execute('SELECT p.*, d.strategy_id FROM pf_positions p JOIN cfg_deployments d ON d.id=p.deployment_id '
                              'WHERE p.deployment_id = ANY(%s) AND p.quantity <> 0 ORDER BY p.id', (follow['deployments'],)).fetchall()
            key = uuid4().hex
            for r in rows:
                qty = oms.D(r['quantity'])
                try:
                    with db.transaction():
                        o = oms.place(db, account_id=r['account_id'], instrument_id=r['instrument_id'], side='SELL' if qty > 0 else 'BUY',
                                      quantity=abs(qty), mode=r['mode'], deployment={'id': r['deployment_id'], 'strategy_id': r['strategy_id']},
                                      seed=f"desk-close:{key}:{r['id']}", actor=actor, source='FLATTEN', flatten=True)
                        store.audit(db, actor, 'FLATTEN_POSITION', 'order', o['id'], None, o, f"Workspace stop: {follow['reason']}")
                        out['close_orders'].append({'order_id': str(o['id']), 'state': o['state']})
                except HTTPException as exc:
                    out['close_failed'].append({'position_id': str(r['id']), 'why': str(exc.detail)})
        if any(c['state'] != 'FILLED' for c in out['close_orders']):
            from . import execution
            execution.dispatch_soon()
    return out


def emergency(db, user, desk_id: UUID, reason: str) -> dict:
    """Engage a deployment-scoped kill switch on every run this desk controls and pause them. Releasing is done in Risk."""
    desk = _row(db, desk_id, user, lock=True)
    switches = []
    for d in _controlled(db, desk_id):
        sw = risk.engage(user.username, risk.KillIn(scope='DEPLOYMENT', target_id=d['id'], reason=f"Workspace {desk['name']} emergency stop: {reason}"[:500]), db=db)
        switches.append(str(sw['id']))
        if d['status'] == 'ACTIVE':
            _set_status(db, d['id'], 'PAUSED', user.username, f'Emergency stop: {reason}')
    after = dict(db.execute("""UPDATE ws_workspaces SET state='STOPPED', state_reason=%s, state_by=%s, state_at=now(), version=version+1,
                               updated_at=now() WHERE id=%s RETURNING *""", (f'Emergency stop: {reason}'[:500], user.username, str(desk_id))).fetchone())
    _audit_desk(db, user.username, 'EMERGENCY_STOP', desk, after, reason)
    return {**public(db, after), 'result': {'kill_switches': switches}}


def release_run(db, user, desk_id: UUID, deployment_id: UUID, version: int) -> dict:
    """Let go of one run. A controlled run that is active is paused first (its status before adoption is not restored:
    nothing starts again without a person activating it in Strategies)."""
    desk = _row(db, desk_id, user, lock=True)
    _check_version(desk, version)
    link = db.execute('SELECT * FROM ws_runs WHERE workspace_id=%s AND deployment_id=%s', (str(desk_id), str(deployment_id))).fetchone()
    if not link:
        raise HTTPException(404, 'This run is not part of the workspace.')
    dep = db.execute('SELECT status FROM cfg_deployments WHERE id=%s', (str(deployment_id),)).fetchone()
    if link['role'] in CONTROL and dep['status'] == 'ACTIVE':
        _set_status(db, deployment_id, 'PAUSED', user.username, f"Released from workspace {desk['name']}")
    db.execute('DELETE FROM ws_runs WHERE workspace_id=%s AND deployment_id=%s', (str(desk_id), str(deployment_id)))
    store.audit(db, user.username, 'RELEASE', 'deployment', deployment_id, dict(link), None, f"Released from workspace {desk['name']}")
    after = dict(db.execute('UPDATE ws_workspaces SET version=version+1, updated_at=now() WHERE id=%s RETURNING *', (str(desk_id),)).fetchone())
    return public(db, after)


def delete(db, user, desk_id: UUID, version: int) -> None:
    desk = _row(db, desk_id, user, lock=True)
    _check_version(desk, version)
    if desk['owner'] != user.username and not user.has('ADMIN'):
        raise HTTPException(403, 'Only the owner can delete this workspace.')
    if desk['state'] != 'STOPPED':
        raise HTTPException(422, 'Stop the workspace before deleting it.')
    db.execute('DELETE FROM ws_workspaces WHERE id=%s', (str(desk_id),))   # runs stay as (paused) deployments in Strategies
    _audit_desk(db, user.username, 'DELETE', desk, None)


# ---------- test run and results ----------

def test_run(db, user, desk_id: UUID) -> dict:
    """A read-only research scan of the desk's instruments and strategies: no runs, no orders."""
    from ..strategy_scan_runs import _public, create_scan_run
    from ..strategy_studio import SignalScanIn, resolve_scan_scope
    from .common import data_source
    desk = _row(db, desk_id, user, lock=True)
    cfg = Config.model_validate(desk['staged'] or desk['config'])
    result = plan(db, cfg, desk_id)
    # 0.74.0: the exact pairs the desk would run — its version (pinned, latest approved, or an Observe shadow draft)
    # and its data source — never the scanner's own latest-approved version or freshest feed.
    pairs, seen = [], set()
    for r in result['runs']:
        if (r['symbol'], r['strategy_code']) in seen:
            continue
        m = db.execute('SELECT connection_id, account_id FROM cfg_symbol_mappings WHERE id=%s', (r['data_mapping_id'],)).fetchone()
        src = m and data_source(db, {'data_connection_id': m['connection_id'], 'data_symbol': r['data_symbol'],
                                     'data_mapping_account': m['account_id'], 'account_id': r['account_id']})
        if not src:
            continue
        seen.add((r['symbol'], r['strategy_code']))
        pairs.append({'instrument_symbol': r['symbol'], 'strategy_code': r['strategy_code'], 'strategy_version_id': r['version_id'],
                      'account_id': str(src[0]), 'broker_symbol': src[1]})
    if not pairs:
        raise HTTPException(422, 'Choose instruments with a price source and strategies that can run here first.')
    prior = desk['test_run_id'] and db.execute('SELECT status FROM studio_scan_runs WHERE id=%s', (str(desk['test_run_id']),)).fetchone()
    if prior and prior['status'] in ('QUEUED', 'RUNNING'):
        raise HTTPException(409, 'A test run is already in progress.')
    sel = cfg.processing.selection
    prot = cfg.processing.protect
    if sel.enabled:   # the desk's effective exits: the selection policy's, else its ATR stop and target
        stop_atr, reward_risk = sel.stop_atr, sel.target_r
    else:
        stop_atr = prot.stop_atr or '1.5'
        reward_risk = str(round(Decimal(prot.take_atr) / Decimal(stop_atr), 2)) if prot.take_atr else '2'
    request = SignalScanIn(instrument_symbols=sorted({p['instrument_symbol'] for p in pairs}),
                           strategy_codes=sorted({p['strategy_code'] for p in pairs}),
                           stop_atr=max(Decimal('0.1'), min(Decimal('20'), Decimal(stop_atr))).quantize(Decimal('0.01')),
                           reward_risk=max(Decimal('0.1'), min(Decimal('20'), Decimal(reward_risk))).quantize(Decimal('0.01')), pairs=pairs)
    instruments, strategies = resolve_scan_scope(db, request)
    row = create_scan_run(db, user.username, 'instrument', request, instruments, strategies, f"Test: {desk['name']}"[:80])
    db.execute('UPDATE ws_workspaces SET test_run_id=%s WHERE id=%s', (row['id'], str(desk_id)))
    store.audit(db, user.username, 'TEST_RUN', 'workspace', desk_id, None, {'scan_run': str(row['id'])}, 'No runs, no orders')
    return _public(row)


def test_status(db, user, desk_id: UUID) -> dict | None:
    from ..strategy_scan_runs import _public
    desk = _row(db, desk_id, user)
    if not desk['test_run_id']:
        return None
    row = db.execute('SELECT * FROM studio_scan_runs WHERE id=%s', (str(desk['test_run_id']),)).fetchone()
    return _public(row) if row else None


TABS = ('runs', 'signals', 'decisions', 'orders', 'positions', 'log')


def results(db, user, desk_id: UUID, tab: str, limit: int = 100) -> list[dict]:
    _row(db, desk_id, user)
    ids = [str(r['deployment_id']) for r in db.execute('SELECT deployment_id FROM ws_runs WHERE workspace_id=%s', (str(desk_id),)).fetchall()]
    if tab == 'runs':
        return [store.clean(r) for r in _runs(db, desk_id)]
    if tab == 'log':
        return [store.clean(dict(r)) for r in db.execute(
            """SELECT occurred_at, actor, action, entity, entity_id, reason FROM cfg_audit_log
               WHERE (entity='workspace' AND entity_id=%s) OR (entity='deployment' AND entity_id = ANY(%s))
               ORDER BY occurred_at DESC, id DESC LIMIT %s""", (str(desk_id), ids, limit)).fetchall()]
    if not ids:
        return []
    q = {
        'signals': """SELECT x.id, x.created_at AS at, i.symbol, x.timeframe, st.code AS strategy_code, x.side, x.strength, x.state,
                             x.explanation, x.reasons, a.code AS account_code, x.deployment_id
                      FROM tr_signals x JOIN cfg_instruments i ON i.id=x.instrument_id JOIN cfg_accounts a ON a.id=x.account_id
                      LEFT JOIN cfg_strategies st ON st.id=x.strategy_id WHERE x.deployment_id = ANY(%s)
                      ORDER BY x.created_at DESC, x.id DESC LIMIT %s""",
        'decisions': """SELECT x.id, x.created_at AS at, i.symbol, st.code AS strategy_code, x.outcome, x.handoff, x.side, x.quantity,
                               x.target, x.reasons, x.sizing_note, x.order_id, x.expires_at, a.code AS account_code, x.deployment_id
                        FROM tr_intents x JOIN cfg_instruments i ON i.id=x.instrument_id JOIN cfg_accounts a ON a.id=x.account_id
                        JOIN cfg_deployments d ON d.id=x.deployment_id JOIN cfg_strategies st ON st.id=d.strategy_id
                        WHERE x.deployment_id = ANY(%s) ORDER BY x.created_at DESC, x.id DESC LIMIT %s""",
        'orders': """SELECT o.id, o.created_at AS at, i.symbol, st.code AS strategy_code, o.side, o.quantity, o.filled_qty, o.state, o.mode,
                            o.source, a.code AS account_code, o.deployment_id,
                            (SELECT reasons FROM risk_decisions r WHERE r.order_id=o.id ORDER BY r.at DESC LIMIT 1) AS risk_reasons
                     FROM oms_orders o JOIN cfg_instruments i ON i.id=o.instrument_id JOIN cfg_accounts a ON a.id=o.account_id
                     LEFT JOIN cfg_deployments d ON d.id=o.deployment_id LEFT JOIN cfg_strategies st ON st.id=d.strategy_id
                     WHERE o.deployment_id = ANY(%s) ORDER BY o.created_at DESC, o.id DESC LIMIT %s""",
        'positions': """SELECT p.id, p.updated_at AS at, i.symbol, st.code AS strategy_code, p.mode, p.quantity, p.avg_price, p.realised_pnl,
                               p.currency, p.stop_loss, p.take_profit, a.code AS account_code, p.deployment_id
                        FROM pf_positions p JOIN cfg_instruments i ON i.id=p.instrument_id JOIN cfg_accounts a ON a.id=p.account_id
                        JOIN cfg_deployments d ON d.id=p.deployment_id JOIN cfg_strategies st ON st.id=d.strategy_id
                        WHERE p.deployment_id = ANY(%s) AND p.quantity <> 0 ORDER BY i.symbol, p.id LIMIT %s""",
    }[tab]
    return [store.clean(dict(r)) for r in db.execute(q, (ids, limit)).fetchall()]


# ---------- import a saved per-user layout ----------

def import_layout(db, user, number: int) -> dict:
    row = db.execute('SELECT value FROM cfg_user_prefs WHERE username=%s AND key=%s', (user.username, PREF_KEY)).fetchone()
    if not row:
        raise HTTPException(404, 'You have no saved layouts.')
    layout = Layouts.model_validate(row['value'])
    w = next((x for x in layout.items if x.number == number), None)
    if not w:
        raise HTTPException(404, 'That saved layout was not found.')
    if db.execute('SELECT 1 FROM ws_workspaces WHERE legacy_user=%s AND legacy_number=%s', (user.username, number)).fetchone():
        raise HTTPException(409, 'This layout was already imported.')
    symbols = list((w.scan.instrument_symbols if w.scan else []) or [])
    codes = list((w.scan.strategy_codes if w.scan else []) or [])
    ins = [str(r['id']) for r in db.execute('SELECT id FROM cfg_instruments WHERE symbol = ANY(%s) ORDER BY symbol', (symbols,)).fetchall()]
    if w.instrument and str(w.instrument) not in ins:
        ins.insert(0, str(w.instrument))
    strats = [{'strategy_id': str(r['id'])} for r in db.execute('SELECT id FROM cfg_strategies WHERE code = ANY(%s) ORDER BY code', (codes,)).fetchall()]
    accounts = list(dict.fromkeys(str(a) for a in ([w.account] if w.account else []) + list(w.mapping_accounts)))
    sources = []
    if w.source:
        c = db.execute('SELECT connection_id FROM cfg_accounts WHERE id=%s', (str(w.source),)).fetchone()
        sources = [str(c['connection_id'])] if c else []
    cfg = Config.model_validate({'input': {'sources': sources, 'instruments': ins, 'timeframes': [w.timeframe]},
                                 'processing': {'strategies': strats}, 'output': {'environment': w.mode, 'accounts': accounts}})
    created = create(db, user, DeskIn(name=(w.name or f'My Workspace {w.number}')[:80], config=cfg))
    db.execute('UPDATE ws_workspaces SET legacy_user=%s, legacy_number=%s WHERE id=%s', (user.username, number, created['id']))
    return {**created, 'legacy_user': user.username, 'legacy_number': number}
