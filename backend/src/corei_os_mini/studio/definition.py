"""The strategy definition, schema 2 (1.31.0, DEC-180): one document per strategy version that the Studio edits, the
backtest tests, the gates judge and the runtime runs.

Why it exists: a Studio strategy passed through four records (Studio draft → calculation graph → strategy version →
deployment) and each tool kept its own copy, so intent was lost at every hand-off. The definition holds every layer
(LEAN's universe → alpha → portfolio → risk → execution, plus timeframes and context, the trade plan and the test
settings); the version's algorithm and parameters are composed from it, so the runtime and the backtest run exactly
what the Studio shows.
Purpose: Definition (pydantic, schema 2); compose(definition) → (algorithm, parameters) for the version;
from_version(db, version) → the stored definition or one built from an existing version (old versions keep running
unchanged); logic_hash(db, version) — the same fingerprint as 1.30.0's (algorithm, parameters, universe), so gates,
compliance and the Studio agree; store(db, version, definition) (si_definitions).
Must never: change an approved version; guess a value the user did not give (an empty layer stays empty); hold secrets.
Dependencies: trading.algorithms, strategy_registry.validate_parameters, stratintel.definitions. Consumers:
studio.service, studio.views, studio.research, studio_api.
Architectural position: Stage 4, the strategy contract.
"""
from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Literal

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

TF = Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1']
SPLIT = ('timeframe', 'direction', 'allowed_regimes', 'blocked_volatility', 'confirm')   # parameters held in their own layers


