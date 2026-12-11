"""HTTP API for the configuration domain, mounted at /api/config. Operator sign-in required.

Owns: request parsing, safe validation messages (input values, and therefore secrets,
are never echoed) and route layout. All rules and persistence live in config_store.
Must never: skip sign-in, role or account-scope checks, or return a stored secret.
"""
from __future__ import annotations

import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import config_store as store
from . import broker_catalog as catalogs
from .broker_catalog import MAX_FILE, parse_catalog, search_directory
from . import latency as latency_check
from .config_models import CredentialEnvelope, ExecutionControlIn, LatencyIn, Mt5AccountSetupIn, VersionIn
from .credentials import storage_problem, storage_ready
from .operator_auth import Principal, current_user, optional_reauth, require_operator, require_reauth, require_role

_trading_ops = require_role('TRADING_OPS')


def editor(user: Principal = Depends(_trading_ops)) -> str:
    """Configuration changes need the Trading operations role."""
    return user.username

router = APIRouter(prefix='/api/config', tags=['configuration'])
Entity = Literal['providers', 'connections', 'accounts', 'instruments', 'mappings', 'groups']


def _no_store(response: Response) -> None:
    response.headers['Cache-Control'] = 'no-store'


def parse(model: type[BaseModel], payload: object, secret: bool = False) -> BaseModel:
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        if secret:
            raise HTTPException(422, 'Invalid credential. Check that every required field is filled in.') from None
        detail = [{'field': '.'.join(str(p) for p in e['loc']) or 'record',
                   'message': e['msg'].removeprefix('Value error, ')} for e in exc.errors()]
        raise HTTPException(422, detail) from None


# ---------- fixed routes (declared before /{entity}) ----------

@router.get('/summary')
def summary(response: Response, user: Principal = Depends(current_user)):
    _no_store(response)
    from .access import gate as _gate   # 1.40.0: server paths and commands are the platform's; a customer is told it is being fixed
    problem = storage_problem()
    if problem and not _gate.is_platform(user):
        problem = 'Saved broker passwords and tokens cannot be opened on this server right now; the platform team has been told. Try again later.'
    counts = {entity: len(store.list_records(entity, {})) for entity in store.SPECS}
    with store.transaction('read') as db:
        counts['strategies'] = db.execute('SELECT count(*) AS n FROM cfg_strategies').fetchone()['n']
        counts['deployments'] = db.execute("SELECT count(*) AS n FROM cfg_deployments WHERE status<>'ENDED'").fetchone()['n']
        counts['approvals'] = db.execute("SELECT count(*) AS n FROM cfg_change_requests WHERE status='PENDING'").fetchone()['n']
        four_eyes = store.four_eyes_on(db)
    return {'counts': counts, 'four_eyes_live_changes': four_eyes, 'execution_controls': store.list_execution_controls(),
            'credential_storage_ready': storage_ready(), 'credential_storage_problem': problem, 'available_adapters': sorted(store.AVAILABLE_ADAPTERS)}


@router.get('/execution-controls')
def get_execution_controls(response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    return {'items': store.list_execution_controls()}


@router.put('/execution-controls/{environment}')
def put_execution_control(environment: Literal['DEMO', 'LIVE'], payload: dict, response: Response,
                          user: Principal = Depends(current_user), reauthenticated: bool = Depends(optional_reauth)):
    """Turning order sending ON needs Risk approver. Turning it OFF is a safety action
    that Risk approver or Trading operations may take."""
    _no_store(response)
    data = parse(ExecutionControlIn, payload)
    if data.trading_enabled and not user.may('risk.live.approve', 'RISK_APPROVER'):
        raise HTTPException(403, 'Turning order sending on needs the Risk approver role.')
    if data.trading_enabled and not reauthenticated:
        raise HTTPException(428, 'Re-enter your password to confirm this action.')
    if not data.trading_enabled and not user.may('risk.kill.switch', 'RISK_APPROVER', 'TRADING_OPS'):
        raise HTTPException(403, 'Turning order sending off needs the Risk approver or Trading operations role.')
    return store.set_execution_control(user.username, environment, data.trading_enabled, data.reason, data.version,
                                       data.confirm_environment)


@router.get('/audit')
def get_audit(response: Response, entity: str | None = Query(None, max_length=40),
              entity_id: str | None = Query(None, max_length=64), limit: int = Query(200, ge=1, le=1000),
              _: str = Depends(require_operator)):
    _no_store(response)
    return {'items': store.list_audit(entity, entity_id, limit)}


@router.post('/mt5/server-file')
async def analyse_mt5_server_file(request: Request, response: Response, user: str = Depends(editor)):
    """Analyse an MT5 servers.dat (all brokers in it). Returns a short-lived catalog id
    to search with; nothing is stored in the database."""
    _no_store(response)
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_FILE:
            raise HTTPException(413, 'Server file exceeds 32 MiB.')
    parsed = await run_in_threadpool(parse_catalog, bytes(data))
    catalog_id, expires = catalogs.remember(user, parsed)
    return {'catalog_id': catalog_id, 'expires_in_seconds': int(expires - time.time()),
            **{k: v for k, v in parsed.items() if k != 'servers'}}


class BrokerSearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=64)


