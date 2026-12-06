"""Upstox portfolio stream: order, position and holding updates pushed by Upstox ring COREI's own look-up at once.

Why it exists: Phase 5b (S-1.2, DEC-169). Working Upstox orders were looked up every 15 s; a fill or a rejection sat
unseen until then. Upstox pushes each order change on its portfolio WebSocket.
Purpose: one stream per Upstox account that has today's login (not switched off on its server); each order update
finds the COREI order (by Upstox order ID or COREI's tag, on that account only) and runs execution.check_one — the
same look-up the sync runs, which applies fills once each by trade ID; an update for an order COREI did not send, or
a position/holding change, asks for a reconciliation (at most once a minute per account).
Responsibilities: the stream is a doorbell, never a second owner of order state: nothing in a pushed message is
written to an order directly, so a malformed or replayed message cannot move an order or book a fill. Reconnects with
back-off; a missing login stops the stream until the next login; status per account for the Execution screen.
Must never: send, amend or cancel an order; write order state itself; log the token or the authorised URL; let one
account's stream stop another's.
Dependencies: md.upstox_stream (WebSocket client), trading.brokers (Upstox REST, host check), trading.execution
(check_one), trading.posttrade (reconcile), config_store. Consumers: execution._loop (manage), trading_api (status),
tests.
Architectural position: Stage 7 execution, Upstox adapter, beside the dispatcher's sync.
"""
from __future__ import annotations

import json
import logging
import socket
import threading
import time
from datetime import datetime, timezone
from uuid import UUID

from .. import config_store as store
from ..md import upstox_stream as us

log = logging.getLogger('corei.upstox_portfolio')
AUTHORIZE = '/v2/feed/portfolio-stream-feed/authorize'
DIRECT = 'wss://api.upstox.com/v2/feed/portfolio-stream-feed'
UPDATE_TYPES = 'order,position,holding'
RECONCILE_EVERY = 60.0
OPEN_STATES = ('SUBMITTED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING', 'UNKNOWN')

