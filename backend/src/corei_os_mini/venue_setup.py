"""Venue setup (split out of config_store.py in 1.27.0, CR-30): MT5 latency history and one-step account setup.

Why it exists: config_store.py held both the generic record store and the venue-specific one-step setups (MT5 venue,
MT5 account and its move between servers, Upstox account, access-point refresh, latency history). The venue part is
one job and now has its own file. Behaviour is unchanged; config_store re-exports every name (module __getattr__), so
`store.setup_venue(...)` and `from .config_store import setup_mt5_account` keep working.
Purpose: record_latency, refresh_latency_if_stale, connection_latency, setup_venue, setup_upstox_account,
move_mt5_account, refresh_mt5_addresses, setup_mt5_account.
Must never: store a credential outside config_store's credential path; skip the four-eyes request on LIVE changes;
write a record without its audit row in the same transaction.
Dependencies: config_store (transaction, audit, rules, insert/update, credentials), config_models.
Consumers: config_api, controls, broker_session (through config_store).
Architectural position: configuration write path, venue-specific.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError

from .config_models import AccountIn, ConnectionIn, ProviderIn, BridgeTokenCredential, Mt5AccountSetupIn, Mt5Settings
from .config_store import _connection, _connection_needs_approval, _insert, _log, _rules, _save_credential, _secret_fields, audit, clean, four_eyes_on, get_record, latest_latency, request_change, transaction, update


def record_latency(actor: str, connection_id: UUID, measured_from: str, results: list[dict]) -> None:
    with transaction('update') as db:
        connection = _connection(db, connection_id)
        if connection['platform'] != 'MT5':
            raise HTTPException(422, 'Latency is measured for MT5 connections only.')
        for r in results:
            db.execute('INSERT INTO cfg_latency_checks(connection_id,host,port,reachable,latency_ms,error,measured_from,measured_by) '
                       'VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                       (connection_id, r['host'], r['port'], r['reachable'], r['latency_ms'], (r['error'] or None) and r['error'][:200],
                        measured_from, actor))


# FASTEST routing is only as good as its measurements: a measurement older than this is taken again
# automatically before COREI logs in (broker reads, collector start).
LATENCY_MAX_AGE = timedelta(hours=6)


def refresh_latency_if_stale(connection_id, actor: str = 'system', force: bool = False) -> bool:
    """Measure every enabled address of an MT5 server again when any is unmeasured or older than
    LATENCY_MAX_AGE (or when forced). Returns True when a measurement was taken. Never raises:
    a failed refresh leaves the previous order in place."""
    from . import latency as latency_check
    try:
        with transaction('read') as db:
            conn = db.execute('SELECT platform, adapter, settings FROM cfg_connections WHERE id=%s', (connection_id,)).fetchone()
            if not conn or conn['platform'] != 'MT5' or conn['adapter'] == 'TERMINAL_BRIDGE':
                return False
            points = [(p['host'], int(p['port'])) for p in conn['settings'].get('access_points', []) if p.get('enabled', True)]
            latest = latest_latency(db, [connection_id]).get(str(connection_id), {})
        now = datetime.now(timezone.utc)
        stale = [k for k in points if k not in latest or now - datetime.fromisoformat(latest[k]['measured_at']) > LATENCY_MAX_AGE]
        if not points or (not stale and not force):
            return False
        measured = latency_check.measure_blocking(points)
        record_latency(actor, connection_id, measured['measured_from'], measured['results'])
        return True
    except Exception:  # noqa: BLE001 - routing falls back to the last order
        _log.warning('latency refresh failed for connection %s', connection_id, exc_info=True)
        return False


def connection_latency(connection_id: UUID) -> list[dict]:
    with transaction('read') as db:
        latest = latest_latency(db, [connection_id]).get(str(connection_id), {})
    return [{'host': h, 'port': p, **v} for (h, p), v in latest.items()]


def _server_key(name: str) -> str:
    return ' '.join(name.split()).lower()


def _connection_code(db, provider_code: str, environment: str, tag: str = 'MT5') -> str:
    base = f'{provider_code}_{tag}_{environment}'[:29].rstrip('_')
    taken = {r['code'] for r in db.execute('SELECT code FROM cfg_connections WHERE code LIKE %s AND tenant_id = corei_ctx_tenant()', (base + '%',)).fetchall()}
    code, n = base, 2
    while code in taken:
        code, n = f'{base}_{n}', n + 1
    return code


def setup_venue(actor: str, data, approved: bool = False) -> dict:
    """Who + server in one transaction: create the provider when new, then the connection. The connection's
    code and name are filled in when left empty. A LIVE connection that adds addresses needs approval
    (four-eyes); the new provider is kept and the connection waits as a change request."""
    with transaction('create') as db:
        provider_action = 'REUSED'
        if data.provider is not None:
            provider_id = _insert(db, actor, 'providers', data.provider, 'Created with its first connection')
            provider_action = 'CREATED'
        else:
            provider_id = data.provider_id
        provider = db.execute('SELECT * FROM cfg_providers WHERE id=%s', (provider_id,)).fetchone()
        if not provider:
            raise HTTPException(422, 'Provider does not exist.')
        if provider['status'] == 'ARCHIVED':
            raise HTTPException(409, f"Provider {provider['code']} is archived. Restore it first.")
        raw = dict(data.connection)
        platform, env = raw.get('platform'), raw.get('environment', 'DEMO')
        tag = {'MT5': 'MT5', 'FIX': 'FIX', 'REST_API': 'API'}.get(platform, 'CONN')
        if not raw.get('code'):
            raw['code'] = _connection_code(db, provider['code'], env, tag)
        if not raw.get('name'):
            where = (raw.get('settings') or {})
            label = where.get('server_name') or (f"{where.get('host')}:{where.get('port')}" if where.get('host') else where.get('api_base_url', ''))
            raw['name'] = f"{provider['name']} {tag} {str(env).lower()} · {label}"[:120]
        try:
            connection = ConnectionIn.model_validate({**raw, 'provider_id': str(provider_id)})
        except ValidationError as exc:
            def where(loc):  # settings are checked inside the connection model; name them as settings fields
                path = '.'.join(str(p) for p in loc)
                return 'connection.' + (path if not loc or loc[0] in ConnectionIn.model_fields else 'settings.' + path)
            raise HTTPException(422, [{'field': where(e['loc']), 'message': e['msg'].removeprefix('Value error, ')}
                                      for e in exc.errors()]) from None
        values = connection.model_dump(mode='json')
        if not approved and four_eyes_on(db):
            reasons = _connection_needs_approval(None, values)
            if reasons:
                _rules(db, 'connections', connection.model_dump(mode='python'), None)
                pending = request_change(db, actor, 'connections', uuid4(), 'CREATE_CONNECTION',
                                         f"New LIVE connection {values['code']} for {provider['code']} {' and '.join(reasons)}", {'record': values})
                return {**pending, 'provider_action': provider_action, 'provider': clean(provider)}
        connection_id = _insert(db, actor, 'connections', connection, 'Added under Connectivity')
        return {'provider_action': provider_action, 'provider': clean(provider),
                'connection': get_record(db, 'connections', connection_id)}


UPSTOX_API = 'https://api.upstox.com'


def setup_upstox_account(actor: str, data: dict, credential: BaseModel | None, base_url: str) -> dict:
    """Upstox in one step: the broker (created if missing), its API connection (reused when it exists),
    the app's key and secret (saved on the connection when it has none), then the account. Upstox has no
    demo environment for market data, so the connection is LIVE; nothing here can send an order."""
    redirect = base_url.rstrip('/') + '/api/oauth/upstox/callback'
    with transaction('create') as db:
        provider = db.execute("SELECT * FROM cfg_providers WHERE upper(code) IN ('UPSTOX','UPSTOK') AND status <> 'ARCHIVED' "
                              "ORDER BY code='UPSTOX' DESC LIMIT 1").fetchone()
        provider_action = 'REUSED'
        if not provider:
            pid = _insert(db, actor, 'providers', ProviderIn.model_validate({
                'code': 'UPSTOX', 'name': 'Upstox', 'kind': 'BROKER', 'legal_entity': 'RKSV Securities India Pvt. Ltd.',
                'regulator': 'SEBI', 'jurisdiction': 'India', 'execution_model': 'EXCHANGE', 'website': 'https://upstox.com'}),
                'Created while adding an Upstox account')
            provider = db.execute('SELECT * FROM cfg_providers WHERE id=%s', (pid,)).fetchone()
            provider_action = 'CREATED'
        connection = db.execute("SELECT * FROM cfg_connections WHERE provider_id=%s AND platform='REST_API' AND status <> 'ARCHIVED' "
                                "AND settings->>'api_base_url' LIKE '%%upstox%%' ORDER BY created_at LIMIT 1 FOR UPDATE",
                                (provider['id'],)).fetchone()
        connection_action = 'REUSED'
        if not connection:
            cid = _insert(db, actor, 'connections', ConnectionIn.model_validate({
                'provider_id': provider['id'], 'code': _connection_code(db, provider['code'], 'LIVE', 'API'),
                'name': 'Upstox API', 'platform': 'REST_API', 'environment': 'LIVE', 'purpose': 'BOTH', 'adapter': 'NATIVE',
                'settings': {'api_base_url': UPSTOX_API, 'stream_url': 'wss://api.upstox.com/v3/feed/market-data-feed',
                             'auth_method': 'OAUTH2', 'oauth_redirect_url': redirect},
                'server_utc_offset_minutes': 330, 'dst_rule': 'NONE', 'clock_source': 'MANUAL',
                'max_orders_per_second': 10, 'max_order_burst': 10}), 'Created while adding an Upstox account')
            connection = db.execute('SELECT * FROM cfg_connections WHERE id=%s', (cid,)).fetchone()
            connection_action = 'CREATED'
        elif connection['settings'].get('auth_method') != 'OAUTH2':
            raise HTTPException(409, f"Connection {connection['code']} uses API keys, not the Upstox login. Archive it or edit it first.")
        has_key = db.execute('SELECT 1 FROM cfg_credentials WHERE connection_id=%s', (connection['id'],)).fetchone()
        if not has_key and credential is None:
            raise HTTPException(422, [{'field': 'credential', 'message': 'Enter the API key and API secret of your Upstox app.'}])
        try:
            account = AccountIn.model_validate({**data, 'connection_id': str(connection['id'])})
        except ValidationError as exc:
            raise HTTPException(422, [{'field': 'account.' + '.'.join(str(p) for p in e['loc']),
                                       'message': e['msg'].removeprefix('Value error, ')} for e in exc.errors()]) from None
        account_id = _insert(db, actor, 'accounts', account, 'Upstox account')
        if credential is not None and not has_key:
            _save_credential(db, actor, 'connections', connection['id'], credential, approved=True)
        return {'provider_action': provider_action, 'connection_action': connection_action,
                'redirect_url': connection['settings'].get('oauth_redirect_url'),
                'connection': get_record(db, 'connections', connection['id']), 'account': get_record(db, 'accounts', account_id)}


def _mt5_account(db, account_id, lock: bool = False) -> tuple[dict, dict]:
    account = db.execute('SELECT * FROM cfg_accounts WHERE id=%s' + (' FOR UPDATE' if lock else ''), (account_id,)).fetchone()
    if not account:
        raise HTTPException(404, 'Account not found.')
    connection = db.execute('SELECT * FROM cfg_connections WHERE id=%s', (account['connection_id'],)).fetchone()
    if connection['platform'] != 'MT5':
        raise HTTPException(409, 'Servers and addresses are chosen per account for MT5 accounts only.')
    return account, connection


def move_mt5_account(actor: str, account_id: UUID, data, approved: bool = False, reason: str = '') -> dict:
    """Put an MT5 account on another server of the same broker: the server record for (broker, environment,
    server name) is reused or created, addresses it lacks are added, and the account moves with its id,
    password, groups and history. Pinned addresses belong to the old server, so the account goes back to
    'fastest'. A LIVE move changes where the password is sent: it needs approval under four-eyes."""
    from .config_models import Mt5Settings
    with transaction('update') as db:
        account, current = _mt5_account(db, account_id, lock=True)
        if account['version'] != data.version:
            raise HTTPException(409, 'This account was changed by someone else. Reload and try again.')
        if current['adapter'] == 'TERMINAL_BRIDGE':
            raise HTTPException(409, 'This account is read through the MT5 terminal bridge: the terminal chooses the server. '
                                     'Log the terminal in to the new server instead.')
        env = current['environment']
        target_name = data.server.server_name
        if _server_key(target_name) == _server_key(current['settings'].get('server_name', '')):
            raise HTTPException(409, f'The account is already on {target_name}. Use Refresh addresses to update its addresses.')
        matches = [c for c in db.execute(
            "SELECT * FROM cfg_connections WHERE provider_id=%s AND platform='MT5' AND environment=%s AND status <> 'ARCHIVED' "
            'ORDER BY code FOR UPDATE', (current['provider_id'], env)).fetchall()
            if _server_key(c['settings'].get('server_name', '')) == _server_key(target_name)]
        target = matches[0] if matches else None
        if env == 'LIVE' and not approved and four_eyes_on(db):
            return request_change(db, actor, 'accounts', account_id, 'ACCOUNT_SERVER',
                                  f"Move LIVE MT5 account {account['code']} (login {account['external_account_id']}) from "
                                  f"{current['settings'].get('server_name')} to {target_name}"
                                  f"{'' if target else ' (new server record)'}",
                                  {'account_id': str(account_id), 'move': data.model_dump(mode='json')},
                                  base_version=data.version, reason=data.reason)
        action = 'REUSED'
        if target is None:
            provider = db.execute('SELECT * FROM cfg_providers WHERE id=%s', (current['provider_id'],)).fetchone()
            new = ConnectionIn.model_validate({
                'provider_id': current['provider_id'], 'code': _connection_code(db, provider['code'], env),
                'name': f"{provider['name']} MT5 {env.lower()} · {target_name}"[:120], 'platform': 'MT5', 'environment': env,
                'purpose': current['purpose'], 'adapter': current['adapter'], 'settings': data.server.model_dump(mode='json')})
            target_id = _insert(db, actor, 'connections', new, reason or data.reason or f"Created when {account['code']} moved server")
            action = 'CREATED'
        else:
            target_id = target['id']
            have = {(p['host'], int(p['port'])) for p in target['settings'].get('access_points', [])}
            extra = [p for p in data.server.access_points if (p.host, p.port) not in have]
            if extra:
                settings = Mt5Settings.model_validate({**target['settings'], 'access_points': [
                    *target['settings'].get('access_points', []), *[p.model_dump(mode='json') for p in extra]]}).model_dump(mode='json')
                after = db.execute('UPDATE cfg_connections SET settings=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *',
                                   (Jsonb(settings), target_id)).fetchone()
                audit(db, actor, 'UPDATE', 'connection', target_id, target, after, f"Added {len(extra)} address(es) when {account['code']} moved server")
                action = 'ADDRESSES_ADDED'
        mode = 'FASTEST' if account['access_mode'] == 'ACCOUNT' else account['access_mode']
        after = db.execute("UPDATE cfg_accounts SET connection_id=%s, access_mode=%s, access_points='[]'::jsonb, version=version+1, "
                           'updated_at=now() WHERE id=%s RETURNING *', (target_id, mode, account_id)).fetchone()
        audit(db, actor, 'MOVE_SERVER', 'account', account_id, account, after,
              reason or data.reason or f"{current['settings'].get('server_name')} → {target_name}")
        return {'connection_action': action, 'account': get_record(db, 'accounts', account_id),
                'connection': get_record(db, 'connections', target_id)}


def refresh_mt5_addresses(actor: str, account_id: UUID, catalog_id: str | None = None) -> dict:
    """The account's server as the broker publishes it now (MT5 broker directory, or an analysed
    servers.dat): addresses the record lacks are added (LIVE: through approval under four-eyes),
    addresses the broker no longer lists are reported and left for a person to untick, then every
    address is measured so 'fastest' uses the new list."""
    from . import broker_catalog
    from .config_models import Mt5Settings
    with transaction('read') as db:
        account, connection = _mt5_account(db, account_id)
        provider = db.execute('SELECT name FROM cfg_providers WHERE id=%s', (connection['provider_id'],)).fetchone()
    name = connection['settings'].get('server_name', '')
    if catalog_id:
        listed = broker_catalog.server(broker_catalog.recall(catalog_id, actor), name)
        source = 'SERVERS_DAT'
    else:
        listed = None
        for term in dict.fromkeys([name.split('-')[0].strip(), provider['name']]):
            try:
                found = broker_catalog.search_directory(term[:64])
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                continue
            listed = next((e for e in found['servers'] if _server_key(e['server_name']) == _server_key(name)), None)
            if listed:
                break
        if listed is None:
            raise HTTPException(404, f'The MT5 broker directory does not list {name}. Use a servers.dat from a terminal logged in to it.')
        source = 'DIRECTORY'
    have = {(p['host'], int(p['port'])) for p in connection['settings'].get('access_points', [])}
    published = {(p['host'].lower(), int(p['port'])): p for p in listed['access_points']}
    extra = [{'name': p.get('name') or name, 'host': h, 'port': port, 'enabled': True, 'source': source,
              'confirmed_at': datetime.now(timezone.utc).isoformat(timespec='seconds')} for (h, port), p in published.items() if (h, port) not in have]
    not_listed = [{'host': h, 'port': p} for (h, p) in have if (h, p) not in published]
    pending = None
    if extra:
        settings = Mt5Settings.model_validate({**connection['settings'], 'access_points': [*connection['settings'].get('access_points', []), *extra]})
        record = ConnectionIn.model_validate({k: connection[k] for k in ConnectionIn.model_fields if k in connection} | {
            'settings': settings.model_dump(mode='json')})
        result = update(actor, 'connections', connection['id'], record, connection['version'],
                        reason=f"{len(extra)} address(es) published by the broker ({source.lower().replace('_', '.')})")
        pending = result.get('change_request')
    if not pending:
        refresh_latency_if_stale(connection['id'], actor, force=True)
    with transaction('read') as db:
        return {'server_name': name, 'source': source, 'published': len(published), 'added': 0 if pending else len(extra),
                'awaiting_approval': len(extra) if pending else 0, 'change_request': pending, 'not_listed': not_listed,
                'account': get_record(db, 'accounts', account_id)}


def setup_mt5_account(actor: str, data: Mt5AccountSetupIn, approved: bool = False, reason: str = '') -> dict:
    """Login + server in one step. Finds the provider's connection for this server and
    environment (or the one named), adds addresses it lacks when asked, creates it when
    there is none, then creates the account and stores its password — all or nothing."""
    picked = [(p.host, p.port) for p in data.server.access_points]
    with transaction('create') as db:
        provider = db.execute('SELECT * FROM cfg_providers WHERE id=%s', (data.provider_id,)).fetchone()
        if not provider:
            raise HTTPException(422, 'Provider does not exist.')
        if data.connection_id:
            connection = db.execute('SELECT * FROM cfg_connections WHERE id=%s FOR UPDATE', (data.connection_id,)).fetchone()
            if not connection or connection['provider_id'] != data.provider_id or connection['platform'] != 'MT5' \
                    or connection['environment'] != data.environment \
                    or _server_key(connection['settings'].get('server_name', '')) != _server_key(data.server.server_name):
                raise HTTPException(422, 'The chosen connection is not this provider\'s MT5 connection for this server and environment.')
        else:
            matches = [c for c in db.execute(
                "SELECT * FROM cfg_connections WHERE provider_id=%s AND platform='MT5' AND environment=%s ORDER BY code FOR UPDATE",
                (data.provider_id, data.environment)).fetchall()
                if _server_key(c['settings'].get('server_name', '')) == _server_key(data.server.server_name)]
            if len(matches) > 1:
                raise HTTPException(409, f'{len(matches)} connections use server {data.server.server_name}: '
                                         f"{', '.join(c['code'] for c in matches)}. Choose one.")
            connection = matches[0] if matches else None
        if data.environment == 'LIVE' and not approved and four_eyes_on(db):
            have = {(p['host'], int(p['port'])) for p in (connection['settings'].get('access_points', []) if connection else [])}
            extra = [p for p in data.server.access_points if (p.host, p.port) not in have]
            if connection is None or (extra and data.add_missing_addresses):
                what = (f'creates LIVE connection for {data.server.server_name}' if connection is None
                        else f'adds {len(extra)} address(es) to LIVE connection {connection["code"]}')
                return request_change(db, actor, 'accounts', uuid4(), 'ACCOUNT_SETUP',
                                      f"Add MT5 account {data.account.get('code')} (login {data.account.get('external_account_id')}): {what}",
                                      {'setup': data.model_dump(mode='json', exclude={'credential', 'bridge_token'}),
                                       'credential': {'kind': 'MT5_LOGIN', 'access_level': data.credential.access_level} if data.credential else None},
                                      secret_fields={**(_secret_fields(data.credential) if data.credential else {}),
                                                     **({'bridge_token': data.bridge_token.get_secret_value()} if data.bridge_token else {})} or None,
                                      reason=reason)
        connection_action = 'REUSED'
        if connection is None:
            new = ConnectionIn.model_validate({
                'provider_id': data.provider_id, 'code': _connection_code(db, provider['code'], data.environment),
                'name': f"{provider['name']} MT5 {data.environment.lower()} · {data.server.server_name}"[:120],
                'platform': 'MT5', 'environment': data.environment, 'purpose': 'BOTH', 'adapter': data.adapter,
                'settings': data.server.model_dump(mode='json')})
            connection_id = _insert(db, actor, 'connections', new, reason or 'Created while adding an MT5 account')
            connection_action = 'CREATED'
            if data.adapter == 'TERMINAL_BRIDGE' and data.bridge_token:
                _save_credential(db, actor, 'connections', connection_id, BridgeTokenCredential(kind='BRIDGE_TOKEN', token=data.bridge_token),
                                 approved=True, reason=reason)
        else:
            connection_id = connection['id']
            have = {(p['host'], int(p['port'])) for p in connection['settings'].get('access_points', [])}
            extra = [p for p in data.server.access_points if (p.host, p.port) not in have]
            if extra and data.add_missing_addresses:
                settings = dict(connection['settings'])
                settings['access_points'] = [*settings.get('access_points', []),
                                             *[{**p.model_dump(mode='json'), 'enabled': False} for p in extra]]
                settings = Mt5Settings.model_validate(settings).model_dump(mode='json')
                after = db.execute('UPDATE cfg_connections SET settings=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *',
                                   (Jsonb(settings), connection_id)).fetchone()
                audit(db, actor, 'UPDATE', 'connection', connection_id, connection, after,
                      f'Added {len(extra)} address(es) while adding an MT5 account')
                connection_action = 'ADDRESSES_ADDED'
        payload = {**data.account, 'connection_id': str(connection_id)}
        try:
            account = AccountIn.model_validate(payload)
        except ValidationError as exc:
            raise HTTPException(422, [{'field': 'account.' + '.'.join(str(p) for p in e['loc']),
                                       'message': e['msg'].removeprefix('Value error, ')} for e in exc.errors()]) from None
        account_id = _insert(db, actor, 'accounts', account, reason)
        if data.credential:
            _save_credential(db, actor, 'accounts', account_id, data.credential, approved=True, reason=reason)
        return {'connection_action': connection_action, 'connection': get_record(db, 'connections', connection_id),
                'account': get_record(db, 'accounts', account_id), 'picked_addresses': len(picked)}
