"""Strategy lifecycle: archive, restore and permanent delete (1.37.0, DEC-189).

Why it exists: strategies made for a test or by mistake stayed in every list for ever; a strategy could only be ACTIVE or
RETIRED, and nothing could be removed.
Purpose:
  * lifecycle(id)  — what may be done with a strategy now and why not (the screens show the reason, never a dead button).
  * archive        — hide it from lists and make it read-only; reason required; refused while a run is active, paused
                     or proposed. Restorable.
  * restore        — back to the status it had (ACTIVE or RETIRED); reason required.
  * delete         — permanent, only for a strategy that never traded: no deployment of any kind, no approved version,
                     no recorded signal, no options-structure run. Needs the Admin role, the password re-entered, a reason
                     and the code typed again. Leaves an insert-only tombstone with its version and research-trial counts;
                     backtests and optimisations stay (they are the trial ledger the overfitting check counts).
  * delete_draft_version — a draft version nobody ran.
Must never: delete anything that traded on paper, demo or live; change an archived strategy; hide how many research trials
  were made; delete case events of any other strategy; skip the audit row (written in the same transaction).
Dependencies: config_store (transaction, audit, clean), operator_auth. Consumers: the Studio header and Strategies & evidence.
Architectural position: configuration API next to strategy_registry (which keeps create, edit, versions and deployments).
"""
from __future__ import annotations

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import config_store as store
from .operator_auth import Principal, current_user, require_reauth, require_role

router = APIRouter(prefix='/api/config', tags=['strategies'])
_ops = require_role('TRADING_OPS')
_admin = require_role('ADMIN')
OPEN_RUNS = ('ACTIVE', 'PAUSED', 'PROPOSED')


