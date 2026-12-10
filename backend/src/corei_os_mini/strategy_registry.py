"""Strategy registry and deployment matrix.

Owns: strategies, immutable strategy versions with an approval lifecycle, the
algorithm catalogue (which rules exist and what parameters they take), and
deployments: explicit strategy-version × instrument × account rows that name their
market-data source. Readiness explains every reason a deployment cannot trade.
A strategy may name the instruments it applies to (0.75.0, `applies_to`; empty = any).
1.25.0 (G-06): each deployment stores the backtest that justified it (`evidence_backtest_id`: the run the proposer
chose, or the best match COREI found for this version, instrument and timeframe) and every read shows how that run
differs from what the deployment trades (`evidence.deviations`: no run, another instrument, timeframe or parameters).
A deviation never blocks Paper or DEMO by itself; LIVE keeps its own per-instrument evidence gate. Must never: record a
backtest of another version as a deployment's evidence.

Does not own: signal generation (strategy.py), risk limits, or order submission.

Permissions: Trading operations creates and edits; Risk approver approves versions
and activates deployments. On LIVE accounts the activating approver must be a
different person from the one who proposed the deployment (Blueprint §15).
"""
from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from . import config_store as store
from .operator_auth import Principal, current_user, require_role

router = APIRouter(prefix='/api/config', tags=['strategies'])
_ops = require_role('TRADING_OPS')
_approver = require_role('RISK_APPROVER')
_ops_or_approver = require_role('TRADING_OPS', 'RISK_APPROVER')


# ---------- algorithm catalogue ----------

class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


# The algorithms (pure functions shared by the live runtime and the backtest) and their parameter models.
from .trading.algorithms import ALGORITHMS  # noqa: E402


def validate_parameters(algorithm: str, parameters: object) -> dict:
    spec = ALGORITHMS.get(algorithm)
    if not spec:
        raise HTTPException(422, f'Unknown algorithm {algorithm}. Choose one of: {", ".join(ALGORITHMS)}.')
    if algorithm == 'GRAPH':   # pin the approved calculation graph version inside the strategy version (DEC-93)
        from .trading.algorithms import resolve_graph
        with store.transaction('read') as db:
            parameters = resolve_graph(db, parameters if isinstance(parameters, dict) else {})
    if algorithm == 'ENSEMBLE':   # 1.31.0 (SI-23): pin each member's approved algorithm and parameters
        from .trading.algorithms import resolve_ensemble
        with store.transaction('read') as db:
            parameters = resolve_ensemble(db, parameters if isinstance(parameters, dict) else {})
    if algorithm == 'SIGNAL_BLEND' and isinstance(parameters, dict) and any(   # 1.26.0 (CR-31): pin named signal definitions
            isinstance(c, dict) and c.get('definition') and c.get('definition_version') is None for c in parameters.get('components') or []):
        from .trading.algorithms import resolve_blend_definitions
        with store.transaction('read') as db:
            parameters = resolve_blend_definitions(db, parameters)
    try:
        return spec['model'].model_validate(parameters).model_dump(mode='json')
    except ValidationError as exc:
        raise HTTPException(422, [{'field': 'parameters.' + '.'.join(str(p) for p in e['loc']) if e['loc'] else 'parameters',
                                   'message': e['msg'].removeprefix('Value error, ')} for e in exc.errors()]) from None


# ---------- inputs ----------

Code = Annotated[str, BeforeValidator(lambda v: v.strip().upper() if isinstance(v, str) else v),
                 StringConstraints(pattern=r'^[A-Z][A-Z0-9_]{1,31}$')]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class StrategyIn(_Strict):
    code: Code
    name: Name
    description: Text = ''
    status: Literal['ACTIVE', 'RETIRED'] = 'ACTIVE'
    # 0.75.0: the instruments it may run on (registered symbols); None or empty = any. Enforced everywhere it runs.
    applies_to: list[Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=1, max_length=64)]] | None = \
        Field(None, max_length=500)


class VersionIn(_Strict):
    algorithm: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, max_length=64)]
    parameters: dict
    notes: Text = ''


class Sizing(_Strict):
    """How big each order is (risk rounds it down to the lot step and checks it against limits)."""
    method: Literal['FIXED_QTY', 'RISK_PCT', 'FIXED_NOTIONAL'] = 'FIXED_QTY'
    quantity: Annotated[str, StringConstraints(pattern=r'^\d+(\.\d{1,12})?$')] | None = '1'   # FIXED_QTY: contracts / lots
    risk_pct: Annotated[str, StringConstraints(pattern=r'^\d+(\.\d{1,6})?$')] | None = None   # RISK_PCT: % of equity at risk per trade
    atr_multiple: Annotated[str, StringConstraints(pattern=r'^\d+(\.\d{1,6})?$')] | None = None  # RISK_PCT: stop distance in ATRs
    notional: Annotated[str, StringConstraints(pattern=r'^\d+(\.\d{1,2})?$')] | None = None     # FIXED_NOTIONAL: value per order, account currency

    @model_validator(mode='after')
    def _complete(self) -> 'Sizing':
        need = {'FIXED_QTY': ('quantity',), 'RISK_PCT': ('risk_pct', 'atr_multiple'), 'FIXED_NOTIONAL': ('notional',)}[self.method]
        missing = [n for n in need if not getattr(self, n) or float(getattr(self, n)) <= 0]
        if missing:
            raise ValueError(f"sizing {self.method} needs {', '.join(missing)} above zero")
        if self.method == 'RISK_PCT' and float(self.risk_pct) > 10:
            raise ValueError('risk_pct above 10% per trade is refused')
        return self