class _M(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ContractRule(_M):
    """F&O: which contract the strategy trades, resolved at each bar (not a fixed contract)."""
    underlying: str = Field(pattern=r'^[A-Z0-9&_-]{1,40}$')
    expiry: Literal['NEAREST_WEEKLY', 'NEAREST_MONTHLY', 'NEXT_MONTHLY'] = 'NEAREST_WEEKLY'
    instrument: Literal['FUTURE', 'CE', 'PE'] = 'FUTURE'
    strike: Literal['ATM', 'OFFSET_STEPS', 'DELTA'] = 'ATM'
    offset_steps: int = Field(0, ge=-50, le=50)
    delta: Decimal | None = Field(None, gt=0, lt=1)
    roll_days_before_expiry: int = Field(1, ge=0, le=30)


class Universe(_M):
    applies_to: list[str] = Field(default_factory=list, max_length=500)
    contract_rule: ContractRule | None = None
    note: str = Field('', max_length=500)


class Timeframes(_M):
    base: TF = 'H1'
    confirm: list[dict] = Field(default_factory=list, max_length=8)   # trading.algorithms.ConfirmRule


class Context(_M):
    allowed_regimes: list[str] = Field(default_factory=list, max_length=4)
    blocked_volatility: list[str] = Field(default_factory=list, max_length=3)
    regime_check: Literal['INHERIT', 'OFF', 'WARN', 'REFUSE'] = 'INHERIT'   # the live check (stratintel), INHERIT = the mode's setting


class Logic(_M):
    kind: Literal['ALGORITHM', 'ENSEMBLE', 'OPTIONS_STRUCTURE'] = 'ALGORITHM'
    algorithm: str = 'RULES'
    parameters: dict = Field(default_factory=dict)   # without the keys held in Timeframes / Context
    direction: Literal['BOTH', 'LONG_ONLY', 'SHORT_ONLY'] = 'BOTH'
    structure: dict | None = None                    # options: the stratintel.options PreviewIn of the structure + Greeks limits


class Plan(_M):
    stop_atr: Decimal | None = Field(None, gt=0, le=50)
    target_r: Decimal | None = Field(None, gt=0, le=50)
    trailing_atr: Decimal | None = Field(None, gt=0, le=50)
    time_exit_bars: int | None = Field(None, ge=1, le=10000)
    re_entry_wait_bars: int = Field(0, ge=0, le=10000)


class TestSettings(_M):
    account_id: str | None = None
    broker_symbol: str | None = None
    days: int = Field(365, ge=1, le=3650)                    # the window: the last N days, unless a fixed window is given
    range_from: datetime | None = None
    range_to: datetime | None = None
    quantity: Decimal = Field(Decimal(1), gt=0)
    starting_capital: Decimal = Field(Decimal(100000), gt=0)
    spread_ticks: int = Field(0, ge=0, le=100000)
    commission_per_lot: Decimal = Field(Decimal(0), ge=0)
    slippage_bps: Decimal = Field(Decimal(0), ge=0, le=1000)
    fill_model: Literal['NEXT_OPEN', 'RECORDED_SPREAD'] = 'NEXT_OPEN'
    cost_model: Literal['FLAT', 'SCHEDULE'] = 'FLAT'
    latency_bars: int = Field(0, ge=0, le=50)
    other_markets: list[str] = Field(default_factory=list, max_length=20)   # broker symbols for the other-markets retest
    other_timeframes: list[TF] = Field(default_factory=list, max_length=6)


class Definition(_M):
    schema_version: Literal[2] = 2
    universe: Universe = Field(default_factory=Universe)
    timeframes: Timeframes = Field(default_factory=Timeframes)
    context: Context = Field(default_factory=Context)
    logic: Logic = Field(default_factory=Logic)
    plan: Plan = Field(default_factory=Plan)
    sizing: dict = Field(default_factory=dict)      # the deployment Sizing model's fields (default for new runs)
    risk: dict = Field(default_factory=dict)        # strategy limits {kind: value} and Greeks limits for options
    execution: dict = Field(default_factory=dict)   # order type, algorithm, hand-off, slippage limit, leg order
    test_settings: TestSettings = Field(default_factory=TestSettings)
    notes: str = Field('', max_length=4000)


def protect(d: Definition) -> dict:
    """The deployment's protective exits from the plan (stop in ATRs, target = stop × R)."""
    if not d.plan.stop_atr:
        return {}
    out = {'stop_atr': str(d.plan.stop_atr)}
    if d.plan.target_r:
        out['take_atr'] = str((d.plan.stop_atr * d.plan.target_r).quantize(Decimal('0.000001')).normalize())
    return out


def compose(d: Definition) -> tuple[str, dict]:
    """The version's algorithm and parameters from the definition (what the runtime and the backtest run)."""
    algorithm = 'ENSEMBLE' if d.logic.kind == 'ENSEMBLE' else d.logic.algorithm
    p = {k: v for k, v in (d.logic.parameters or {}).items() if k not in SPLIT}
    p |= {'timeframe': d.timeframes.base, 'direction': d.logic.direction}
    if d.context.allowed_regimes:
        p['allowed_regimes'] = d.context.allowed_regimes
    if d.context.blocked_volatility:
        p['blocked_volatility'] = d.context.blocked_volatility
    if d.timeframes.confirm:
        p['confirm'] = d.timeframes.confirm
    return algorithm, p


def from_parameters(algorithm: str, parameters: dict, applies_to: list | None = None) -> Definition:
    """The definition of an existing version (its algorithm and parameters split into the layers)."""
    p = dict(parameters or {})
    return Definition(universe=Universe(applies_to=list(applies_to or [])),
                      timeframes=Timeframes(base=p.get('timeframe', 'H1'), confirm=p.get('confirm') or []),
                      context=Context(allowed_regimes=p.get('allowed_regimes') or [], blocked_volatility=p.get('blocked_volatility') or []),
                      logic=Logic(kind='ENSEMBLE' if algorithm == 'ENSEMBLE' else 'ALGORITHM', algorithm=algorithm,
                                  parameters={k: v for k, v in p.items() if k not in SPLIT}, direction=p.get('direction', 'BOTH')))


def from_version(db, version: dict) -> Definition:
    row = db.execute('SELECT definition FROM si_definitions WHERE strategy_version_id=%s', (str(version['id']),)).fetchone()
    if row and row['definition']:
        d = Definition.model_validate(row['definition'])
        # the version is the authority for what runs: an approved version's algorithm and parameters win if they differ
        algo, params = compose(d)
        if algo != version['algorithm'] or params != _clean(version['parameters']):
            fresh = from_parameters(version['algorithm'], version['parameters'], d.universe.applies_to)
            return d.model_copy(update={'logic': fresh.logic.model_copy(update={'structure': d.logic.structure}), 'timeframes': fresh.timeframes,
                                        'context': fresh.context.model_copy(update={'regime_check': d.context.regime_check})})
        return d
    s = db.execute('SELECT applies_to FROM cfg_strategies WHERE id=%s', (str(version['strategy_id']),)).fetchone()
    d = from_parameters(version['algorithm'], version['parameters'], (s or {}).get('applies_to'))
    dep = db.execute('SELECT sizing, protect, execution FROM cfg_deployments WHERE strategy_version_id=%s ORDER BY created_at LIMIT 1',
                     (str(version['id']),)).fetchone()
    if dep:   # the first deployment's settings become the version's defaults (shown, not forced on other runs)
        d = d.model_copy(update={'sizing': dict(dep['sizing'] or {}), 'execution': dict(dep['execution'] or {}),
                                 'plan': _plan_from_protect(dep['protect'] or {})})
    return d


def _plan_from_protect(protect: dict) -> Plan:
    try:
        stop, take = protect.get('stop_atr'), protect.get('take_atr')
        return Plan(stop_atr=Decimal(stop) if stop else None,
                    target_r=(Decimal(take) / Decimal(stop)).quantize(Decimal('0.01')) if stop and take else None)
    except Exception:  # noqa: BLE001 - an unknown protect shape stays on the deployment
        return Plan()


def _clean(x):
    return json.loads(json.dumps(x, default=str))


def logic_hash(db, version: dict) -> str:
    from ..stratintel import definitions
    s = db.execute('SELECT applies_to FROM cfg_strategies WHERE id=%s', (str(version['strategy_id']),)).fetchone()
    params = dict(version['parameters'] or {})
    return definitions.logic_hash({'signal': {'algorithm': version['algorithm'], 'parameters': params, 'timeframe': params.get('timeframe')},
                                   'universe': {'applies_to': list((s or {}).get('applies_to') or [])}})


def tested_hash(db, backtest: dict, strategy_id) -> str:
    """The logic hash of what a backtest actually ran (its stored algorithm and parameters)."""
    return logic_hash(db, {'strategy_id': strategy_id, 'algorithm': backtest['algorithm'], 'parameters': backtest['parameters']})


def store(db, version: dict, d: Definition) -> str:
    from ..stratintel import definitions
    layers = definitions.build(db, version)
    h = logic_hash(db, version)
    kind = 'OPTIONS_STRUCTURE' if d.logic.structure else ('GRAPH' if version['algorithm'] == 'GRAPH' else 'RULES')
    db.execute("""INSERT INTO si_definitions(strategy_version_id, kind, layers, hash, schema_version, definition) VALUES (%s,%s,%s,%s,2,%s)
                  ON CONFLICT (strategy_version_id) DO UPDATE SET kind=EXCLUDED.kind, layers=EXCLUDED.layers, hash=EXCLUDED.hash,
                  schema_version=2, definition=EXCLUDED.definition""",
               (str(version['id']), kind, Jsonb(_clean(layers)), h, Jsonb(_clean(d.model_dump(mode='json')))))
    return h


def views(d: Definition) -> list[str]:
    """The Studio views that can show this definition."""
    out = ['CODE']
    if d.logic.algorithm == 'RULES' and d.logic.kind == 'ALGORITHM':
        out += ['GUIDED', 'RULES']
    if d.logic.algorithm == 'GRAPH':
        out.append('GRAPH')
    if d.logic.structure:
        out.append('OPTIONS')
    return out
