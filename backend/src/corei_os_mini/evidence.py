"""Evidence register (Phase 0 of the solution blueprint, release 1.5.0): what each claim of readiness rests on.

Why it exists: an institutional platform is ready only on recorded evidence — a test run, a failure drill, a DEMO run,
a review — not on someone saying so. Each record states the claim, the gap IDs it covers (docs/GAP_REGISTER.md), what
kind of proof it is, the environment, where the proof is (link, file, run), the commit it applies to, when it was
observed and until when it counts.
Purpose: record evidence (Risk approver or Administrator), withdraw a mistaken record (a new row pointing at it),
list records with their status (CURRENT, EXPIRED, WITHDRAWN), and summarise per gap ID how much current evidence
exists — the input for readiness that is computed rather than asserted.
Must never: edit or delete a record (the table is insert-only at the database), count an expired or withdrawn record
as current, or store a secret (artifacts are references, not contents).
Dependencies: config_store (transactions, audit), operator_auth (roles). Consumers: the workstation's Evidence
screen; trading.readiness (release sign-offs read from SIGNOFF-* records, 1.6.0).
Architectural position: governance, beside approvals and the audit log.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import config_store as store
from .operator_auth import Principal, require_operator, require_role

router = APIRouter(prefix='/api/governance', tags=['governance'])
_record = require_role('RISK_APPROVER', 'ADMIN')
# Gap IDs (C-05, PS-4, MW-42) and sign-off IDs (SIGNOFF-SANDBOX, SIGNOFF-OPERATIONS).
GapId = Annotated[str, StringConstraints(pattern=r'^[A-Z][A-Z0-9]{0,11}(-[A-Z0-9]{1,12}){1,3}$')]


class EvidenceIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    claim: str = Field(min_length=5, max_length=500)
    gap_ids: list[GapId] = Field(default_factory=list, max_length=20)
    kind: Literal['TEST', 'DRILL', 'DEMO_RUN', 'LIVE_RUN', 'REVIEW', 'SCREENSHOT', 'DOCUMENT']
    environment: Literal['NONE', 'PAPER', 'DEMO', 'LIVE'] = 'NONE'
    artifact: str = Field(default='', max_length=1000)
    commit_sha: str = Field(default='', pattern=r'^([0-9a-f]{7,40})?$')
    observed_on: date
    valid_until: date | None = None
    note: str = Field(default='', max_length=1000)


class WithdrawIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=1000)


_SELECT = """SELECT e.*, CASE WHEN e.withdraws IS NOT NULL THEN 'WITHDRAWAL'
                         WHEN EXISTS (SELECT 1 FROM gov_evidence w WHERE w.withdraws = e.id) THEN 'WITHDRAWN'
                         WHEN e.valid_until IS NOT NULL AND e.valid_until < current_date THEN 'EXPIRED'
                         ELSE 'CURRENT' END AS status
             FROM gov_evidence e"""


def _row(db, evidence_id) -> dict | None:
    row = db.execute(_SELECT + ' WHERE e.id=%s', (str(evidence_id),)).fetchone()
    return _plain(row) if row else None


def _plain(row: dict) -> dict:
    out = store.clean(dict(row))
    for k in ('observed_on', 'valid_until', 'recorded_at'):
        if out.get(k) is not None:
            out[k] = out[k].isoformat()
    if out.get('withdraws') is not None:
        out['withdraws'] = str(out['withdraws'])
    return out


@router.post('/evidence', status_code=201)
def record(payload: EvidenceIn, response: Response, user: Principal = Depends(_record)):
    response.headers['Cache-Control'] = 'no-store'
    if payload.valid_until is not None and payload.valid_until < payload.observed_on:
        raise HTTPException(422, 'Valid until cannot be before the day it was observed.')
    with store.transaction('write') as db:
        eid = uuid4()
        db.execute('INSERT INTO gov_evidence(id, claim, gap_ids, kind, environment, artifact, commit_sha, observed_on, valid_until, verified_by, note) '
                   'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                   (eid, payload.claim, sorted(set(payload.gap_ids)), payload.kind, payload.environment, payload.artifact, payload.commit_sha,
                    payload.observed_on, payload.valid_until, user.username, payload.note))
        row = _row(db, eid)
        store.audit(db, user.username, 'RECORD_EVIDENCE', 'evidence', eid, None, row, payload.claim)
    return row


@router.post('/evidence/{evidence_id}/withdraw', status_code=201)
def withdraw(evidence_id: UUID, payload: WithdrawIn, response: Response, user: Principal = Depends(_record)):
    """A mistaken record is withdrawn by a new row; the original stays readable, marked WITHDRAWN."""
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('write') as db:
        db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (f'evidence:{evidence_id}',))
        target = _row(db, evidence_id)
        if not target:
            raise HTTPException(404, 'Evidence not found.')
        if target['status'] in ('WITHDRAWN', 'WITHDRAWAL'):
            raise HTTPException(409, 'This record is already withdrawn (or is itself a withdrawal).')
        wid = uuid4()
        db.execute('INSERT INTO gov_evidence(id, claim, gap_ids, kind, environment, observed_on, verified_by, withdraws, note) '
                   "VALUES (%s,%s,%s,'DOCUMENT','NONE',current_date,%s,%s,%s)",
                   (wid, f"Withdrawal of: {target['claim']}"[:500], target['gap_ids'], user.username, str(evidence_id), payload.reason))
        row = _row(db, wid)
        store.audit(db, user.username, 'WITHDRAW_EVIDENCE', 'evidence', evidence_id, target, row, payload.reason)
    return row


@router.get('/evidence')
def listing(response: Response, gap: str | None = Query(None, max_length=20), limit: int = Query(500, ge=1, le=5000),
            _: str = Depends(require_operator)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        rows = db.execute(_SELECT + ' WHERE (%s::text IS NULL OR %s = ANY(e.gap_ids)) ORDER BY e.recorded_at DESC LIMIT %s',
                          (gap, gap, limit)).fetchall()
    return {'items': [_plain(r) for r in rows]}


@router.get('/evidence/summary')
def summary(response: Response, _: str = Depends(require_operator)):
    """Per gap ID: current, expired and withdrawn records, and the latest observation — readiness reads this."""
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        rows = db.execute(f"""SELECT g AS gap_id, count(*) FILTER (WHERE status='CURRENT') AS current,
                                     count(*) FILTER (WHERE status='EXPIRED') AS expired,
                                     count(*) FILTER (WHERE status='WITHDRAWN') AS withdrawn,
                                     max(observed_on) FILTER (WHERE status='CURRENT') AS latest
                              FROM ({_SELECT}) x, unnest(x.gap_ids) AS g
                              WHERE status <> 'WITHDRAWAL' GROUP BY g ORDER BY g""").fetchall()
    return {'items': [{**dict(r), 'latest': r['latest'].isoformat() if r['latest'] else None} for r in rows]}


def signoff(db, code: str) -> dict:
    """A release sign-off (SIGNOFF-<code>) from the register: VERIFIED by a current REVIEW record, EXPIRED when the
    latest review has run out, otherwise UNVERIFIED. Other kinds of proof (a test run, a drill) are not a sign-off."""
    rows = db.execute(_SELECT + " WHERE %s = ANY(e.gap_ids) AND e.kind='REVIEW' AND e.withdraws IS NULL ORDER BY e.observed_on DESC, e.recorded_at DESC",
                      (f'SIGNOFF-{code}',)).fetchall()
    current = [_plain(r) for r in rows if r['status'] == 'CURRENT']
    if current:
        state = 'VERIFIED'
    elif any(r['status'] == 'EXPIRED' for r in rows):
        state = 'EXPIRED'
    else:
        state = 'UNVERIFIED'
    keep = ('id', 'claim', 'verified_by', 'observed_on', 'valid_until', 'environment', 'artifact')
    return {'state': state, 'evidence': [{k: r[k] for k in keep} for r in current]}
