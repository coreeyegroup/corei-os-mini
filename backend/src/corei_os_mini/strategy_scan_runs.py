"""Persistent, read-only strategy evaluations with one committed unit per instrument.

Must never: place orders or activate anything; scans are read-only evaluations.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections import Counter
from datetime import datetime, timezone
from functools import cache
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from . import config_store as store
from .operator_auth import require_operator
from .strategy_studio import SignalScanIn, _scan_inputs, evaluate_scan_pairs, resolve_scan_scope, scan_context, scan_digest, score_scan_inputs

router = APIRouter(prefix='/api/trading/studio/scan-runs')
log = logging.getLogger(__name__)

DISPOSITION = """COALESCE(detail->>'disposition', CASE
    WHEN status <> 'WAIT' THEN status
    WHEN detail ? 'blocked' OR detail->>'reason' ~ '^(Strategy has no approved version|No mapped market-data source|Insufficient closed bars|Latest closed bar is outside|Not applicable)' THEN 'BLOCKED'
    ELSE 'NO_TRIGGER' END)"""


@cache
def evaluator_revision():
    root = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    modules = [
        'strategy_studio.py', 'strategy_scan_runs.py', 'strategy_registry.py', 'strategy_workflow.py',
        'trading/algorithms.py', 'trading/common.py', 'trading/signals.py', 'trading/signal_library.py',
        'md/bars.py', 'md/markets.py',
    ]
    files = [root / module for module in modules]
    for directory in ('calc', 'intel'):
        files.extend((root / directory).rglob('*.py'))
    for file in sorted(files):
        digest.update(str(file.relative_to(root)).encode())
        digest.update(file.read_bytes())
    return digest.hexdigest()


class ScanRunIn(BaseModel):
    mode: Literal['instrument', 'strategy']
    request: SignalScanIn
    name: str | None = Field(None, max_length=80)


class ScanProfileIn(ScanRunIn):
    name: str = Field(min_length=1, max_length=80)
    all_instruments: bool = False
    all_strategies: bool = False


@router.get('/profiles')
def profiles(operator: str = Depends(require_operator)):
    with store.transaction('read') as db:
        return {'items': db.execute('SELECT name, mode, request, all_instruments, all_strategies '
                                    'FROM studio_scan_profiles WHERE operator=%s ORDER BY name', (operator,)).fetchall()}


@router.put('/profiles')
def save_profile(payload: ScanProfileIn, operator: str = Depends(require_operator)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, 'Enter a profile name.')
    with store.transaction() as db:
        db.execute("""
            INSERT INTO studio_scan_profiles (operator, name, mode, request, all_instruments, all_strategies)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (operator, name) DO UPDATE SET mode=EXCLUDED.mode, request=EXCLUDED.request,
                all_instruments=EXCLUDED.all_instruments, all_strategies=EXCLUDED.all_strategies
        """, (operator, name, payload.mode, _json(payload.request.model_dump(mode='json')),
              payload.all_instruments, payload.all_strategies))
    return {'name': name}


def _json(value):
    return Jsonb(value, dumps=lambda value: json.dumps(value, default=str))


def _run(db, run_id, operator):
    row = db.execute('SELECT * FROM studio_scan_runs WHERE id=%s AND operator=%s', (run_id, operator)).fetchone()
    if row is None:
        raise HTTPException(404, 'Scan run not found.')
    return row


def _public(row):
    return {
        **{key: row[key] for key in ('id', 'mode', 'status', 'created_at', 'updated_at', 'failure', 'name')},
        'total': len((row['request'] or {}).get('pairs') or []) or len(row['instruments']) * len(row['strategies']),
        'pinned': bool((row['request'] or {}).get('pairs')),
        'instruments': [i['symbol'] for i in row['instruments']],
        'strategies': [s['code'] for s in row['strategies']],
        'request': row['request'],
        'retrying': row['retry_errors'],
        'processed_instruments': row['next_instrument'],
        'manifest': ({k: row['manifest'][k] for k in ('schema', 'digest', 'as_of', 'evaluator_revision')}
                     if row.get('manifest') else None),
        'retry_supported': not row.get('manifest') or row['manifest']['evaluator_revision'] == evaluator_revision(),
    }


def create_scan_run(db, operator, mode, request, instruments, strategies, name, *, source_account_ids=None):
    """One repeatable market-data snapshot, committed with the already-resolved scan scope."""
    run_id = uuid4()
    as_of = datetime.now(timezone.utc)
    request_data = request.model_dump(mode='json')
    account_scope = None if source_account_ids is None else sorted(source_account_ids)
    manifest = {
        'schema': 1, 'as_of': as_of, 'evaluator_revision': evaluator_revision(),
        'request': request_data, 'mode': mode, 'name': name,
        'source_policy': 'Latest usable closed series, then active plan and primary feed order',
        'calendar_policy': 'Session-aware bar close and freshness with known exchange holidays',
        'source_account_scope': account_scope,
        'instruments': instruments, 'strategies': strategies, 'input_revisions': {},
    }
    db.execute("""
        INSERT INTO studio_scan_runs (id, operator, mode, request, instruments, strategies, name, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
    """, (run_id, operator, mode, _json(request_data), _json(instruments), _json(strategies), name, as_of))
    with store.transaction('read') as source:
        source.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        context = scan_context(source, as_of)
        for instrument in instruments:
            snapshot = _scan_inputs(source, [instrument], strategies, request, as_of, context, source_account_ids=account_scope)
            symbol = instrument['symbol']
            manifest['input_revisions'][symbol] = scan_digest(snapshot)
            db.execute('INSERT INTO studio_scan_inputs (run_id, instrument, snapshot) VALUES (%s,%s,%s)',
                       (run_id, symbol, _json(snapshot)))
    manifest.update(context)
    manifest['digest'] = scan_digest(manifest)
    return db.execute('UPDATE studio_scan_runs SET manifest=%s WHERE id=%s RETURNING *',
                      (_json(manifest), run_id)).fetchone()


@router.post('', status_code=202)
def enqueue(payload: ScanRunIn, operator: str = Depends(require_operator)):
    with store.transaction() as db:
        instruments, strategies = resolve_scan_scope(db, payload.request)
        if not instruments or not strategies:
            raise HTTPException(422, 'The scan requires active instruments and strategies.')
        row = create_scan_run(db, operator, payload.mode, payload.request, instruments, strategies,
                              (payload.name or '').strip() or None)
    return _public(row)


@router.get('')
def history(offset: int = Query(0, ge=0), operator: str = Depends(require_operator)):
    with store.transaction('read') as db:
        rows = db.execute("""
            SELECT id, name, mode, status, created_at, jsonb_array_length(instruments) AS instruments,
                   jsonb_array_length(strategies) AS strategies
            FROM studio_scan_runs WHERE operator=%s ORDER BY created_at DESC, id LIMIT 21 OFFSET %s
        """, (operator, offset)).fetchall()
    return {'items': rows[:20], 'has_more': len(rows) > 20}


@router.get('/{run_id}')
def read_run(run_id: UUID, operator: str = Depends(require_operator)):
    with store.transaction('read') as db:
        row = _run(db, run_id, operator)
        column = 'instrument' if row['mode'] == 'instrument' else 'strategy'
        best = "max(strength) FILTER (WHERE status='SIGNAL') OVER (PARTITION BY strategy)" if column == 'strategy' else 'NULL::numeric'
        checked = db.execute(f"""
            WITH ranked AS (
                SELECT {column} AS scope, instrument, strategy, status, strength,
                       {best} AS best, {DISPOSITION} AS disposition
                FROM studio_scan_results WHERE run_id=%s
            )
            SELECT scope, count(*) AS checked, count(*) FILTER (WHERE status='SIGNAL') AS signals,
                   count(*) FILTER (WHERE status='ERROR') AS errors, max(best) AS strength,
                   count(*) FILTER (WHERE disposition='BLOCKED') AS blocked,
                   count(*) FILTER (WHERE disposition='NO_TRIGGER') AS no_trigger,
                   array_agg(instrument ORDER BY instrument) FILTER (WHERE status='SIGNAL' AND strength=best) AS strongest,
                   array_agg(strategy ORDER BY strategy) FILTER (WHERE status='SIGNAL' AND %s) AS signal_strategies
            FROM ranked GROUP BY scope ORDER BY scope
        """, (run_id, column == 'instrument')).fetchall()
    public = _public(row)
    checked_by_scope = {item['scope']: item for item in checked}
    pairs = (row['request'] or {}).get('pairs')
    if pairs:
        key = 'instrument_symbol' if column == 'instrument' else 'strategy_code'
        requested = Counter(pair[key] for pair in pairs)
    else:
        groups, opposite = ('instruments', 'strategies') if column == 'instrument' else ('strategies', 'instruments')
        requested = {group: len(public[opposite]) for group in public[groups]}
    keys = ('checked', 'signals', 'errors', 'blocked', 'no_trigger')
    summary = []
    for scope, count in sorted(requested.items()):
        item = checked_by_scope.get(scope) or {'scope': scope, **dict.fromkeys(keys, 0)}
        summary.append({**item, 'requested': count, 'unchecked': count - item['checked']})
    totals = {k: sum(int(x[k] or 0) for x in summary) for k in (*keys, 'requested', 'unchecked')}
    return {**public, 'summary': summary, 'totals': totals}


@router.get('/{run_id}/manifest')
def read_manifest(run_id: UUID, operator: str = Depends(require_operator)):
    with store.transaction('read') as db:
        row = _run(db, run_id, operator)
    if not row.get('manifest'):
        raise HTTPException(404, 'This scan predates frozen input manifests.')
    return row['manifest']


@router.get('/{run_id}/results')
def results(run_id: UUID, group: str = '', status: Literal['SIGNAL', 'WAIT', 'ERROR'] | None = None,
            offset: int = Query(0, ge=0), operator: str = Depends(require_operator),
            disposition: Literal['SIGNAL', 'BLOCKED', 'NO_TRIGGER', 'ERROR'] | None = None):
    with store.transaction('read') as db:
        row = _run(db, run_id, operator)
        column = 'instrument' if row['mode'] == 'instrument' else 'strategy'
        items = db.execute(f"""
            SELECT r.detail, {DISPOSITION} AS disposition,
                   (SELECT count(*) FROM studio_scan_attempts a
                    WHERE a.run_id=r.run_id AND a.instrument=r.instrument AND a.strategy=r.strategy) AS prior_attempts
            FROM studio_scan_results r WHERE r.run_id=%s
                AND (%s='' OR {column}=%s) AND (%s::text IS NULL OR status=%s)
                AND (%s::text IS NULL OR ({DISPOSITION})=%s)
            ORDER BY CASE status WHEN 'SIGNAL' THEN 0 WHEN 'WAIT' THEN 1 ELSE 2 END,
                     strategy, strength DESC NULLS LAST, instrument LIMIT 51 OFFSET %s
        """, (run_id, group, group, status, status, disposition, disposition, offset)).fetchall()
    return {'items': [{**item['detail'], 'disposition': item['disposition'], 'prior_attempts': item['prior_attempts'],
                       'result_fingerprint': result_fingerprint(item['detail'])} for item in items[:50]],
            'has_more': len(items) > 50}


def result_fingerprint(detail: dict) -> str:
    return hashlib.sha256(json.dumps(detail, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


@router.post('/{run_id}/cancel')
def cancel(run_id: UUID, operator: str = Depends(require_operator)):
    with store.transaction() as db:
        result = db.execute("""
            UPDATE studio_scan_runs SET status='CANCELLED', updated_at=now()
            WHERE id=%s AND operator=%s AND status IN ('QUEUED','RUNNING') RETURNING *
        """, (run_id, operator)).fetchone()
        return _public(result or _run(db, run_id, operator))


@router.post('/{run_id}/retry')
def retry(run_id: UUID, operator: str = Depends(require_operator)):
    with store.transaction() as db:
        return _public(retry_scan_run(db, run_id, operator))


def retry_scan_run(db, run_id, operator):
    row = _run(db, run_id, operator)
    if not _public(row)['retry_supported']:
        raise HTTPException(409, 'The scan evaluator has changed. Start a new run to evaluate current inputs.')
    row = db.execute("""
        UPDATE studio_scan_runs r SET status='QUEUED', updated_at=now(), failure=NULL,
            next_instrument=CASE WHEN r.status='COMPLETED' THEN 0 ELSE r.next_instrument END,
            retry_errors=CASE WHEN r.status='COMPLETED' THEN true ELSE r.retry_errors END
        WHERE r.id=%s AND r.operator=%s AND (r.status IN ('FAILED','CANCELLED')
            OR (r.status='COMPLETED' AND EXISTS (
                SELECT 1 FROM studio_scan_results WHERE run_id=r.id AND status='ERROR')))
        RETURNING *
    """, (run_id, operator)).fetchone()
    if row is None:
        raise HTTPException(409, 'This scan has no unfinished or failed checks to retry.')
    return row


def step():
    """The row lock protects cursor and results together, including across worker restarts."""
    claimed = None
    try:
        with store.transaction() as db:
            row = db.execute("""
                SELECT * FROM studio_scan_runs WHERE status IN ('QUEUED','RUNNING')
                ORDER BY updated_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
            """).fetchone()
            if row is None:
                return False
            claimed = (row['id'], row['updated_at'])
            manifest = row.get('manifest')
            if manifest and manifest['evaluator_revision'] != evaluator_revision():
                db.execute("UPDATE studio_scan_runs SET status='FAILED', failure=%s, updated_at=now() WHERE id=%s",
                           ('The scan evaluator has changed. Start a new run to evaluate current inputs.', row['id']))
                return True
            if manifest and scan_digest({k: v for k, v in manifest.items() if k != 'digest'}) != manifest['digest']:
                raise ValueError('Frozen scan manifest changed')
            scope = manifest or row
            index = row['next_instrument']
            instrument = scope['instruments'][index]
            strategies = scope['strategies']
            if row['retry_errors']:
                failed = db.execute("""
                    SELECT strategy FROM studio_scan_results
                    WHERE run_id=%s AND instrument=%s AND status='ERROR'
                """, (row['id'], instrument['symbol'])).fetchall()
                codes = {item['strategy'] for item in failed}
                strategies = [strategy for strategy in strategies if strategy['code'] in codes]
            if strategies:
                payload = SignalScanIn.model_validate(scope['request'])
                if manifest:
                    frozen = db.execute('SELECT snapshot FROM studio_scan_inputs WHERE run_id=%s AND instrument=%s',
                                        (row['id'], instrument['symbol'])).fetchone()['snapshot']
                    if scan_digest(frozen) != manifest['input_revisions'][instrument['symbol']]:
                        raise ValueError('Frozen scan inputs changed')
                    items = score_scan_inputs(instrument, strategies, payload, row['created_at'], frozen, manifest)
                else:
                    items = evaluate_scan_pairs(db, [instrument], strategies, payload, row['created_at'])
                if row['retry_errors']:
                    db.execute("""
                        INSERT INTO studio_scan_attempts (run_id, instrument, strategy, detail)
                        SELECT run_id, instrument, strategy, detail FROM studio_scan_results
                        WHERE run_id=%s AND instrument=%s AND status='ERROR'
                    """, (row['id'], instrument['symbol']))
                with db.cursor() as cursor:
                    cursor.executemany("""
                        INSERT INTO studio_scan_results (run_id, instrument, strategy, status, strength, detail)
                        VALUES (%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (run_id, instrument, strategy) DO UPDATE
                        SET status=EXCLUDED.status, strength=EXCLUDED.strength, detail=EXCLUDED.detail
                    """, [(row['id'], item['instrument_symbol'], item['strategy_code'], item['status'],
                           item.get('strength'), _json(item)) for item in items])
            done = index + 1 == len(scope['instruments'])
            db.execute("""
                UPDATE studio_scan_runs SET next_instrument=%s, status=%s, updated_at=now() WHERE id=%s
            """, (index + 1, 'COMPLETED' if done else 'RUNNING', row['id']))
        return True
    except Exception:
        if claimed is None:
            raise
        log.exception('Scan run failed for %s', claimed[0])
        with store.transaction() as db:
            db.execute("""
                UPDATE studio_scan_runs SET status='FAILED', failure=%s, updated_at=now()
                WHERE id=%s AND updated_at=%s AND status IN ('QUEUED','RUNNING')
            """, ('Evaluation stopped. Retry to continue from the last saved instrument.', *claimed))
            try:   # 0.76.0: a failed run is an alert that opens the run (and its saved cursor) by id
                from . import alerts
                with db.transaction():
                    alerts.enqueue(db, 'TRADING', 'WARNING', 'Scan run stopped', f'Run {claimed[0]} stopped at a saved instrument; retry continues from there.',
                                   {'run_id': claimed[0]})
            except Exception:  # noqa: BLE001 - an alert must never stop the queue
                log.debug('scan failure alert skipped', exc_info=True)
        return True


async def run_forever():
    while True:
        try:
            worked = await asyncio.to_thread(step)
        except Exception:
            log.exception('Could not poll the Studio scan queue')
            await asyncio.sleep(15)
        else:
            await asyncio.sleep(0.05 if worked else 2)
