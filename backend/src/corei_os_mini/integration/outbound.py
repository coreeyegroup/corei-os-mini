"""COREI asks CORE-AI (1.27.0, CR-35 / IG-G1): an outbound request/response call, signed and recorded.

Why it exists: the gateway let CORE-AI call COREI, and webhooks let COREI notify it, but COREI could not ask a
question and use the answer (review this deployment, explain this signal, second opinion on a desk plan). This adds
one synchronous call over the same trusted channel as webhooks.
Purpose: ask(actor, purpose, context, client_id=None) → {outcome, answer, …}. The destination is an ACTIVE integration
webhook subscribed to 'ask.request' (the receiver answers in the HTTP response body with JSON {"answer": …}); the
request carries the same X-COREI-Signature (HMAC-SHA256 of "timestamp.body") so the receiver can verify COREI sent it.
Every call is recorded in int_outbound_calls with its outcome, answered or not.
Must never: act on an answer (it is advice shown to a person or stored; orders, approvals and activations keep their
own paths); send a secret, credential or password in the request; follow a redirect or reach a private address (the
webhook destination rules apply); wait longer than the webhook's timeout; hide a failed call.
Dependencies: integration.webhooks (sign, validate_destination, opener), credentials, config_store.
Consumers: /api/config/integrations/ask (workstation), agents and future stage hooks.
Architectural position: integration boundary, outbound.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .. import config_store as store
from .. import credentials
from . import webhooks

EVENT = 'ask.request'
MAX_BYTES = 256_000
_SECRET_WORDS = ('password', 'secret', 'token', 'api_key', 'apikey', 'credential', 'private_key')


def _scrub(value):
    """Drop any key that names a secret, recursively (the request is context, never credentials)."""
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items() if not any(w in str(k).lower() for w in _SECRET_WORDS)}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    return value


def _destination(db, client_id: UUID | None) -> dict | None:
    return db.execute("""SELECT w.* FROM int_webhooks w JOIN int_clients c ON c.id=w.client_id
                         WHERE w.status='ACTIVE' AND %s = ANY(w.events) AND (%s::uuid IS NULL OR w.client_id=%s)
                         ORDER BY w.created_at LIMIT 1""", (EVENT, client_id, client_id)).fetchone()


def ask(actor: str, purpose: str, context: dict, client_id: UUID | None = None) -> dict:
    call_id = uuid4()
    request = {'event': EVENT, 'event_id': str(call_id), 'purpose': purpose, 'asked_by': actor, 'context': _scrub(context)}
    with store.transaction('read') as db:
        hook = _destination(db, client_id)
    hook = dict(hook) if hook else None
    status = answer = None
    outcome, error, ms = 'NO_ENDPOINT', '', None
    if hook:
        t0 = time.monotonic()
        try:
            secret = credentials.decrypt(hook['id'], bytes(hook['secret']))['secret']
            body = json.dumps(request, separators=(',', ':'), default=str).encode()
            ts = str(int(time.time()))
            webhooks.validate_destination(hook['url'])
            req = urllib.request.Request(hook['url'], data=body, method='POST', headers={
                'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': 'COREI-OS-MINI-ask/1',
                'X-COREI-Event': EVENT, 'X-COREI-Event-Id': str(call_id), 'X-COREI-Timestamp': ts,
                'X-COREI-Signature': webhooks.sign(secret, ts, body)})
            with webhooks._opener.open(req, timeout=hook['timeout_seconds']) as resp:  # noqa: S310 - destination checked above
                status = resp.status
                raw = resp.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                outcome, error = 'INVALID_ANSWER', f'answer larger than {MAX_BYTES} bytes'
            else:
                parsed = json.loads(raw.decode() or 'null')
                if isinstance(parsed, dict) and 'answer' in parsed:
                    outcome, answer = 'ANSWERED', parsed
                else:
                    outcome, error = 'INVALID_ANSWER', 'the answer must be a JSON object with an "answer" field'
        except TimeoutError:
            outcome, error = 'TIMEOUT', f"no answer within {hook['timeout_seconds']} s"
        except urllib.error.HTTPError as exc:
            status, outcome, error = exc.code, 'ERROR', f'HTTP {exc.code}'
        except (urllib.error.URLError, OSError, ValueError) as exc:
            outcome, error = ('TIMEOUT' if 'timed out' in str(exc).lower() else 'ERROR'), str(exc)[:300]
        ms = round((time.monotonic() - t0) * 1000)
    else:
        error = f"No active integration webhook is subscribed to '{EVENT}' (Configuration › Integrations › Webhooks)."
    with store.transaction('write') as db:
        db.execute("""INSERT INTO int_outbound_calls(id, webhook_id, client_id, purpose, request, http_status, response, outcome, error, ms, asked_by)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                   (call_id, hook['id'] if hook else None, hook['client_id'] if hook else None, purpose, Jsonb(request), status,
                    Jsonb(answer) if answer is not None else None, outcome, error, ms, actor))
        store.audit(db, actor, 'ASK_INTEGRATION', 'int_outbound_call', call_id, None, {'purpose': purpose, 'outcome': outcome}, 'Outbound ask')
    return {'id': str(call_id), 'purpose': purpose, 'outcome': outcome, 'http_status': status, 'answer': answer, 'error': error, 'ms': ms,
            'advice_only': True}


def recent(db, limit: int = 50) -> list[dict]:
    return [store.clean(dict(r)) for r in db.execute(
        'SELECT id, purpose, outcome, http_status, error, ms, asked_by, asked_at, response FROM int_outbound_calls ORDER BY asked_at DESC LIMIT %s',
        (limit,)).fetchall()]
