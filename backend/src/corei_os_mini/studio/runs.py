"""The one run service (1.32.0, SI-5): every run (deployment) — from Strategies, Strategy Studio, a desk, a challenger or
a contract roll — is created by this one function, with the same checks and the same audit record.

Why it exists: desks (My Workspaces) wrote their own deployment rows while Strategies and the Studio went through the
registry, so the same strategy could reach a run by two paths with different checks. One insert, one set of checks.
Purpose: insert_run(db, actor, fields, *, origin, role, note_audit) → the new row (PROPOSED); check_run(db, fields, role).
Must never: activate a run (activation stays with the registry or the desk's own gated activation); let a SHADOW run
order (its hand-off is SIGNAL_ONLY, and the signal path refuses to order for a shadow whatever its policy says); allow a
second RUN of a strategy on the same instrument, account and timeframe.
Dependencies: config_store. Consumers: strategy_registry.create_deployment, trading.workspace_control, studio.service,
stratintel.portfolio (challengers), stratintel.live (rolls).
Architectural position: Stage 4/5 boundary, run creation.
"""
from __future__ import annotations

from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import config_store as store

ORIGINS = ('STRATEGIES', 'STUDIO', 'DESK', 'CHALLENGER', 'ROLL')
JSON_COLS = {'sizing', 'protect', 'execution', 'selection', 'pipeline', 'pilot'}


def check_run(db, f: dict, role: str) -> None:
    v = db.execute('SELECT strategy_id, state FROM cfg_strategy_versions WHERE id=%s', (str(f['strategy_version_id']),)).fetchone()
    if not v or str(v['strategy_id']) != str(f['strategy_id']):
        raise HTTPException(422, 'The strategy version does not belong to this strategy.')
    if v['state'] == 'RETIRED':
        raise HTTPException(422, 'This strategy version is retired. Choose a draft or approved version.')
    if role == 'RUN':
        if db.execute("SELECT 1 FROM cfg_deployments WHERE role='RUN' AND strategy_id=%s AND instrument_id=%s AND account_id=%s "
                      "AND timeframe IS NOT DISTINCT FROM %s", (str(f['strategy_id']), str(f['instrument_id']), str(f['account_id']),
                                                                f.get('timeframe'))).fetchone():
            raise HTTPException(409, 'This strategy is already deployed on this instrument, account and timeframe.')
    elif db.execute("SELECT 1 FROM cfg_deployments WHERE role='SHADOW' AND strategy_version_id=%s AND instrument_id=%s AND account_id=%s "
                    "AND timeframe IS NOT DISTINCT FROM %s", (str(f['strategy_version_id']), str(f['instrument_id']), str(f['account_id']),
                                                              f.get('timeframe'))).fetchone():
        raise HTTPException(409, 'A shadow run of this version already exists on this instrument, account and timeframe.')
    if f.get('mode') == 'BROKER' and role == 'SHADOW':
        raise HTTPException(422, 'A shadow run is a paper run.')


def insert_run(db, actor: str, fields: dict, *, origin: str, role: str = 'RUN', audit_reason: str | None = None) -> dict:
    if origin not in ORIGINS:
        raise ValueError(origin)
    f = dict(fields)
    check_run(db, f, role)
    if role == 'SHADOW':
        f['execution'] = {**(f.get('execution') or {}), 'handoff': 'SIGNAL_ONLY'}
    f |= {'id': f.get('id') or uuid4(), 'role': role, 'origin': origin}
    cols = list(f)
    vals = [Jsonb(f[c]) if c in JSON_COLS and f[c] is not None else (str(f[c]) if isinstance(f[c], UUID) else f[c]) for c in cols]
    row = db.execute(f"INSERT INTO cfg_deployments({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING *", vals).fetchone()
    store.audit(db, actor, 'PROPOSE', 'deployment', row['id'], None, store.clean(dict(row)),
                audit_reason or f'{origin.lower()} {role.lower()} run')
    return dict(row)