@router.post('/mt5/broker-search')
async def search_mt5_broker_directory(body: BrokerSearchIn, response: Response, user: str = Depends(editor)):
    """Current servers and access points of a broker from the MT5 broker directory
    (live, like MT5 'Open an Account' and Westernpips Browse). Searched with the same
    filters as an analysed servers.dat; nothing is stored until a connection is saved."""
    _no_store(response)
    found = await run_in_threadpool(search_directory, body.query)
    catalog_id, expires = catalogs.remember(user, found)
    return {'catalog_id': catalog_id, 'expires_in_seconds': int(expires - time.time()),
            **{k: v for k, v in found.items() if k != 'servers'}}


@router.get('/mt5/server-file/{catalog_id}/access-points')
def search_mt5_access_points(catalog_id: str, response: Response, broker: str = Query('', max_length=120),
                             q: str = Query('', max_length=120), offset: int = Query(0, ge=0),
                             limit: int = Query(200, ge=1, le=1000), user: str = Depends(editor)):
    """Every access point of every broker in the file, filtered by broker (server name or
    company) and by address or access-point name."""
    _no_store(response)
    return catalogs.search(catalogs.recall(catalog_id, user), broker, q, offset, limit)


@router.get('/mt5/server-file/{catalog_id}/servers')
def list_mt5_servers(catalog_id: str, response: Response, q: str = Query('', max_length=120), offset: int = Query(0, ge=0),
                     limit: int = Query(200, ge=1, le=1000), user: str = Depends(editor)):
    """Servers in the analysed file or directory result, filtered by name, company or address."""
    _no_store(response)
    return catalogs.servers(catalogs.recall(catalog_id, user), q, offset, limit)


@router.get('/mt5/server-file/{catalog_id}/server')
def mt5_server_detail(catalog_id: str, response: Response, name: str = Query(min_length=1, max_length=120),
                      user: str = Depends(editor)):
    """Full description and all access points of one server in the analysed file."""
    _no_store(response)
    return catalogs.server(catalogs.recall(catalog_id, user), name)


@router.post('/mt5/latency')
async def test_mt5_latency(payload: dict, response: Response, user: str = Depends(editor)):
    """TCP connect time from this server to each address (no login, nothing sent).
    Public addresses only. Recorded against the connection when connection_id is given."""
    _no_store(response)
    data = parse(LatencyIn, payload)
    try:
        measured = await latency_check.measure([(a.host, a.port) for a in data.addresses])
    except RuntimeError:
        raise HTTPException(429, 'Another latency test is running. Try again in a few seconds.') from None
    if data.connection_id:
        await run_in_threadpool(store.record_latency, user, data.connection_id, measured['measured_from'], measured['results'])
    return measured


@router.get('/connections/{connection_id}/latency')
def get_connection_latency(connection_id: UUID, response: Response, _: str = Depends(require_operator)):
    """Latest measurement per address of this connection."""
    _no_store(response)
    return {'items': store.connection_latency(connection_id)}


@router.post('/mt5/account-setup', status_code=201)
def setup_mt5_account(payload: dict, response: Response, actor: str = Depends(editor)):
    """Add an MT5 account in one step (login, password, server and addresses)."""
    _no_store(response)
    credential = payload.get('credential')
    data = parse(Mt5AccountSetupIn, {**payload, 'credential': None, 'bridge_token': None})
    if credential is not None:
        data.credential = parse(CredentialEnvelope, {'credential': credential}, secret=True).credential
    if payload.get('bridge_token'):
        data.bridge_token = parse(CredentialEnvelope, {'credential': {'kind': 'BRIDGE_TOKEN', 'token': payload['bridge_token']}}, secret=True).credential.token
    result = store.setup_mt5_account(actor, data)
    account = result.get('account') if isinstance(result, dict) else None
    if account and account.get('id'):
        from . import bridge_nodes
        attached = (bridge_nodes.attach(actor, data.bridge_node_id, bridge_nodes.AttachIn(account_ids=[UUID(str(account['id']))], priority=10))
                    if data.bridge_node_id else bridge_nodes.attach_default(actor, UUID(str(account['id']))))
        if attached and attached['added']:
            with store.transaction('read') as db:
                result = {**result, 'account': store.get_record(db, 'accounts', UUID(str(account['id']))), 'bridge_route_added': True}
    return _pending(response, result)