class _In(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: int = Field(ge=1)
    reason: str = Field(min_length=5, max_length=500)


class DeleteIn(_In):
    confirm_code: str = Field(min_length=2, max_length=32)


def _strategy(db, strategy_id, lock: bool = False) -> dict:
    row = db.execute('SELECT * FROM cfg_strategies WHERE id=%s' + (' FOR UPDATE' if lock else ''), (str(strategy_id),)).fetchone()
    if not row:
        raise HTTPException(404, 'Strategy not found.')
    return dict(row)


def facts(db, strategy_id) -> dict:
    """Counts that decide what may be done (one place, so the screen and the action never disagree)."""
    sid = str(strategy_id)
    r = db.execute("""SELECT
        (SELECT count(*) FROM cfg_strategy_versions WHERE strategy_id=%(s)s) AS versions,
        (SELECT count(*) FROM cfg_strategy_versions WHERE strategy_id=%(s)s AND (state <> 'DRAFT' OR approved_at IS NOT NULL)) AS approved,
        (SELECT count(*) FROM cfg_deployments WHERE strategy_id=%(s)s) AS deployments,
        (SELECT count(*) FROM cfg_deployments WHERE strategy_id=%(s)s AND status = ANY(%(open)s)) AS open_runs,
        (SELECT count(*) FROM tr_signals WHERE strategy_id=%(s)s) AS signals,
        (SELECT count(*) FROM si_structure_runs r JOIN cfg_strategy_versions v ON v.id = r.strategy_version_id
          WHERE v.strategy_id=%(s)s) AS structure_runs,
        (SELECT count(*) FROM tr_backtests b JOIN cfg_strategy_versions v ON v.id = b.strategy_version_id
          WHERE v.strategy_id=%(s)s) AS backtests,
        (SELECT count(*) FILTER (WHERE trial) FROM studio_research_jobs WHERE strategy_id=%(s)s) AS research_trials""",
                   {'s': sid, 'open': list(OPEN_RUNS)}).fetchone()
    return {k: int(v or 0) for k, v in dict(r).items()}


def _why_not_delete(f: dict) -> list[str]:
    why = []
    if f['deployments']:
        why.append(f"it has {f['deployments']} run(s) or deployment(s) — paper, demo or live records are kept")
    if f['approved']:
        why.append(f"{f['approved']} version(s) were approved")
    if f['signals']:
        why.append(f"{f['signals']} signal(s) were recorded")
    if f['structure_runs']:
        why.append(f"{f['structure_runs']} options-structure run(s) exist")
    return why


def lifecycle(db, strategy_id, user: Principal | None = None) -> dict:
    s = _strategy(db, strategy_id)
    f = facts(db, strategy_id)
    archived = s['status'] == 'ARCHIVED'
    no_delete = _why_not_delete(f)
    is_admin = bool(user and user.may('org.admin', 'ADMIN'))
    return {
        'strategy_id': str(s['id']), 'code': s['code'], 'name': s['name'], 'status': s['status'], 'version': s['version'],
        'description': s.get('description') or '', 'applies_to': s.get('applies_to'),
        'archived_at': s.get('archived_at'), 'archived_by': s.get('archived_by'), 'archive_reason': s.get('archive_reason') or '',
        'facts': f,
        'can_edit': not archived,
        'can_archive': not archived and not f['open_runs'],
        'archive_blocked': None if archived or not f['open_runs'] else f"{f['open_runs']} run(s) are active, paused or proposed — end them first",
        'can_restore': archived,
        'can_delete': not no_delete and is_admin,
        'delete_blocked': ('; '.join(no_delete) + ' — archive it instead') if no_delete else (None if is_admin else 'only an Admin may delete permanently'),
    }


@router.get('/strategies/{strategy_id}/lifecycle')
def get_lifecycle(strategy_id: UUID, response: Response, user: Principal = Depends(current_user)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        return store.clean(lifecycle(db, strategy_id, user))


@router.post('/strategies/{strategy_id}/archive')
def archive(strategy_id: UUID, payload: dict, user: Principal = Depends(_ops)):
    data = _parse(_In, payload)
    with store.transaction('update') as db:
        before = _strategy(db, strategy_id, lock=True)
        _check_version(before, data.version, 'strategy')
        if before['status'] == 'ARCHIVED':
            raise HTTPException(422, 'This strategy is already archived.')
        f = facts(db, strategy_id)
        if f['open_runs']:
            raise HTTPException(422, f"{f['open_runs']} run(s) of this strategy are active, paused or proposed. End them before archiving.")
        after = db.execute("""UPDATE cfg_strategies SET archived_from=status, status='ARCHIVED', archived_at=now(), archived_by=%s,
                              archive_reason=%s, version=version+1, updated_at=now() WHERE id=%s RETURNING *""",
                           (user.username, data.reason.strip(), str(strategy_id))).fetchone()
        store.audit(db, user.username, 'ARCHIVE', 'strategy', strategy_id, before, after, data.reason.strip())
        return store.clean(lifecycle(db, strategy_id, user))


@router.post('/strategies/{strategy_id}/restore')
def restore(strategy_id: UUID, payload: dict, user: Principal = Depends(_ops)):
    data = _parse(_In, payload)
    with store.transaction('update') as db:
        before = _strategy(db, strategy_id, lock=True)
        _check_version(before, data.version, 'strategy')
        if before['status'] != 'ARCHIVED':
            raise HTTPException(422, 'Only an archived strategy can be restored.')
        after = db.execute("""UPDATE cfg_strategies SET status=COALESCE(archived_from, 'ACTIVE'), archived_from=NULL, archived_at=NULL,
                              archived_by=NULL, archive_reason='', version=version+1, updated_at=now() WHERE id=%s RETURNING *""",
                           (str(strategy_id),)).fetchone()
        store.audit(db, user.username, 'RESTORE', 'strategy', strategy_id, before, after, data.reason.strip())
        return store.clean(lifecycle(db, strategy_id, user))


@router.delete('/strategies/{strategy_id}')
def delete(strategy_id: UUID, payload: dict, user: Principal = Depends(_admin), _reauth: Principal = Depends(require_reauth)):
    data = _parse(DeleteIn, payload)
    with store.transaction('delete') as db:
        before = _strategy(db, strategy_id, lock=True)
        _check_version(before, data.version, 'strategy')
        if data.confirm_code.strip().upper() != before['code']:
            raise HTTPException(422, f"Type the strategy code {before['code']} exactly to confirm.")
        f = facts(db, strategy_id)
        no = _why_not_delete(f)
        if no:
            raise HTTPException(422, 'This strategy cannot be deleted: ' + '; '.join(no) + '. Archive it instead.')
        versions = [str(r['id']) for r in db.execute('SELECT id FROM cfg_strategy_versions WHERE strategy_id=%s FOR UPDATE',
                                                     (str(strategy_id),)).fetchall()]
        tomb = db.execute("""INSERT INTO cfg_strategy_tombstones(id, strategy_id, code, name, versions, trials, backtests, reason, detail, deleted_by)
                             VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                          (uuid4(), str(strategy_id), before['code'], before['name'], f['versions'],
                           f['research_trials'] + f['backtests'], f['backtests'], data.reason.strip(),
                           Jsonb({'version_ids': versions, 'facts': f, 'status': before['status']}), user.username)).fetchone()
        # Only this strategy's own case events may go (migration 110); everything else linked cascades or is kept.
        db.execute("SELECT set_config('corei.purge_strategy', %s, true)", (str(strategy_id),))
        db.execute('DELETE FROM si_case_events WHERE strategy_id=%s', (str(strategy_id),))
        db.execute("SELECT set_config('corei.purge_strategy', '', true)")
        db.execute('DELETE FROM si_cases WHERE strategy_id=%s', (str(strategy_id),))
        db.execute('DELETE FROM si_live_metrics WHERE strategy_id=%s', (str(strategy_id),))
        for lim in db.execute("DELETE FROM risk_limits WHERE scope='STRATEGY' AND target_id=%s RETURNING *", (str(strategy_id),)).fetchall():
            store.audit(db, user.username, 'DELETE', 'risk limit', lim['id'], lim, None, 'its strategy was deleted: ' + data.reason.strip())
        db.execute('DELETE FROM cfg_strategy_versions WHERE strategy_id=%s', (str(strategy_id),))
        db.execute('DELETE FROM cfg_strategies WHERE id=%s', (str(strategy_id),))
        store.audit(db, user.username, 'DELETE', 'strategy', strategy_id, before, None, data.reason.strip())
        return {'deleted': True, 'code': before['code'], 'tombstone': store.clean(tomb)}


@router.delete('/strategy-versions/{version_id}')
def delete_draft_version(version_id: UUID, payload: dict, user: Principal = Depends(_ops)):
    data = _parse(_In, payload)
    with store.transaction('delete') as db:
        v = db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s FOR UPDATE', (str(version_id),)).fetchone()
        if not v:
            raise HTTPException(404, 'Strategy version not found.')
        _check_version(v, data.version, 'strategy version')
        s = _strategy(db, v['strategy_id'], lock=True)
        if s['status'] == 'ARCHIVED':
            raise HTTPException(422, 'This strategy is archived. Restore it first.')
        if v['state'] != 'DRAFT' or v['approved_at'] is not None:
            raise HTTPException(422, 'Only a draft version that was never approved can be deleted. Retire it instead.')
        used = db.execute("""SELECT (SELECT count(*) FROM cfg_deployments WHERE strategy_version_id=%(v)s) AS d,
                                    (SELECT count(*) FROM tr_signals WHERE strategy_version_id=%(v)s) AS s,
                                    (SELECT count(*) FROM si_structure_runs WHERE strategy_version_id=%(v)s) AS r""",
                          {'v': str(version_id)}).fetchone()
        if used['d'] or used['s'] or used['r']:
            raise HTTPException(422, 'This draft was run (deployment, signal or options structure). It is kept; create a new version instead.')
        db.execute('DELETE FROM cfg_strategy_versions WHERE id=%s', (str(version_id),))
        store.audit(db, user.username, 'DELETE', 'strategy version', version_id, v, None, data.reason.strip())
        return {'deleted': True, 'number': v['number']}


@router.get('/strategy-tombstones')
def tombstones(response: Response, _: Principal = Depends(current_user)):
    response.headers['Cache-Control'] = 'no-store'
    with store.transaction('read') as db:
        rows = db.execute('SELECT * FROM cfg_strategy_tombstones ORDER BY deleted_at DESC LIMIT 200').fetchall()
    return {'items': [store.clean(r) for r in rows]}


def _check_version(row: dict, version: int, label: str) -> None:
    if row['version'] != version:
        raise HTTPException(409, f'This {label} was changed by someone else. Reload it before saving.')


def _parse(model, payload):
    from pydantic import ValidationError
    try:
        return model.model_validate(payload or {})
    except ValidationError as exc:
        first = exc.errors()[0]
        field = '.'.join(str(x) for x in first.get('loc', ())) or 'input'
        raise HTTPException(422, f'{field}: {first.get("msg", "invalid")}') from None