_lock = threading.Lock()
_streams: dict[str, 'Stream'] = {}
_status: dict[str, dict] = {}
_last_recon: dict[str, float] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse(raw) -> dict | None:
    """A pushed message → {'type', 'order_id', 'tag', 'status'}; None when it is not a readable update."""
    try:
        msg = json.loads(raw)
    except (TypeError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(msg, dict) or not msg.get('update_type'):
        return None
    kind = str(msg['update_type']).lower()
    out = {'type': kind}
    if kind == 'order':
        out.update({'order_id': str(msg.get('order_id') or '')[:64] or None, 'tag': str(msg.get('tag') or '')[:64] or None,
                    'status': str(msg.get('status') or '')[:64]})
    return out


def _reconcile_soon(account_id) -> bool:
    key = str(account_id)
    with _lock:
        if time.monotonic() - _last_recon.get(key, -1e9) < RECONCILE_EVERY:
            return True
        _last_recon[key] = time.monotonic()
    from . import posttrade
    try:
        posttrade.reconcile(account_id, 'portfolio-stream')
    except Exception:  # noqa: BLE001 - the stream keeps running; the reconciliation's own run records the failure
        log.warning('reconcile after a portfolio update failed', exc_info=True)
    return True


def handle(account_id, raw, actor: str = 'portfolio-stream') -> dict | None:
    """One pushed message: look the matching COREI order(s) up, or ask for a reconciliation."""
    update = parse(raw)
    if update is None:
        return None
    if update['type'] != 'order':
        return {'type': update['type'], 'orders': [], 'reconcile': _reconcile_soon(account_id) if update['type'] in ('position', 'holding') else False}
    keys = [k for k in (update['order_id'], update['tag']) if k]
    if not keys:
        return {'type': 'order', 'orders': [], 'reconcile': False}
    with store.transaction('read') as db:
        rows = db.execute("""SELECT id FROM oms_orders WHERE account_id=%s AND mode='BROKER' AND state = ANY(%s)
                               AND (broker_order_id = ANY(%s) OR broker_tag = ANY(%s)) ORDER BY created_at""",
                          (str(account_id), list(OPEN_STATES), keys, keys)).fetchall()
    ids = [str(r['id']) for r in rows]
    if not ids:
        with store.transaction('read') as db:   # already settled in COREI: nothing to do; otherwise not COREI's order
            known = db.execute("SELECT 1 FROM oms_orders WHERE account_id=%s AND mode='BROKER' AND (broker_order_id = ANY(%s) OR broker_tag = ANY(%s))",
                               (str(account_id), keys, keys)).fetchone()
        return {'type': 'order', 'orders': [], 'reconcile': False if known else _reconcile_soon(account_id)}
    from . import execution
    for oid in ids:
        execution.check_one(oid, actor)
    return {'type': 'order', 'orders': ids, 'reconcile': False}


def eligible(db) -> list:
    """Upstox accounts with today's login whose server does not switch the stream off."""
    from . import brokers
    rows = db.execute("""SELECT a.id, c.settings FROM cfg_accounts a JOIN cfg_connections c ON c.id = a.connection_id
                           JOIN cfg_session_tokens t ON t.account_id = a.id
                          WHERE t.expires_at > now() AND a.status = 'ACTIVE' ORDER BY a.code""").fetchall()
    return [r['id'] for r in rows if brokers.upstox_host((r['settings'] or {}).get('api_base_url'))
            and str((r['settings'] or {}).get('order_updates_stream') or 'ON').upper() != 'OFF']


def _authorize(account_id) -> tuple[str, dict]:
    """The one-time stream URL; Upstox's direct URL with the bearer header when authorize is not offered."""
    from . import brokers
    up = brokers.Upstox(account_id, 'portfolio-stream', 'Upstox portfolio stream (order updates)')
    try:
        data = up.call('GET', AUTHORIZE, params={'update_types': UPDATE_TYPES}) or {}
        url = data.get('authorized_redirect_uri') or data.get('authorizedRedirectUri')
        if url:
            return url, {}
    except brokers.Refused:
        pass
    return f'{DIRECT}?update_types={UPDATE_TYPES.replace(",", "%2C")}', {'Authorization': up._auth}


class Stream(threading.Thread):
    def __init__(self, account_id, code: str):
        super().__init__(daemon=True, name=f'upstox-portfolio-{code}')
        self.account_id, self.code = account_id, code
        self.stop = threading.Event()
        self.ws: us.WebSocket | None = None
        with _lock:
            _status[code] = {'account_id': str(account_id), 'state': 'STARTING', 'connected_at': None, 'last_message_at': None,
                             'updates': 0, 'error': None}

    def _set(self, **fields) -> None:
        with _lock:
            _status[self.code].update(fields)

    def run_once(self) -> None:
        """One connection: read until it closes. Raises nothing; the state says what happened."""
        from . import brokers
        try:
            url, headers = _authorize(self.account_id)
            self.ws = us.WebSocket.connect(url, timeout=10, headers=headers)
        except brokers.NotSent as exc:
            self._set(state='LOGIN_NEEDED' if 'LOGIN' in str(exc) else 'FAILED', error=str(exc)[:200])
            return
        except (OSError, brokers.Refused, brokers.Lost) as exc:
            self._set(state='FAILED', error=f'{type(exc).__name__}: {exc}'[:200])
            return
        self._set(state='CONNECTED', connected_at=_now(), error=None)
        self.ws.sock.settimeout(5.0)
        try:
            while not self.stop.is_set():
                try:
                    message = self.ws.recv()
                except socket.timeout:
                    continue
                if message is None:
                    self._set(state='CLOSED')
                    return
                with _lock:
                    _status[self.code]['updates'] += 1
                    _status[self.code]['last_message_at'] = _now()
                try:
                    handle(self.account_id, message)
                except Exception:  # noqa: BLE001 - one bad update never ends the stream
                    log.exception('portfolio update for %s', self.code)
        except (OSError, ValueError) as exc:
            self._set(state='FAILED', error=f'{type(exc).__name__}: {exc}'[:200])
        finally:
            self.ws.close()

    def run(self) -> None:
        wait = 2.0
        while not self.stop.is_set():
            self.run_once()
            if _status[self.code]['state'] == 'LOGIN_NEEDED':
                return                                   # the next login starts a new stream
            wait = 2.0 if _status[self.code].get('connected_at') and _status[self.code]['state'] == 'CLOSED' else min(300.0, wait * 2)
            self.stop.wait(wait)


def manage() -> dict:
    """Start a stream for each eligible account, stop the others (called by the dispatcher loop)."""
    with store.transaction('read') as db:
        want = {str(i): None for i in eligible(db)}
        codes = {str(r['id']): r['code'] for r in db.execute('SELECT id, code FROM cfg_accounts WHERE id = ANY(%s)', (list(want),)).fetchall()} if want else {}
    with _lock:
        running = dict(_streams)
    for key, stream in running.items():
        if key not in want or not stream.is_alive():
            stream.stop.set()
            if stream.ws:
                stream.ws.close()
            with _lock:
                _streams.pop(key, None)
                if key not in want:
                    _status.pop(stream.code, None)
    for key in want:
        with _lock:
            if key in _streams:
                continue
        s = Stream(UUID(key), codes.get(key, key))
        with _lock:
            _streams[key] = s
        s.start()
    return status()


def status() -> dict:
    with _lock:
        return {k: dict(v) for k, v in _status.items()}