@router.post('/accounts/{account_id}/mt5-server')
def move_mt5_account(account_id: UUID, payload: dict, response: Response, actor: str = Depends(editor)):
    """Put an MT5 account on another server of its broker (found or created); LIVE needs approval."""
    _no_store(response)
    from .config_models import Mt5ServerMoveIn
    return _pending(response, store.move_mt5_account(actor, account_id, parse(Mt5ServerMoveIn, payload)))


@router.post('/accounts/{account_id}/mt5-addresses/refresh')
async def refresh_mt5_addresses(account_id: UUID, payload: dict, response: Response, actor: str = Depends(editor)):
    """Update the account's server addresses from the MT5 broker directory (or an analysed servers.dat)
    and measure them all again."""
    _no_store(response)
    from .config_models import Mt5AddressRefreshIn
    data = parse(Mt5AddressRefreshIn, payload)
    return await run_in_threadpool(store.refresh_mt5_addresses, actor, account_id, data.catalog_id)


@router.post('/accounts/{account_id}/mt5-latency')
async def measure_account_latency(account_id: UUID, response: Response, actor: str = Depends(editor)):
    """Measure every enabled address of the account's server now; returns the account with its new order."""
    _no_store(response)
    with store.transaction('read') as db:
        account = store.get_record(db, 'accounts', account_id)
    if not account or account.get('platform') != 'MT5':
        raise HTTPException(404, 'MT5 account not found.')
    await run_in_threadpool(store.refresh_latency_if_stale, account['connection_id'], actor, True)
    with store.transaction('read') as db:
        return store.get_record(db, 'accounts', account_id)


@router.get('/instruments/{instrument_id}/broker-hours')
def broker_hours(instrument_id: UUID, _: Principal = Depends(current_user)):
    """1.27.0 (G-MD-04): the broker's own sessions for this instrument, per mapped symbol, as the MT5 terminal last
    reported them (read only; applying them to the instrument is the operator's save)."""
    with store.transaction('read') as db:
        rows = db.execute("""SELECT m.broker_symbol, c.code AS connection_code, a.code AS account_code, k.trading_hours
                              FROM cfg_symbol_mappings m JOIN cfg_connections c ON c.id=m.connection_id
                              JOIN cfg_accounts a ON a.connection_id=m.connection_id
                              JOIN md_symbol_catalog k ON k.account_id=a.id AND k.broker_symbol=m.broker_symbol
                             WHERE m.instrument_id=%s AND k.trading_hours IS NOT NULL ORDER BY c.code, a.code""", (instrument_id,)).fetchall()
    return {'items': [store.clean(dict(r)) for r in rows],
            'note': 'Sessions are in the broker server\'s time with its UTC offset at the last push (re-read after a daylight-saving change).'}


@router.get('/adapters')
def adapter_catalogue(response: Response, _: Principal = Depends(current_user)):
    """Every access technology COREI connects through, its role and build state."""
    from .adapters import catalogue
    response.headers['Cache-Control'] = 'no-store'
    return catalogue()


@router.post('/venues', status_code=201)
def setup_venue(payload: dict, response: Response, actor: str = Depends(editor)):
    """Add a "who" under a technology in one step: the provider (existing, or new) and its server,
    FIX session or API connection. LIVE connections with new addresses go to approval as usual."""
    _no_store(response)
    from .config_models import VenueSetupIn
    return _pending(response, store.setup_venue(actor, parse(VenueSetupIn, payload)))


@router.post('/upstox/account-setup', status_code=201)
def setup_upstox_account(payload: dict, request: Request, response: Response, actor: str = Depends(editor)):
    """Add an Upstox account in one step: broker, API connection, app key and secret, account."""
    _no_store(response)
    credential = payload.get('credential')
    secret = None
    if credential:
        secret = parse(CredentialEnvelope, {'credential': {'kind': 'OAUTH_CLIENT', **credential}}, secret=True).credential
    account = payload.get('account') if isinstance(payload.get('account'), dict) else {}
    base = request.headers.get('origin') or f"https://{request.headers.get('host', 'localhost')}"
    return store.setup_upstox_account(actor, account, secret, base)


