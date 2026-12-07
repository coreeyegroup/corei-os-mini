"""Risk cases (1.28.0, R20): every breach, halt or operational problem becomes a case with an owner, a cause and lessons.

Why it exists: an alert is forgotten; a case is closed. Institutional desks review every breach (what happened, why,
what changes); retail users learn from a short note. Cases tie the events, actions and decisions of one incident.
Purpose: open_case (in the caller's transaction, one open case per source key), listing, update (acknowledge, note,
assign, close with a cause and lessons — closing needs both), detail with linked events and actions.
Must never: close without a cause and a lesson; delete a case; change a case without an audit row.
Dependencies: config_store. Consumers: riskintel.playbooks, riskintel.monitor, trading_api (Risk › Cases).
Architectural position: Stage 5, risk governance.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store


class CaseUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['ACKNOWLEDGE', 'NOTE', 'ASSIGN', 'CLOSE', 'REOPEN']
    note: str = Field(default='', max_length=2000)
    owner: str | None = Field(default=None, max_length=80)
    cause: Literal['MARKET_MOVE', 'SIZING', 'MODEL', 'OPERATIONAL', 'BEHAVIOUR', 'LIMIT_SETTING', 'OTHER'] | None = None
    lessons: str | None = Field(default=None, max_length=4000)
    due_at: datetime | None = None
    reason: str = Field(min_length=5, max_length=500)


def open_case(db, actor: str, *, title: str, severity: str, scope: str | None, target_id, source: dict) -> dict:
    key = (source or {}).get('trigger_key')
    if key:
        same = db.execute("SELECT * FROM risk_cases WHERE status <> 'CLOSED' AND notes @> %s LIMIT 1",
                          (Jsonb([{'trigger_key': key}]),)).fetchone()
        if same:
            return store.clean(same)
    note = {'at': datetime.now(timezone.utc).isoformat(), 'by': actor, 'text': 'Opened automatically', **({'trigger_key': key} if key else {}),
            'context': (source or {}).get('context')}
    row = db.execute('INSERT INTO risk_cases(id, severity, scope, target_id, title, notes) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *',
                     (uuid4(), severity, scope, str(target_id) if target_id else None, title, Jsonb([note]))).fetchone()
    store.audit(db, actor, 'OPEN_RISK_CASE', 'risk_case', row['id'], None, dict(row), title[:480] if len(title) >= 5 else 'Risk case opened')
    return store.clean(row)


def listing(db, status: str | None = None, limit: int = 300) -> list[dict]:
    if status:
        rows = db.execute('SELECT * FROM risk_cases WHERE status=%s ORDER BY opened_at DESC LIMIT %s', (status, limit)).fetchall()
    else:
        rows = db.execute("SELECT * FROM risk_cases ORDER BY (status='CLOSED'), opened_at DESC LIMIT %s", (limit,)).fetchall()
    return [store.clean(r) for r in rows]


def detail(db, case_id: UUID) -> dict:
    row = db.execute('SELECT * FROM risk_cases WHERE id=%s', (str(case_id),)).fetchone()
    if not row:
        raise HTTPException(404, 'Case not found.')
    keys = [n.get('trigger_key') for n in row['notes'] or [] if n.get('trigger_key')]
    actions = db.execute('SELECT * FROM risk_actions WHERE trigger_key = ANY(%s) ORDER BY at', (keys,)).fetchall() if keys else []
    events = db.execute('SELECT * FROM risk_events WHERE (scope IS NOT DISTINCT FROM %s AND target_id IS NOT DISTINCT FROM %s) '
                        "AND at BETWEEN %s - interval '1 hour' AND COALESCE(%s, now()) ORDER BY at DESC LIMIT 200",
                        (row['scope'], row['target_id'], row['opened_at'], row['closed_at'])).fetchall()
    return {**store.clean(row), 'actions': [store.clean(a) for a in actions], 'events': [store.clean(e) for e in events]}


def update(actor: str, case_id: UUID, data: CaseUpdate) -> dict:
    with store.transaction('write') as db:
        before = db.execute('SELECT * FROM risk_cases WHERE id=%s FOR UPDATE', (str(case_id),)).fetchone()
        if not before:
            raise HTTPException(404, 'Case not found.')
        notes = list(before['notes'] or [])
        stamp = {'at': datetime.now(timezone.utc).isoformat(), 'by': actor}
        sets: dict = {}
        if data.action == 'ACKNOWLEDGE':
            if before['status'] != 'OPEN':
                raise HTTPException(409, 'Only an open case is acknowledged.')
            sets |= {'status': 'ACKNOWLEDGED', 'owner': before['owner'] or actor}
        elif data.action == 'ASSIGN':
            if not data.owner:
                raise HTTPException(422, 'Name the owner.')
            sets |= {'owner': data.owner, 'due_at': data.due_at}
        elif data.action == 'CLOSE':
            if before['status'] == 'CLOSED':
                raise HTTPException(409, 'The case is already closed.')
            if not data.cause or not (data.lessons or '').strip():
                raise HTTPException(422, 'Closing a case needs a cause and the lesson learned.')
            sets |= {'status': 'CLOSED', 'cause': data.cause, 'lessons': data.lessons, 'closed_at': datetime.now(timezone.utc), 'closed_by': actor}
        elif data.action == 'REOPEN':
            if before['status'] != 'CLOSED':
                raise HTTPException(409, 'Only a closed case is reopened.')
            sets |= {'status': 'OPEN', 'closed_at': None, 'closed_by': None}
        notes.append({**stamp, 'action': data.action, 'text': data.note or data.reason})
        sets['notes'] = Jsonb(notes)
        cols = ', '.join(f'{k}=%s' for k in sets)
        row = db.execute(f'UPDATE risk_cases SET {cols}, version=version+1 WHERE id=%s RETURNING *', [*sets.values(), str(case_id)]).fetchone()
        store.audit(db, actor, f'{data.action}_RISK_CASE', 'risk_case', case_id, dict(before), dict(row), data.reason)
        return store.clean(row)
