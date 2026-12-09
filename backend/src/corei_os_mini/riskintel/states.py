"""Trading states per scope (1.28.0, R3): ACTIVE (no row), CAUTION, REDUCING, HALTED, FLATTEN — graded, not on/off.

Why it exists: a kill switch was the only response, and it was all or nothing. A scope can now be CAUTION (new risk allowed at a cut size), REDUCING (only
orders that shrink a position), HALTED (no new orders; cancels and an operator's flatten allowed), or FLATTEN (the
monitor closes the positions, then HALTED). Kill switches stay and are read as HALTED. The tightest covering state
applies to an order, exactly as the tightest limit does.
Purpose: order_scopes (every scope an order falls under, desks and broker included), effective(db, scopes),
set_state / release (audited; leaving a state on LIVE may need a second person), listing, auto releases, size factor.
Must never: let a REDUCING/HALTED/FLATTEN scope add risk; release without a reason; touch orders itself (playbooks
and the monitor do, through trading.oms).
Dependencies: config_store, trading.risk (kill switches). Consumers: trading.risk.check, riskintel.monitor,
riskintel.playbooks, trading_api.
Architectural position: Stage 5.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store

RANK = {'ACTIVE': 0, 'CAUTION': 1, 'REDUCING': 2, 'HALTED': 3, 'FLATTEN': 4}
STATE_SCOPES = ('FIRM', 'ACCOUNT', 'STRATEGY', 'INSTRUMENT', 'DEPLOYMENT', 'DESK', 'BROKER', 'USER')


class StateIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scope: Literal['FIRM', 'ACCOUNT', 'STRATEGY', 'INSTRUMENT', 'DEPLOYMENT', 'DESK', 'BROKER', 'USER']
    target_id: UUID | None = None
    state: Literal['CAUTION', 'REDUCING', 'HALTED', 'FLATTEN']
    cancel_working: Literal['NONE', 'RISK_ADDING', 'ALL'] = 'RISK_ADDING'
    size_factor: float | None = Field(default=None, gt=0, le=1)
    auto_release_at: datetime | None = None
    reason: str = Field(min_length=5, max_length=500)


def order_scopes(db, account_id, instrument_id, deployment: dict | None, actor: str | None) -> dict:
    """Every scope an order falls under: account, instrument, strategy, deployment, its desks, its broker, its user."""
    out: dict = {'ACCOUNT': str(account_id), 'INSTRUMENT': str(instrument_id),
                 'STRATEGY': str(deployment['strategy_id']) if deployment and deployment.get('strategy_id') else None,
                 'DEPLOYMENT': str(deployment['id']) if deployment and deployment.get('id') else None}
    if out['DEPLOYMENT']:
        out['DESK'] = [str(r['workspace_id']) for r in db.execute('SELECT workspace_id FROM ws_runs WHERE deployment_id=%s',
                                                                   (out['DEPLOYMENT'],)).fetchall()]
    broker = db.execute('SELECT c.provider_id, a.tenant_id FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s',
                        (str(account_id),)).fetchone()
    out['BROKER'] = str(broker['provider_id']) if broker and broker.get('provider_id') else None
    # 1.34.0: "firm-wide" means the account's organisation, never every organisation on the platform
    out['FIRM'] = str(broker['tenant_id']) if broker and broker.get('tenant_id') else None
    if actor:
        user = db.execute('SELECT id FROM cfg_users WHERE username=%s', (actor,)).fetchone()
        out['USER'] = str(user['id']) if user else None
    return out


def firm_covers(row: dict, scopes: dict) -> bool:
    """1.34.0: a firm-wide row covers an order of the same organisation (rows and orders without one: as before)."""
    firm = scopes.get('FIRM')
    return not firm or not row.get('tenant_id') or str(row['tenant_id']) == str(firm)


def _covers(row: dict, scopes: dict) -> bool:
    if row['scope'] == 'FIRM':
        return firm_covers(row, scopes)
    want = scopes.get(row['scope'])
    ids = {str(x) for x in want} if isinstance(want, (list, tuple, set)) else ({str(want)} if want else set())
    return str(row['target_id']) in ids


def effective(db, scopes: dict) -> dict:
    """The tightest state covering these scopes: {'state', 'rows', 'size_factor'} (ACTIVE when none)."""
    rows = [dict(r) for r in db.execute('SELECT * FROM risk_states').fetchall() if _covers(r, scopes)]
    state = max((r['state'] for r in rows), key=lambda s: RANK[s], default='ACTIVE')
    factors = [float(r['size_factor']) for r in rows if r.get('size_factor') is not None]
    return {'state': state, 'rows': rows, 'size_factor': min(factors) if factors else None}


def _live(db, scope: str, target_id) -> bool:
    from ..trading.risk import _touches_live
    return _touches_live(db, 'ACCOUNT' if scope == 'ACCOUNT' else scope, target_id)


def set_state(db, actor: str, data: StateIn, trigger: str = 'MANUAL', playbook: str | None = None) -> dict:
    """Set (or tighten) a scope's state in the caller's transaction; a looser state than the current one is refused
    here (use release). Audited; recorded as a STATE event; alerts go out for HALTED and FLATTEN."""
    if (data.scope == 'FIRM') != (data.target_id is None):
        raise HTTPException(422, 'A firm-wide state has no target; every other scope needs one.')
    tid = str(data.target_id) if data.target_id else None
    before = db.execute("SELECT * FROM risk_states WHERE scope=%s AND target_id IS NOT DISTINCT FROM %s AND (scope <> 'FIRM' OR tenant_id = corei_ctx_tenant()) FOR UPDATE", (data.scope, tid)).fetchone()
    if before and RANK[before['state']] > RANK[data.state]:
        raise HTTPException(409, f"This scope is already {before['state']}; release it first to set a looser state.")
    if before:
        row = db.execute('UPDATE risk_states SET state=%s, cancel_working=%s, size_factor=%s, trigger=%s, reason=%s, set_by=%s, since=now(), '
                         'auto_release_at=%s, playbook_code=%s, version=version+1 WHERE id=%s RETURNING *',
                         (data.state, data.cancel_working, data.size_factor, trigger, data.reason, actor, data.auto_release_at, playbook,
                          before['id'])).fetchone()
    else:
        row = db.execute('INSERT INTO risk_states(id, scope, target_id, state, cancel_working, size_factor, trigger, reason, set_by, auto_release_at, '
                         'playbook_code) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',
                         (uuid4(), data.scope, tid, data.state, data.cancel_working, data.size_factor, trigger, data.reason, actor,
                          data.auto_release_at, playbook)).fetchone()
    store.audit(db, actor, 'SET_RISK_STATE', 'risk_state', row['id'], dict(before) if before else None, dict(row), data.reason)
    level = 'CRITICAL' if data.state in ('HALTED', 'FLATTEN') else 'WARN'
    db.execute('INSERT INTO risk_events(id, kind, level, scope, target_id, message, data) VALUES (%s,%s,%s,%s,%s,%s,%s)',
               (uuid4(), 'STATE', level, data.scope, tid, f'{data.scope.lower()} set to {data.state}: {data.reason}',
                Jsonb({'state': data.state, 'trigger': trigger, 'playbook': playbook, 'by': actor})))
    try:
        from .. import alerts
        with db.transaction():   # a savepoint: a failed alert never aborts the state change
            alerts.enqueue(db, 'RISK', 'CRITICAL' if level == 'CRITICAL' else 'WARNING', f'Risk state {data.state}: {data.scope.lower()}',
                           f'{data.reason} (by {actor})', {'scope': data.scope, 'target_id': tid, 'state': data.state})
    except Exception:  # noqa: BLE001 - an alert never stops a state change
        pass
    return store.clean(row)


def release(actor: str, state_id: UUID, reason: str, approved: bool = False) -> dict:
    """Return a scope to ACTIVE. On a scope that governs a LIVE account, with the setting on and four-eyes on, a second
    Risk approver releases it (a change request is returned instead)."""
    from . import settings
    if len(reason.strip()) < 5:
        raise HTTPException(422, 'Give a reason (at least 5 characters).')
    with store.transaction('write') as db:
        row = db.execute('SELECT * FROM risk_states WHERE id=%s FOR UPDATE', (state_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'This state is no longer set.')
        cfg = settings.get(db)
        if (not approved and cfg['release_needs_second_person_live'] and store.four_eyes_on(db) and _live(db, row['scope'], row['target_id'])
                and row['set_by'] == actor and row['trigger'] == 'MANUAL'):
            raise HTTPException(409, 'On LIVE a different Risk approver releases a state you set (four-eyes).')
        db.execute('DELETE FROM risk_states WHERE id=%s', (state_id,))
        store.audit(db, actor, 'RELEASE_RISK_STATE', 'risk_state', state_id, dict(row), None, reason)
        db.execute('INSERT INTO risk_events(id, kind, level, scope, target_id, message, data) VALUES (%s,%s,%s,%s,%s,%s,%s)',
                   (uuid4(), 'STATE', 'INFO', row['scope'], row['target_id'], f"{row['scope'].lower()} back to ACTIVE: {reason}",
                    Jsonb({'state': 'ACTIVE', 'was': row['state'], 'by': actor})))
    return {'released': str(state_id), 'was': row['state']}


def auto_release(db, now: datetime) -> list[dict]:
    out = []
    for r in db.execute('SELECT * FROM risk_states WHERE auto_release_at IS NOT NULL AND auto_release_at <= %s', (now,)).fetchall():
        db.execute('DELETE FROM risk_states WHERE id=%s', (r['id'],))
        store.audit(db, 'risk-engine', 'RELEASE_RISK_STATE', 'risk_state', r['id'], dict(r), None, 'Time-based state ended')
        db.execute('INSERT INTO risk_events(id, kind, level, scope, target_id, message) VALUES (%s,%s,%s,%s,%s,%s)',
                   (uuid4(), 'STATE', 'INFO', r['scope'], r['target_id'], f"{r['scope'].lower()} back to ACTIVE (time-based {r['state']} ended)"))
        out.append(store.clean(r))
    return out


def listing(db) -> list[dict]:
    rows = db.execute("""SELECT s.*, CASE s.scope WHEN 'ACCOUNT' THEN a.code WHEN 'STRATEGY' THEN st.code WHEN 'INSTRUMENT' THEN i.symbol
                                WHEN 'DESK' THEN w.name WHEN 'BROKER' THEN p.name WHEN 'USER' THEN u.username
                                WHEN 'DEPLOYMENT' THEN ds.code || ' · ' || di.symbol ELSE 'Firm' END AS target_name
                         FROM risk_states s LEFT JOIN cfg_accounts a ON a.id=s.target_id LEFT JOIN cfg_strategies st ON st.id=s.target_id
                         LEFT JOIN cfg_instruments i ON i.id=s.target_id LEFT JOIN ws_workspaces w ON w.id=s.target_id
                         LEFT JOIN cfg_providers p ON p.id=s.target_id LEFT JOIN cfg_users u ON u.id=s.target_id
                         LEFT JOIN cfg_deployments d ON d.id=s.target_id LEFT JOIN cfg_strategies ds ON ds.id=d.strategy_id
                         LEFT JOIN cfg_instruments di ON di.id=d.instrument_id ORDER BY s.since DESC""").fetchall()
    out = [store.clean(r) for r in rows]
    for k in db.execute("SELECT * FROM risk_kill_switches WHERE engaged ORDER BY engaged_at DESC").fetchall():   # kill switches = HALTED
        out.append({'id': str(k['id']), 'scope': k['scope'], 'target_id': str(k['target_id']) if k['target_id'] else None, 'state': 'HALTED',
                    'trigger': 'KILL_SWITCH', 'reason': k['reason'], 'set_by': k['engaged_by'], 'since': k['engaged_at'], 'kill_switch': True})
    return out