def _pending(response: Response, result: dict) -> dict:
    """A change that needs a second person returns 202 with the change request."""
    if 'change_request' in result:
        response.status_code = 202
    return result


# ---------- records ----------

@router.get('/{entity}')
def list_entity(entity: Entity, response: Response, q: str = Query('', max_length=120),
                provider_id: UUID | None = None, connection_id: UUID | None = None,
                instrument_id: UUID | None = None, account_id: UUID | None = None,
                asset_class: str | None = Query(None, max_length=20), include_archived: bool = False,
                _: str = Depends(require_operator)):
    _no_store(response)
    filters = {'provider_id': provider_id, 'connection_id': connection_id, 'account_id': account_id,
               'instrument_id': instrument_id, 'asset_class': asset_class}
    return {'items': store.list_records(entity, filters, q, include_archived)}


@router.get('/{entity}/{record_id}')
def get_entity(entity: Entity, record_id: UUID, response: Response, _: str = Depends(require_operator)):
    _no_store(response)
    with store.transaction('read') as db:
        row = store.get_record(db, entity, record_id)
    if row is None:
        raise HTTPException(404, 'Record not found.')
    return row


def _catalogue_guard(entity: str, request: Request) -> None:
    """1.33.0: instruments and providers are one catalogue shared by every organisation: the platform edits it, or every
    organisation's admins when Platform › Settings › catalogue_writes is ORG_ADMINS."""
    if entity not in ('instruments', 'providers'):
        return
    from .access import gate
    if gate.platform_ok(request):
        return
    from .access import service as access
    with store.transaction('read') as db:
        mode = (access._setting(db, 'catalogue_writes', {}) or {}).get('mode', 'PLATFORM_ONLY')
    if mode != 'ORG_ADMINS':
        raise HTTPException(403, 'Instruments and providers are a shared catalogue edited by the platform (Platform › Settings › catalogue_writes).')


@router.post('/{entity}', status_code=201)
def create_entity(entity: Entity, payload: dict, response: Response, request: Request, actor: str = Depends(editor)):
    _no_store(response)
    _catalogue_guard(entity, request)
    created = store.create(actor, entity, parse(store.SPECS[entity].model, payload))
    if entity == 'accounts' and isinstance(created, dict) and created.get('id') and not created.get('change_request'):
        # A new MT5 account uses the default bridge node at once (Setup › Bridge nodes), so no route is typed by hand.
        with store.transaction('read') as db:
            mt5 = db.execute("SELECT c.platform FROM cfg_connections c WHERE c.id=%s", (created['connection_id'],)).fetchone()
        if mt5 and mt5['platform'] == 'MT5':
            from . import bridge_nodes
            attached = bridge_nodes.attach_default(actor, UUID(str(created['id'])))
            if attached and attached['added']:
                created = {**created, 'bridge_route_added': True}
    return _pending(response, created)


@router.put('/{entity}/{record_id}')
def update_entity(entity: Entity, record_id: UUID, payload: dict, response: Response, request: Request,
                  actor: str = Depends(editor)):
    _no_store(response)
    _catalogue_guard(entity, request)
    version = parse(VersionIn, {'version': payload.pop('version', None)}).version
    reason = str(payload.pop('reason', '') or '')[:500]   # needed when an identifying field changes (store.IDENTITY)
    return _pending(response, store.update(actor, entity, record_id, parse(store.SPECS[entity].model, payload), version, reason=reason))


@router.delete('/{entity}/{record_id}', status_code=204)
def delete_entity(entity: Entity, record_id: UUID, request: Request, version: int = Query(ge=1),
                  actor: str = Depends(editor)):
    _catalogue_guard(entity, request)
    store.delete(actor, entity, record_id, version)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})


@router.put('/{owner}/{owner_id}/credential')
def put_credential(owner: Literal['connections', 'accounts'], owner_id: UUID, payload: dict, response: Response,
                   actor: str = Depends(editor), _: Principal = Depends(require_reauth)):
    _no_store(response)
    envelope = parse(CredentialEnvelope, payload, secret=True)
    return _pending(response, store.set_credential(actor, owner, owner_id, envelope.credential))


@router.delete('/{owner}/{owner_id}/credential', status_code=204)
def delete_credential(owner: Literal['connections', 'accounts'], owner_id: UUID,
                      level: Literal['FULL', 'READ_ONLY'] | None = None,
                      actor: str = Depends(editor), _: Principal = Depends(require_reauth)):
    store.clear_credential(actor, owner, owner_id, level)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})