class Protect(_Strict):
    """Protective exits in ATRs of the strategy timeframe from the entry price (blank: none). A RISK_PCT size without a
    stop here uses its own atr_multiple as the stop, so the stop it sizes for is the stop that is placed."""
    stop_atr: Annotated[str, StringConstraints(pattern=r'^\d+(\.\d{1,6})?$')] | None = None
    take_atr: Annotated[str, StringConstraints(pattern=r'^\d+(\.\d{1,6})?$')] | None = None


class DeploymentIn(_Strict):
    strategy_id: UUID
    strategy_version_id: UUID
    instrument_id: UUID
    account_id: UUID
    data_mapping_id: UUID
    allocation_weight_bps: int = Field(10_000, ge=1, le=10_000)
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ''
    # PAPER: simulated by COREI at live prices. BROKER: real orders to the account (needs the order adapter and order sending on).
    mode: Literal['PAPER', 'BROKER'] = 'PAPER'
    role: Literal['RUN', 'SHADOW'] = 'RUN'      # 1.32.0: SHADOW records decisions only (never orders), beside the RUN
    origin: Literal['STRATEGIES', 'STUDIO', 'DESK', 'CHALLENGER', 'ROLL'] = 'STRATEGIES'
    sizing: Sizing = Field(default_factory=Sizing)
    signal_expiry_bars: int = Field(2, ge=1, le=500)
    protect: Protect = Field(default_factory=Protect)
    realign: bool = True   # retry a decision that was not executed (refused, rejected, expired) on the next bar
    # 1.19.0 (S-4.6): run this deployment on another timeframe than the version's (None = the version's own).
    timeframe: Literal['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] | None = None
    # 1.25.0 (G-06): the backtest this deployment is based on (None = COREI matches one for version, instrument, timeframe).
    evidence_backtest_id: UUID | None = None
    # 1.26.0 (CR-22): a backup price feed (another symbol mapping of the same instrument) and when to switch to it.
    backup_data_mapping_id: UUID | None = None
    failover_after_seconds: int | None = Field(None, ge=30, le=86400)


class Versioned(_Strict):
    version: int = Field(ge=1)


def _parse(model: type[BaseModel], payload: object) -> BaseModel:
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(422, [{'field': '.'.join(str(p) for p in e['loc']) or 'record',
                                   'message': e['msg'].removeprefix('Value error, ')} for e in exc.errors()]) from None


def _no_store(response: Response) -> None:
    response.headers['Cache-Control'] = 'no-store'


def _locked(db, table: str, record_id: UUID, version: int, label: str) -> dict:
    row = db.execute(f'SELECT * FROM {table} WHERE id=%s FOR UPDATE', (record_id,)).fetchone()
    if not row:
        raise HTTPException(404, f'{label.capitalize()} not found.')
    if row['version'] != version:
        raise HTTPException(409, f'This {label} was changed by someone else. Reload it before saving.')
    return row


# ---------- strategies ----------

STRATEGY_SELECT = '''SELECT s.*,
    (SELECT count(*) FROM cfg_strategy_versions v WHERE v.strategy_id=s.id) AS version_count,
    (SELECT max(number) FROM cfg_strategy_versions v WHERE v.strategy_id=s.id AND v.state='APPROVED') AS latest_approved,
    (SELECT count(*) FROM cfg_deployments d WHERE d.strategy_id=s.id AND d.status='ACTIVE') AS active_deployments
    FROM cfg_strategies s'''


@router.get('/algorithms')
def algorithms(response: Response, _: Principal = Depends(current_user)):
    _no_store(response)
    return {'items': [{'id': key, 'label': spec['label'], 'description': spec['description'], 'equation': spec.get('equation'), 'strength_equation': spec.get('strength_equation'),
                       'schema': spec['model'].model_json_schema()} for key, spec in ALGORITHMS.items()]}


@router.get('/strategies')
def list_strategies(response: Response, q: str = Query('', max_length=120),
                    archived: Literal['exclude', 'include', 'only'] = Query('exclude'), _: Principal = Depends(current_user)):
    """1.37.0: archived strategies are left out unless asked for (archived=include|only)."""
    _no_store(response)
    where = {'exclude': " AND s.status <> 'ARCHIVED'", 'include': '', 'only': " AND s.status = 'ARCHIVED'"}[archived]
    with store.transaction('read') as db:
        pattern = '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        rows = db.execute(STRATEGY_SELECT + ' WHERE (s.code ILIKE %s OR s.name ILIKE %s)' + where + ' ORDER BY s.code', (pattern, pattern)).fetchall()
    return {'items': [store.clean(r) for r in rows]}


def refuse_archived(db, strategy_id) -> None:
    """1.37.0: an archived strategy is read-only until it is restored."""
    row = db.execute('SELECT status FROM cfg_strategies WHERE id=%s', (str(strategy_id),)).fetchone()
    if row and row['status'] == 'ARCHIVED':
        raise HTTPException(422, 'This strategy is archived and read-only. Restore it first.')


def _applies(db, symbols: list[str] | None) -> list[str] | None:
    """Registered instrument symbols, de-duplicated and sorted; None for 'any'. An unknown symbol is refused."""
    if not symbols:
        return None
    wanted = sorted(set(symbols))
    known = {r['symbol'] for r in db.execute('SELECT symbol FROM cfg_instruments WHERE symbol = ANY(%s)', (wanted,)).fetchall()}
    missing = [x for x in wanted if x not in known]
    if missing:
        raise HTTPException(422, f"Not registered instruments: {', '.join(missing[:10])}. Register them in Market data, or leave the list empty for any.")
    return wanted


def applicable(applies_to: list[str] | None, symbol: str) -> bool:
    return not applies_to or symbol in applies_to


def _insert_version(db, strategy_id, number, data: VersionIn, parameters, actor):
    row = db.execute(
        'INSERT INTO cfg_strategy_versions(id, strategy_id, number, algorithm, parameters, notes, created_by) '
        'VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *',
        (uuid4(), strategy_id, number, data.algorithm, Jsonb(parameters), data.notes, actor),
    ).fetchone()
    store.audit(db, actor, 'CREATE', 'strategy version', row['id'], None, row)
    return row


@router.post('/strategies', status_code=201)
def create_strategy(payload: dict, response: Response, user: Principal = Depends(_ops)):
    _no_store(response)
    fields = dict(payload)
    first = _parse(VersionIn, fields.pop('first_version')) if 'first_version' in fields else None
    data = _parse(StrategyIn, fields)
    if first and data.status != 'ACTIVE':
        raise HTTPException(422, 'A strategy with a first draft must be active.')
    parameters = validate_parameters(first.algorithm, first.parameters) if first else None
    with store.transaction('create') as db:
        if db.execute('SELECT 1 FROM cfg_strategies WHERE code=%s AND tenant_id=corei_ctx_tenant()', (data.code,)).fetchone():
            raise HTTPException(409, 'A strategy with this code already exists.')
        row = db.execute('INSERT INTO cfg_strategies(id, code, name, description, status, applies_to) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *',
                         (uuid4(), data.code, data.name, data.description, data.status, _applies(db, data.applies_to))).fetchone()
        store.audit(db, user.username, 'CREATE', 'strategy', row['id'], None, row)
        version = _insert_version(db, row['id'], 1, first, parameters, user.username) if first else None
        result = store.clean(db.execute(STRATEGY_SELECT + ' WHERE s.id=%s', (row['id'],)).fetchone())
        if version:
            result['draft_version'] = store.clean(version)
        return result


@router.put('/strategies/{strategy_id}')
def update_strategy(strategy_id: UUID, payload: dict, response: Response, user: Principal = Depends(_ops)):
    _no_store(response)
    version = _parse(Versioned, {'version': payload.pop('version', None)}).version
    reason = str(payload.pop('reason', '') or '')[:500]
    data = _parse(StrategyIn, payload)
    with store.transaction('update') as db:
        before = _locked(db, 'cfg_strategies', strategy_id, version, 'strategy')
        if before['status'] == 'ARCHIVED':
            raise HTTPException(422, 'This strategy is archived and read-only. Restore it first.')
        if data.code != before['code'] and len(reason.strip()) < 5:   # renamable (0.68.0): everything links by id
            raise HTTPException(422, 'Changing the code needs a reason (at least 5 characters); it is kept in the audit log.')
        if data.status == 'RETIRED' and db.execute("SELECT 1 FROM cfg_deployments WHERE strategy_id=%s AND status='ACTIVE'", (strategy_id,)).fetchone():
            raise HTTPException(422, 'This strategy has active deployments. Pause or end them before retiring it.')
        applies = _applies(db, data.applies_to) if 'applies_to' in payload else before.get('applies_to')
        after = db.execute('UPDATE cfg_strategies SET code=%s, name=%s, description=%s, status=%s, applies_to=%s, version=version+1, updated_at=now() '
                           'WHERE id=%s RETURNING *', (data.code, data.name, data.description, data.status, applies, strategy_id)).fetchone()
        store.audit(db, user.username, 'UPDATE', 'strategy', strategy_id, before, after, reason)
        return store.clean(db.execute(STRATEGY_SELECT + ' WHERE s.id=%s', (strategy_id,)).fetchone())


# ---------- versions ----------

@router.get('/strategies/{strategy_id}/versions')
def list_versions(strategy_id: UUID, response: Response, _: Principal = Depends(current_user)):
    _no_store(response)
    with store.transaction('read') as db:
        rows = db.execute('SELECT v.*, (SELECT count(*) FROM cfg_deployments d WHERE d.strategy_version_id=v.id) AS deployment_count '
                          'FROM cfg_strategy_versions v WHERE strategy_id=%s ORDER BY number DESC', (strategy_id,)).fetchall()
    return {'items': [store.clean(r) for r in rows]}


@router.post('/strategies/{strategy_id}/versions', status_code=201)
def create_version(strategy_id: UUID, payload: dict, response: Response, user: Principal = Depends(_ops)):
    _no_store(response)
    data = _parse(VersionIn, payload)
    parameters = validate_parameters(data.algorithm, data.parameters)
    with store.transaction('create') as db:
        strategy = db.execute('SELECT status FROM cfg_strategies WHERE id=%s FOR UPDATE', (strategy_id,)).fetchone()
        if not strategy:
            raise HTTPException(404, 'Strategy not found.')
        if strategy['status'] != 'ACTIVE':
            raise HTTPException(422, 'This strategy is archived. Restore it before adding versions.' if strategy['status'] == 'ARCHIVED'
                                else 'This strategy is retired. Reactivate it before adding versions.')
        number = db.execute('SELECT coalesce(max(number), 0) + 1 AS n FROM cfg_strategy_versions WHERE strategy_id=%s',
                            (strategy_id,)).fetchone()['n']
        return store.clean(_insert_version(db, strategy_id, number, data, parameters, user.username))


@router.put('/strategy-versions/{version_id}')
def update_version(version_id: UUID, payload: dict, response: Response, user: Principal = Depends(_ops)):
    _no_store(response)
    version = _parse(Versioned, {'version': payload.pop('version', None)}).version
    data = _parse(VersionIn, payload)
    parameters = validate_parameters(data.algorithm, data.parameters)
    with store.transaction('update') as db:
        before = _locked(db, 'cfg_strategy_versions', version_id, version, 'strategy version')
        refuse_archived(db, before['strategy_id'])
        if before['state'] != 'DRAFT':
            raise HTTPException(422, 'Only draft versions can be edited. Create a new version to change rules or parameters.')
        after = db.execute('UPDATE cfg_strategy_versions SET algorithm=%s, parameters=%s, notes=%s, version=version+1, updated_at=now() '
                           'WHERE id=%s RETURNING *', (data.algorithm, Jsonb(parameters), data.notes, version_id)).fetchone()
        store.audit(db, user.username, 'UPDATE', 'strategy version', version_id, before, after)
        return store.clean(after)


@router.post('/strategy-versions/{version_id}/approve')
def approve_version(version_id: UUID, payload: dict, response: Response, user: Principal = Depends(_approver)):
    _no_store(response)
    payload = dict(payload or {})
    exception = str(payload.pop('exception', '') or '').strip() or None
    return approve(user.username, version_id, _parse(Versioned, payload).version, exception)


def approve(actor: str, version_id: UUID, version: int, exception: str | None) -> dict:
    """Approve a draft version on its evidence (or a recorded exception). Shared by Strategies and the desk pipeline (0.72.0);
    callers check the Risk approver role."""
    if exception is not None and not 5 <= len(exception) <= 500:
        raise HTTPException(422, 'An approval exception needs a reason of 5 to 500 characters.')
    from .trading import governance
    with store.transaction('update') as db:
        before = _locked(db, 'cfg_strategy_versions', version_id, version, 'strategy version')
        refuse_archived(db, before['strategy_id'])
        if before['state'] != 'DRAFT':
            raise HTTPException(422, 'Only draft versions can be approved.')
        validate_parameters(before['algorithm'], before['parameters'])
        # The evidence policy (Stage 4): a backtest of these exact parameters with enough trades, history, costs and an
        # out-of-sample check — or a recorded exception where the profile allows one.
        evidence, used_exception = governance.approval_evidence(db, version_id, actor, exception)
        after = db.execute("UPDATE cfg_strategy_versions SET state='APPROVED', approved_by=%s, approved_at=now(), evidence=%s, "
                           'approval_exception=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *',
                           (actor, Jsonb(evidence), used_exception, version_id)).fetchone()
        store.audit(db, actor, 'APPROVE', 'strategy version', version_id, before, after,
                    f'Approved by exception: {used_exception}' if used_exception else 'Approved on evidence')
        return store.clean(after)


@router.post('/strategy-versions/{version_id}/retire')
def retire_version(version_id: UUID, payload: dict, response: Response, user: Principal = Depends(_ops_or_approver)):
    _no_store(response)
    version = _parse(Versioned, payload).version
    with store.transaction('update') as db:
        before = _locked(db, 'cfg_strategy_versions', version_id, version, 'strategy version')
        if before['state'] == 'RETIRED':
            raise HTTPException(422, 'This version is already retired.')
        if db.execute("SELECT 1 FROM cfg_deployments WHERE strategy_version_id=%s AND status IN ('ACTIVE','PAUSED','PROPOSED')",
                      (version_id,)).fetchone():
            raise HTTPException(422, 'Deployments still use this version. Move them to another version or end them first.')
        after = db.execute("UPDATE cfg_strategy_versions SET state='RETIRED', version=version+1, updated_at=now() WHERE id=%s RETURNING *",
                           (version_id,)).fetchone()
        store.audit(db, user.username, 'RETIRE', 'strategy version', version_id, before, after)
        return store.clean(after)


# ---------- deployments ----------

DEPLOYMENT_SELECT = '''SELECT d.*, s.code AS strategy_code, s.name AS strategy_name, s.status AS strategy_status, s.applies_to,
    v.number AS version_number, v.state AS version_state, v.algorithm,
    COALESCE(d.timeframe, v.parameters->>'timeframe') AS effective_timeframe,
    i.symbol AS instrument_symbol, i.status AS instrument_status,
    a.code AS account_code, a.external_account_id, a.holder_name, a.connection_id AS account_connection_id,
    c.code AS connection_code, c.environment, c.provider_id, p.code AS provider_code,
    dm.broker_symbol AS data_symbol, dm.status AS data_mapping_status, dm.usage AS data_usage, dm.instrument_id AS data_instrument_id,
    dc.code AS data_connection_code, dc.status AS data_connection_status, dc.purpose AS data_connection_purpose,
    dp.code AS data_provider_code,
    tm.broker_symbol AS trading_symbol, tm.status AS trading_mapping_status
    FROM cfg_deployments d
    JOIN cfg_strategies s ON s.id=d.strategy_id
    JOIN cfg_strategy_versions v ON v.id=d.strategy_version_id
    JOIN cfg_instruments i ON i.id=d.instrument_id
    JOIN cfg_accounts a ON a.id=d.account_id
    JOIN cfg_connections c ON c.id=a.connection_id
    JOIN cfg_providers p ON p.id=c.provider_id
    JOIN cfg_symbol_mappings dm ON dm.id=d.data_mapping_id
    JOIN cfg_connections dc ON dc.id=dm.connection_id
    JOIN cfg_providers dp ON dp.id=dc.provider_id
    LEFT JOIN cfg_symbol_mappings tm ON tm.connection_id=a.connection_id AND tm.instrument_id=d.instrument_id
        AND tm.usage IN ('TRADING','BOTH')'''

BLOCKERS = {
    'DEPLOYMENT_NOT_ACTIVE', 'STRATEGY_RETIRED', 'VERSION_NOT_APPROVED', 'INSTRUMENT_INACTIVE',
    'NO_TRADING_SYMBOL_ON_ACCOUNT_CONNECTION', 'TRADING_SYMBOL_INACTIVE', 'DATA_SOURCE_INACTIVE',
}


def shadow(row: dict) -> bool:
    """0.72.0: a shadow run — paper mode and signal-only hand-off — may run a DRAFT version: its decisions are recorded,
    never ordered (trading.signals.process and trading.handoff.execute refuse orders for a version that is not approved)."""
    from .trading import handoff
    return (row.get('mode') or 'PAPER') == 'PAPER' and handoff.policy(row)['handoff'] == 'SIGNAL_ONLY'


def readiness(row: dict, account: dict, controls: dict) -> list[str]:
    """Every reason this deployment cannot send orders now, in order of the trading flow."""
    blockers: list[str] = []
    if row['status'] != 'ACTIVE':
        blockers.append('DEPLOYMENT_NOT_ACTIVE')
    if row['strategy_status'] != 'ACTIVE':
        blockers.append('STRATEGY_RETIRED')
    if row.get('applies_to') and row.get('instrument_symbol') and not applicable(row['applies_to'], row['instrument_symbol']):
        blockers.append('STRATEGY_NOT_APPLICABLE')
    if row['version_state'] != 'APPROVED' and not (row['version_state'] == 'DRAFT' and shadow(row)):
        blockers.append('VERSION_NOT_APPROVED')
    if row['instrument_status'] != 'ACTIVE':
        blockers.append('INSTRUMENT_INACTIVE')
    if row['data_mapping_status'] != 'ACTIVE' or row['data_connection_status'] != 'ACTIVE':
        blockers.append('DATA_SOURCE_INACTIVE')
    if account.get('environment') == 'PAPER':
        # A paper account trades on the market-data feed (no broker symbol) and can never send to a broker.
        if row.get('mode', 'PAPER') == 'BROKER':
            blockers.append('PAPER_ACCOUNT_IS_SIMULATED')
        return blockers
    if not row['trading_symbol']:
        blockers.append('NO_TRADING_SYMBOL_ON_ACCOUNT_CONNECTION')
    elif row['trading_mapping_status'] != 'ACTIVE':
        blockers.append('TRADING_SYMBOL_INACTIVE')
    if row.get('mode', 'PAPER') == 'BROKER':
        # Real orders need everything the account needs to trade (adapter, order sending, margin mode, clock…).
        blockers.extend(b for b in store.account_readiness(account, controls)['trading_blockers'] if b not in blockers)
    return blockers


def _with_readiness(db, rows: list[dict]) -> list[dict]:
    if not rows:
        return []
    controls = store.execution_controls(db)
    accounts = {r['id']: r for r in db.execute(store.SELECTS['accounts'] + ' WHERE a.id = ANY(%s)',
                                                ([r['account_id'] for r in rows],)).fetchall()}
    runs = {b['id']: b for b in db.execute('SELECT id, strategy_version_id, algorithm, parameters, timeframe, instrument_id, broker_symbol, '
                                           'range_from, range_to, created_at FROM tr_backtests WHERE id = ANY(%s)',
                                           ([r['evidence_backtest_id'] for r in rows if r.get('evidence_backtest_id')],)).fetchall()}
    params = {v['id']: v for v in db.execute('SELECT id, algorithm, parameters FROM cfg_strategy_versions WHERE id = ANY(%s)',
                                             (list({r['strategy_version_id'] for r in rows}),)).fetchall()}
    return [{**store.clean(r), 'blockers': readiness(r, accounts[r['account_id']], controls),
             'evidence': evidence_link(r, runs.get(r.get('evidence_backtest_id')), params.get(r['strategy_version_id'])),
             # 1.26.0 (CR-15): advisories never block by themselves; a profile can make SIZE_DEFAULT block activation.
             'advisories': (['SIZE_DEFAULT'] if r.get('sizing_source') == 'DEFAULT' else []) + _feed_advisory(db, r)
                           + (['TIMEFRAME_OVERRIDE'] if r.get('timeframe') else [])} for r in rows]   # 1.27.0 (CR-16)


def _feed_advisory(db, row: dict) -> list[str]:
    """DATA_ON_BACKUP while an active deployment reads its backup price feed (1.26.0, CR-22)."""
    if not row.get('backup_data_mapping_id') or row.get('status') != 'ACTIVE':
        return []
    from .trading.common import deployments, feed_in_use
    dep = (deployments(db, None, row['id']) or [None])[0]
    return ['DATA_ON_BACKUP'] if dep and feed_in_use(db, dep) == 'BACKUP' else []


def evidence_link(row: dict, run: dict | None, version: dict | None) -> dict:
    """How the deployment's evidence run compares with what the deployment trades (advisory; LIVE has its own gate)."""
    tf = row.get('effective_timeframe') or (row.get('timeframe')) or 'H1'
    if not run:
        return {'backtest_id': None, 'source': None, 'deviations': ['NO_EVIDENCE_RUN'],
                'detail': 'No backtest of this version is linked. Backtest it on this instrument and timeframe, then choose the run.'}
    deviations = []
    if str(run['instrument_id'] or '') != str(row['instrument_id']):
        deviations.append('OTHER_INSTRUMENT')
    if run['timeframe'] != tf:
        deviations.append('OTHER_TIMEFRAME')
    if version and (run['algorithm'] != version['algorithm']
                    or dict(run['parameters'] or {}) != (dict(version['parameters'] or {}) | {'timeframe': tf})):
        deviations.append('OTHER_PARAMETERS')
    return {'backtest_id': str(run['id']), 'source': row.get('evidence_source'), 'broker_symbol': run['broker_symbol'],
            'timeframe': run['timeframe'], 'range': [run['range_from'].isoformat(), run['range_to'].isoformat()],
            'at': run['created_at'].isoformat(), 'deviations': deviations,
            'detail': 'Trades what was tested.' if not deviations else
                      'Differs from its evidence run: ' + ', '.join(d.replace('_', ' ').lower() for d in deviations) + '.'}


def activation_policy_problem(db, current: dict) -> str | None:
    """The evidence profile's activation rules, shared by Strategies › Deployments and desk starts (one rule, two doors):
    CR-15 explicit size (1.26.0) and CR-16 evidence on an overridden timeframe (1.27.0). None = allowed."""
    from .trading import governance as _gov
    pol = _gov.evidence_policy(db)
    if current.get('sizing_source') == 'DEFAULT' and pol.get('require_explicit_size'):
        sz = current.get('sizing') or {}
        return ('Choose the size before activating: this deployment still uses the default size '
                f"({sz.get('method', 'FIXED_QTY')} {sz.get('quantity', '1')}). Your evidence profile requires an explicit size.")
    if current.get('timeframe') and pol.get('require_timeframe_evidence') \
            and {'NO_EVIDENCE_RUN', 'OTHER_TIMEFRAME'} & set((current.get('evidence') or {}).get('deviations') or []):
        return (f"This deployment runs its version on {current['timeframe']} (a timeframe override) and your evidence profile needs a "
                f"backtest on {current['timeframe']}: backtest it there and choose that run, or copy the version to a strategy of its "
                'own on that timeframe (Strategies & evidence › Copy to timeframe).')
    # 1.30.0 (SI-6): real money needs the strategy case at PILOT (pilot size) or LIVE — enforced per mode
    # (Strategy settings › enforce_live_gates; Institutional by default), recorded as a warning elsewhere.
    from .stratintel import gates as _gates
    return _gates.live_activation_problem(db, current)


def _sizing_source(data: DeploymentIn, before: dict | None = None) -> str:
    """EXPLICIT when the request named a size (or the deployment already had one chosen and the size is unchanged)."""
    if 'sizing' in data.model_fields_set:
        same = before is not None and dict(before.get('sizing') or {}) == data.sizing.model_dump(mode='json')
        return before.get('sizing_source') or 'EXPLICIT' if same else 'EXPLICIT'
    return 'DEFAULT'


def _resolve_evidence(db, data: DeploymentIn, before: dict | None = None) -> tuple[str | None, str | None]:
    """The evidence run to store: the one chosen (it must test this version), the one kept from before when nothing it
    depends on changed, or the best match for version, instrument and timeframe (governance.evidence)."""
    if data.evidence_backtest_id:
        run = db.execute('SELECT strategy_version_id FROM tr_backtests WHERE id=%s', (data.evidence_backtest_id,)).fetchone()
        if not run:
            raise HTTPException(422, 'The evidence run does not exist.')
        if str(run['strategy_version_id'] or '') != str(data.strategy_version_id):
            raise HTTPException(422, 'The evidence run is a backtest of another strategy version. Choose a run of this version.')
        return str(data.evidence_backtest_id), 'CHOSEN'
    if before and before.get('evidence_backtest_id') and all(
            str(getattr(data, f)) == str(before[f]) for f in ('strategy_version_id', 'instrument_id', 'timeframe')):
        return str(before['evidence_backtest_id']), before.get('evidence_source')
    from .trading import governance
    bt = governance.evidence(db, data.strategy_version_id, str(data.instrument_id), data.timeframe)['backtest']
    return (bt['id'], 'MATCHED') if bt else (None, None)


@router.get('/deployments')
def list_deployments(response: Response, strategy_id: UUID | None = None, instrument_id: UUID | None = None,
                     strategy_version_id: UUID | None = None,
                     account_id: UUID | None = None, provider_id: UUID | None = None, connection_id: UUID | None = None,
                     status: Literal['PROPOSED', 'ACTIVE', 'PAUSED', 'ENDED'] | None = None,
                     _: Principal = Depends(current_user)):
    """The same matrix from any starting point: provider, account, instrument or strategy."""
    _no_store(response)
    filters = {'d.strategy_id': strategy_id, 'd.strategy_version_id': strategy_version_id, 'd.instrument_id': instrument_id, 'd.account_id': account_id,
               'c.provider_id': provider_id, 'a.connection_id': connection_id, 'd.status': status}
    clauses = [f'{column}=%s' for column, value in filters.items() if value is not None]
    params = [value for value in filters.values() if value is not None]
    where = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''
    with store.transaction('read') as db:
        rows = db.execute(DEPLOYMENT_SELECT + where + ' ORDER BY s.code, i.symbol, p.code, a.code LIMIT 2000', params).fetchall()
        return {'items': _with_readiness(db, rows)}


def _deployment(db, deployment_id: UUID) -> dict:
    row = db.execute(DEPLOYMENT_SELECT + ' WHERE d.id=%s', (deployment_id,)).fetchone()
    return _with_readiness(db, [row])[0]


def _check_links(db, data: DeploymentIn) -> None:
    _confirm_fits(db, data)
    version = db.execute('SELECT strategy_id, state FROM cfg_strategy_versions WHERE id=%s', (data.strategy_version_id,)).fetchone()
    if not version or version['strategy_id'] != data.strategy_id:
        raise HTTPException(422, 'The strategy version does not belong to this strategy.')
    if version['state'] == 'RETIRED':
        raise HTTPException(422, 'This strategy version is retired. Choose a draft or approved version.')
    if not db.execute("SELECT 1 FROM cfg_strategies WHERE id=%s AND status='ACTIVE'", (data.strategy_id,)).fetchone():
        raise HTTPException(422, 'This strategy is retired.')
    account = db.execute('SELECT a.trading_permission, c.purpose FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id '
                         'WHERE a.id=%s', (data.account_id,)).fetchone()
    if not account:
        raise HTTPException(422, 'Account does not exist.')
    if account['purpose'] == 'MARKET_DATA':
        raise HTTPException(422, 'This account is on a market-data-only connection and cannot receive orders.')
    mapping = db.execute('SELECT instrument_id, usage FROM cfg_symbol_mappings WHERE id=%s', (data.data_mapping_id,)).fetchone()
    if not mapping or mapping['instrument_id'] != data.instrument_id:
        raise HTTPException(422, 'The market-data source must be a symbol mapping of the same instrument.')
    if mapping['usage'] == 'TRADING':
        raise HTTPException(422, 'The chosen symbol mapping is for trading only. Choose one used for market data.')
    if data.backup_data_mapping_id:
        backup = db.execute('SELECT instrument_id, usage FROM cfg_symbol_mappings WHERE id=%s', (data.backup_data_mapping_id,)).fetchone()
        if data.backup_data_mapping_id == data.data_mapping_id:
            raise HTTPException(422, 'The backup feed must be a different symbol mapping from the primary.')
        if not backup or backup['instrument_id'] != data.instrument_id or backup['usage'] == 'TRADING':
            raise HTTPException(422, 'The backup feed must be a market-data symbol mapping of the same instrument.')
    own = db.execute("SELECT parameters->>'timeframe' AS tf FROM cfg_strategy_versions WHERE id=%s", (data.strategy_version_id,)).fetchone()
    if data.timeframe and data.timeframe == own['tf']:
        data.timeframe = None   # the version's own timeframe is no override (one key per run)


def _confirm_fits(db, data: DeploymentIn) -> None:
    """A run on another timeframe must keep every higher-timeframe confirmation higher than the run's timeframe."""
    if not data.timeframe:
        return
    v = db.execute('SELECT parameters FROM cfg_strategy_versions WHERE id=%s', (data.strategy_version_id,)).fetchone()
    order = ('M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1')
    bad = [r.get('timeframe') for r in ((v or {}).get('parameters') or {}).get('confirm') or [] if r.get('timeframe') in order
           and order.index(r['timeframe']) <= order.index(data.timeframe)]
    if bad:
        raise HTTPException(422, f"This version confirms entries on {', '.join(bad)}, which is not higher than the run timeframe {data.timeframe}: "
                                 'choose a lower run timeframe or make a version with a higher confirmation timeframe.')


def _duplicate(db, data: DeploymentIn, other=None) -> None:
    if db.execute("SELECT 1 FROM cfg_deployments WHERE role='RUN' AND strategy_id=%s AND instrument_id=%s AND account_id=%s "
                  'AND timeframe IS NOT DISTINCT FROM %s AND id IS DISTINCT FROM %s',
                  (data.strategy_id, data.instrument_id, data.account_id, data.timeframe, other)).fetchone():
        raise HTTPException(409, 'This strategy is already deployed on this instrument, account and timeframe.')


@router.post('/deployments', status_code=201)
def create_deployment(payload: dict, response: Response, user: Principal = Depends(_ops)):
    _no_store(response)
    data = _parse(DeploymentIn, payload)
    with store.transaction('create') as db:
        _check_links(db, data)
        if data.role == 'RUN':
            _duplicate(db, data)
        ev_id, ev_source = _resolve_evidence(db, data)
        from .studio import runs   # 1.32.0 (SI-5): every run is created by the one run service
        row = runs.insert_run(db, user.username, {
            'strategy_id': data.strategy_id, 'strategy_version_id': data.strategy_version_id, 'instrument_id': data.instrument_id,
            'account_id': data.account_id, 'data_mapping_id': data.data_mapping_id, 'allocation_weight_bps': data.allocation_weight_bps,
            'note': data.note, 'proposed_by': user.username, 'mode': data.mode, 'sizing': data.sizing.model_dump(mode='json'),
            'signal_expiry_bars': data.signal_expiry_bars, 'protect': data.protect.model_dump(mode='json', exclude_none=True), 'realign': data.realign,
            'timeframe': data.timeframe, 'evidence_backtest_id': ev_id, 'evidence_source': ev_source, 'sizing_source': _sizing_source(data),
            'backup_data_mapping_id': data.backup_data_mapping_id, 'failover_after_seconds': data.failover_after_seconds},
            origin=data.origin, role=data.role)
        return _deployment(db, row['id'])


@router.put('/deployments/{deployment_id}')
def update_deployment(deployment_id: UUID, payload: dict, response: Response, user: Principal = Depends(_ops)):
    """Any change returns the deployment to PROPOSED so it needs activating again."""
    _no_store(response)
    version = _parse(Versioned, {'version': payload.pop('version', None)}).version
    reason = str(payload.pop('reason', '') or '')[:500]
    data = _parse(DeploymentIn, payload)
    with store.transaction('update') as db:
        before = _locked(db, 'cfg_deployments', deployment_id, version, 'deployment')
        _check_links(db, data)
        moved = [f for f in ('strategy_id', 'instrument_id', 'account_id', 'timeframe') if getattr(data, f) != before[f]]
        if moved and before['status'] == 'ACTIVE':   # never switch what a running deployment trades (0.68.0)
            raise HTTPException(422, 'Pause this deployment before changing its strategy, instrument, account or timeframe.')
        if moved and len(reason.strip()) < 5:
            raise HTTPException(422, 'Changing the strategy, instrument, account or timeframe needs a reason (at least 5 characters).')
        if before['status'] == 'ENDED':
            raise HTTPException(422, 'This deployment has ended. Create a new one instead.')
        if before.get('role', 'RUN') == 'RUN':   # a shadow run sits beside its RUN by design
            _duplicate(db, data, deployment_id)
        if before.get('role') == 'SHADOW' and data.mode != 'PAPER':
            raise HTTPException(422, 'A shadow run is a paper run.')
        ev_id, ev_source = _resolve_evidence(db, data, before)
        after = db.execute("UPDATE cfg_deployments SET strategy_id=%s, instrument_id=%s, account_id=%s, strategy_version_id=%s, data_mapping_id=%s, allocation_weight_bps=%s, note=%s, "
                           "mode=%s, sizing=%s, signal_expiry_bars=%s, protect=%s, realign=%s, timeframe=%s, evidence_backtest_id=%s, evidence_source=%s, sizing_source=%s, backup_data_mapping_id=%s, failover_after_seconds=%s, "
                           "status='PROPOSED', proposed_by=%s, activated_by=NULL, activated_at=NULL, version=version+1, updated_at=now() "
                           'WHERE id=%s RETURNING *', (data.strategy_id, data.instrument_id, data.account_id,
                                                       data.strategy_version_id, data.data_mapping_id, data.allocation_weight_bps,
                                                       data.note, data.mode, Jsonb(data.sizing.model_dump()), data.signal_expiry_bars,
                                                       Jsonb(data.protect.model_dump(exclude_none=True)), data.realign, data.timeframe,
                                                       ev_id, ev_source, _sizing_source(data, before), data.backup_data_mapping_id,
                                                       data.failover_after_seconds, user.username, deployment_id)).fetchone()
        store.audit(db, user.username, 'UPDATE', 'deployment', deployment_id, before, after,
                    ' · '.join(x for x in (reason, 'Returned to PROPOSED; needs activation' if before['status'] == 'ACTIVE' else '') if x))
        return _deployment(db, deployment_id)


class Transition(_Strict):
    version: int = Field(ge=1)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


@router.post('/deployments/{deployment_id}/{action}')
def transition(deployment_id: UUID, action: Literal['activate', 'pause', 'end'], payload: dict, response: Response,
               user: Principal = Depends(current_user)):
    _no_store(response)
    data = _parse(Transition, payload)
    if action == 'activate' and not user.may('strategy.run.activate', 'RISK_APPROVER'):
        raise HTTPException(403, 'Activating a deployment needs the Risk approver role.')
    if action != 'activate' and not user.may('trading.desk.run', 'RISK_APPROVER', 'TRADING_OPS'):
        raise HTTPException(403, 'This action needs the Trading operations or Risk approver role.')
    allowed = {'activate': ('PROPOSED', 'PAUSED'), 'pause': ('ACTIVE',), 'end': ('PROPOSED', 'ACTIVE', 'PAUSED')}[action]
    target = {'activate': 'ACTIVE', 'pause': 'PAUSED', 'end': 'ENDED'}[action]
    with store.transaction('update') as db:
        before = _locked(db, 'cfg_deployments', deployment_id, data.version, 'deployment')
        if before['status'] not in allowed:
            raise HTTPException(422, f'A {before["status"].lower()} deployment cannot be {target.lower()}.')
        if action == 'activate':
            current = _deployment(db, deployment_id)
            structural = [b for b in current['blockers'] if b in ('STRATEGY_RETIRED', 'VERSION_NOT_APPROVED', 'INSTRUMENT_INACTIVE', 'PAPER_ACCOUNT_IS_SIMULATED',
                                                                    'NO_TRADING_SYMBOL_ON_ACCOUNT_CONNECTION', 'DATA_SOURCE_INACTIVE')]
            if structural:
                raise HTTPException(422, 'Resolve these before activating: ' + ', '.join(b.replace('_', ' ').lower() for b in structural) + '.')
            from . import platform_mode
            if current['environment'] == 'LIVE' and not platform_mode.second_person_ok(db, before['proposed_by'], user.username, since=before['updated_at'],
                                                                                         subject=f'activate deployment {deployment_id}'):
                raise HTTPException(422, 'On LIVE accounts a different person must activate the deployment than the one who proposed it.')
            problem = activation_policy_problem(db, current)
            if problem:
                raise HTTPException(422, problem)
            from .trading import setup_gates
            setup_gates.enforce(db, 'activating a deployment', 'PAPER' if before['mode'] == 'PAPER' else current['environment'],
                                accounts=[before['account_id']], instruments=[before['instrument_id']], strategies=[before['strategy_id']])
            if current['environment'] == 'LIVE' and before['mode'] == 'BROKER':
                from .trading import governance
                gap = governance.live_evidence_gap(db, before['strategy_version_id'], before['instrument_id'], before['timeframe'])
                if gap:
                    raise HTTPException(422, gap + '. Run it on Paper first.')
                from .trading import validation   # 1.18.0 (S-4.8): a blend's signals must be validated to GATING
                ver = db.execute('SELECT algorithm, parameters FROM cfg_strategy_versions WHERE id=%s', (before['strategy_version_id'],)).fetchone()
                params = dict(ver['parameters'] or {}) | ({'timeframe': before['timeframe']} if before['timeframe'] else {})
                problem = validation.live_gate_problem(db, ver['algorithm'], params)
                if problem:
                    raise HTTPException(422, problem)
        after = db.execute('UPDATE cfg_deployments SET status=%s, version=version+1, updated_at=now()'
                           + (', activated_by=%s, activated_at=now()' if action == 'activate' else '') + ' WHERE id=%s RETURNING *',
                           (target, user.username, deployment_id) if action == 'activate' else (target, deployment_id)).fetchone()
        store.audit(db, user.username, action.upper(), 'deployment', deployment_id, before, after, data.reason)
        return _deployment(db, deployment_id)


@router.delete('/deployments/{deployment_id}', status_code=204)
def delete_deployment(deployment_id: UUID, version: int = Query(ge=1), user: Principal = Depends(_ops)):
    with store.transaction('delete') as db:
        before = _locked(db, 'cfg_deployments', deployment_id, version, 'deployment')
        if before['status'] not in ('PROPOSED', 'ENDED'):
            raise HTTPException(422, 'Pause and end a deployment before deleting it.')
        db.execute('DELETE FROM cfg_deployments WHERE id=%s', (deployment_id,))
        store.audit(db, user.username, 'DELETE', 'deployment', deployment_id, before, None)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})
