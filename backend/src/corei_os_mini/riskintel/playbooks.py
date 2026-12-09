"""Response playbooks (1.28.0, R4/R5): what happens, step by step, when a limit warns or breaches or a signal fires.

Why it exists: a breach used to refuse the next order and nothing else. Leading desks run a documented response —
notify, cut size, reduce only, cancel risk-adding orders, halt, flatten, open a case — automatic for retail, approval-led
for institutional with an automatic halt at 100%. A playbook is that response as data the owner can read and change.
Purpose: built-in playbooks (seed), CRUD, match(trigger) → playbooks, run(...) (idempotent per trigger key and step),
approve / reject a waiting step, escalate overdue approvals, simulate (what would happen, nothing written), and
execute_deferred (cancels and flattens, outside the monitor's transaction, through trading.oms).
Must never: cancel or resend an UNKNOWN order; act twice on the same trigger step; loosen a state; place an order that
adds risk; run a step that needs approval without one.
Dependencies: config_store, riskintel.states / scope / settings / cases, trading.oms, alerts.
Consumers: riskintel.monitor, trading_api (Risk › Playbooks, Approvals).
Architectural position: Stage 5, risk response.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from . import scope as sc
from . import settings, states

log = logging.getLogger(__name__)
ACTIONS = ('NOTIFY', 'SIZE_CUT', 'CAUTION', 'REDUCING', 'CANCEL_WORKING', 'HALTED', 'FLATTEN', 'OPEN_CASE')
EVENTS = ('WARNING', 'BREACH', 'SIGNAL', 'BEHAVIOUR', 'SQUARE_OFF', 'MAX_HOLDING', 'MANUAL')
ALL_MODES = ['RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL', 'CUSTOM']
LOSS = ['MAX_DAILY_LOSS', 'MAX_DRAWDOWN_PCT']

BUILT_IN = [
    {'code': 'WARN_NOTIFY', 'name': 'Warning: tell the owners', 'trigger': {'event': 'WARNING', 'min_level': 50},
     'steps': [{'action': 'NOTIFY'}]},
    {'code': 'WARN_95_CAUTION', 'name': 'Close to a loss limit: cut new size in half', 'trigger': {'event': 'WARNING', 'min_level': 95, 'kinds': LOSS},
     'steps': [{'action': 'NOTIFY'}, {'action': 'SIZE_CUT', 'factor': 0.5, 'approval_modes': ['INSTITUTIONAL']}]},
    {'code': 'LOSS_BREACH', 'name': 'Loss limit breached: halt, then flatten', 'trigger': {'event': 'BREACH', 'kinds': LOSS},
     'steps': [{'action': 'NOTIFY'}, {'action': 'HALTED', 'cancel_working': 'RISK_ADDING'},
               {'action': 'FLATTEN', 'approval_modes': ['RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL', 'CUSTOM']},
               {'action': 'OPEN_CASE', 'severity': 'HIGH'}]},
    {'code': 'EXPOSURE_BREACH', 'name': 'Exposure or VaR over its limit: reduce only', 'trigger': {'event': 'BREACH', 'kinds':
     ['MAX_GROSS_EXPOSURE', 'MAX_LEVERAGE', 'MAX_VAR_PCT', 'MAX_ES_PCT', 'MAX_MARGIN_PCT', 'MAX_CONCENTRATION_PCT', 'MAX_BROKER_EXPOSURE',
      'MAX_OPEN_POSITIONS', 'MAX_STRESS_LOSS_PCT']},
     'steps': [{'action': 'NOTIFY'}, {'action': 'REDUCING', 'approval_modes': ['INSTITUTIONAL']}, {'action': 'OPEN_CASE', 'severity': 'MEDIUM'}]},
    {'code': 'BEHAVIOUR_PAUSE', 'name': 'Over-trading or a losing streak: cool-down', 'trigger': {'event': 'BEHAVIOUR'},
     'steps': [{'action': 'NOTIFY'}, {'action': 'HALTED', 'cancel_working': 'NONE', 'cooldown': True}], 'modes': ['RETAIL', 'PROFESSIONAL', 'CUSTOM']},
    {'code': 'OPS_SIGNAL', 'name': 'Operational problem: protect the book', 'trigger': {'event': 'SIGNAL'},
     'steps': [{'action': 'NOTIFY'}, {'action': 'OPEN_CASE', 'severity': 'HIGH'}]},
    {'code': 'SQUARE_OFF', 'name': 'Square-off time: close positions', 'trigger': {'event': 'SQUARE_OFF'},
     'steps': [{'action': 'CANCEL_WORKING', 'cancel_working': 'ALL'}, {'action': 'FLATTEN'}, {'action': 'NOTIFY'}]},
    {'code': 'MAX_HOLDING', 'name': 'Held too long: close', 'trigger': {'event': 'MAX_HOLDING'},
     'steps': [{'action': 'NOTIFY'}, {'action': 'FLATTEN', 'approval_modes': ['INSTITUTIONAL']}]},
]


class StepIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['NOTIFY', 'SIZE_CUT', 'CAUTION', 'REDUCING', 'CANCEL_WORKING', 'HALTED', 'FLATTEN', 'OPEN_CASE']
    approval_modes: list[Literal['RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL', 'CUSTOM']] = []
    factor: float | None = Field(default=None, gt=0, le=1)
    cancel_working: Literal['NONE', 'RISK_ADDING', 'ALL'] | None = None
    severity: Literal['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'] | None = None
    cooldown: bool = False


class TriggerIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    event: Literal['WARNING', 'BREACH', 'SIGNAL', 'BEHAVIOUR', 'SQUARE_OFF', 'MAX_HOLDING', 'MANUAL']
    kinds: list[str] = []
    min_level: int | None = Field(default=None, ge=1, le=100)
    scopes: list[str] = []


class PlaybookIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(pattern=r'^[A-Z][A-Z0-9_]{1,63}$')
    name: str = Field(min_length=3, max_length=120)
    trigger: TriggerIn
    steps: list[StepIn] = Field(min_length=1, max_length=12)
    modes: list[Literal['RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL', 'CUSTOM']] = Field(default_factory=lambda: list(ALL_MODES), min_length=1)
    enabled: bool = True
    reason: str = Field(min_length=5, max_length=500)


def seed(db) -> int:
    n = 0
    for p in BUILT_IN:
        n += db.execute('INSERT INTO risk_playbooks(id, code, name, trigger, steps, modes, built_in, updated_by) VALUES (%s,%s,%s,%s,%s,%s,true,%s) '
                        'ON CONFLICT (tenant_id, code) DO NOTHING', (uuid4(), p['code'], p['name'], Jsonb(p['trigger']), Jsonb(p['steps']),
                                                          p.get('modes', ALL_MODES), 'system')).rowcount
    return n


def listing(db) -> list[dict]:
    seed(db)
    return [store.clean(r) for r in db.execute('SELECT * FROM risk_playbooks ORDER BY built_in DESC, code').fetchall()]


def save(actor: str, data: PlaybookIn, playbook_id: UUID | None = None) -> dict:
    trig = data.trigger.model_dump()
    steps = [s.model_dump(exclude_defaults=True) | {'action': s.action} for s in data.steps]
    with store.transaction('write') as db:
        if playbook_id is None:
            row = db.execute('INSERT INTO risk_playbooks(id, code, name, trigger, steps, modes, enabled, updated_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) '
                             'ON CONFLICT (tenant_id, code) DO NOTHING RETURNING *', (uuid4(), data.code, data.name, Jsonb(trig), Jsonb(steps), data.modes,
                                                                          data.enabled, actor)).fetchone()
            if not row:
                raise HTTPException(409, f'A playbook {data.code} already exists.')
            store.audit(db, actor, 'CREATE_RISK_PLAYBOOK', 'risk_playbook', row['id'], None, dict(row), data.reason)
        else:
            before = db.execute('SELECT * FROM risk_playbooks WHERE id=%s FOR UPDATE', (str(playbook_id),)).fetchone()
            if not before:
                raise HTTPException(404, 'Playbook not found.')
            row = db.execute('UPDATE risk_playbooks SET name=%s, trigger=%s, steps=%s, modes=%s, enabled=%s, version=version+1, updated_by=%s, '
                             'updated_at=now() WHERE id=%s RETURNING *', (data.name, Jsonb(trig), Jsonb(steps), data.modes, data.enabled, actor,
                                                                           str(playbook_id))).fetchone()
            store.audit(db, actor, 'UPDATE_RISK_PLAYBOOK', 'risk_playbook', playbook_id, dict(before), dict(row), data.reason)
        return store.clean(row)


def delete(actor: str, playbook_id: UUID, reason: str) -> None:
    with store.transaction('delete') as db:
        before = db.execute('SELECT * FROM risk_playbooks WHERE id=%s', (str(playbook_id),)).fetchone()
        if not before:
            raise HTTPException(404, 'Playbook not found.')
        if before['built_in']:
            raise HTTPException(409, 'Built-in playbooks are kept; switch one off or change its steps instead.')
        db.execute('DELETE FROM risk_playbooks WHERE id=%s', (str(playbook_id),))
        store.audit(db, actor, 'DELETE_RISK_PLAYBOOK', 'risk_playbook', playbook_id, dict(before), None, reason)


def match(db, event: str, kind: str | None = None, level: int | None = None, scope: str | None = None, tenant_id=None) -> list[dict]:
    """1.34.0: with tenant_id, only that organisation's playbooks (an event in one organisation never runs another's)."""
    mode = settings.get(db)['mode']
    out = []
    for p in listing(db):
        if tenant_id and p.get('tenant_id') and str(p['tenant_id']) != str(tenant_id):
            continue
        t = p['trigger']
        if not p['enabled'] or mode not in p['modes'] or t.get('event') != event:
            continue
        if t.get('kinds') and kind not in t['kinds']:
            continue
        if t.get('min_level') and (level or 0) < int(t['min_level']):
            continue
        if t.get('scopes') and scope not in t['scopes']:
            continue
        out.append(p)
    return out


def _needs_approval(step: dict, mode: str) -> bool:
    return mode in (step.get('approval_modes') or [])


def run(db, playbook: dict, trigger_key: str, scope: str, target_id, context: dict, deferred: list, start: int = 0,
        approved_by: str | None = None) -> list[dict]:
    """Run the playbook's steps in the caller's transaction, from `start`, once per trigger key and step. A step that
    needs approval in the current mode stops the run (WAITING); cancels and flattens are queued in `deferred` and run
    after the transaction commits (execute_deferred)."""
    cfg = settings.get(db)
    mode = cfg['mode']
    tid = str(target_id) if target_id else None
    done = []
    for i, step in enumerate(playbook['steps']):
        if i < start:
            continue
        exists = db.execute('SELECT status FROM risk_actions WHERE trigger_key=%s AND step_no=%s', (trigger_key, i)).fetchone()
        if exists:
            if exists['status'] == 'WAITING':
                break
            continue
        if _needs_approval(step, mode) and not (approved_by and i == start):
            db.execute('INSERT INTO risk_actions(id, trigger_key, step_no, playbook_code, action, scope, target_id, status, detail, due_at) '
                       "VALUES (%s,%s,%s,%s,%s,%s,%s,'WAITING',%s, now() + make_interval(mins => %s))",
                       (uuid4(), trigger_key, i, playbook['code'], step['action'], scope, tid, Jsonb({'context': context, 'step': step}),
                        int(cfg['approval_timeout_minutes'])))
            _alert(db, 'CRITICAL' if step['action'] in ('FLATTEN', 'HALTED') else 'WARN', f"Approval needed: {step['action'].lower()} ({scope.lower()})",
                   f"Playbook {playbook['code']} waits for a Risk approver: {context.get('message', '')}", {'scope': scope, 'target_id': tid})
            done.append({'step': i, 'action': step['action'], 'status': 'WAITING'})
            break
        detail = _do(db, step, playbook, trigger_key, scope, tid, context, deferred, approved_by)
        db.execute('INSERT INTO risk_actions(id, trigger_key, step_no, playbook_code, action, scope, target_id, status, detail, decided_by) '
                   'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)', (uuid4(), trigger_key, i, playbook['code'], step['action'], scope, tid,
                                                              detail.pop('_status', 'DONE'), Jsonb(detail), approved_by))
        db.execute("INSERT INTO risk_events(id, kind, level, scope, target_id, message, data) VALUES (%s,'ACTION','INFO',%s,%s,%s,%s)",
                   (uuid4(), scope, tid, f"{playbook['code']} step {i + 1}: {step['action'].lower()}", Jsonb(detail)))
        done.append({'step': i, 'action': step['action'], 'status': 'DONE', **detail})
    return done


def _alert(db, level: str, title: str, body: str, refs: dict) -> None:
    try:
        from .. import alerts
        with db.transaction():   # a savepoint: a failed alert never aborts the response
            alerts.enqueue(db, 'RISK', {'WARN': 'WARNING'}.get(level, level), title, body, refs)
    except Exception:  # noqa: BLE001 - an alert never stops a response
        log.exception('risk alert failed')


def _do(db, step: dict, playbook: dict, trigger_key: str, scope: str, tid, context: dict, deferred: list, approved_by) -> dict:
    a = step['action']
    who = approved_by or 'risk-engine'
    why = f"{playbook['code']}: {context.get('message', 'risk response')}"[:480]
    if a == 'NOTIFY':
        _alert(db, 'CRITICAL' if context.get('event') == 'BREACH' else 'WARN', f"Risk {context.get('event', 'event').lower()}: {scope.lower()}",
               context.get('message', ''), {'scope': scope, 'target_id': tid})
        return {'notified': True}
    if a in ('SIZE_CUT', 'CAUTION', 'REDUCING', 'HALTED') and scope == 'POSITION':
        return {'_status': 'SKIPPED', 'why': 'a trading state is set on a scope, not on one position'}
    if a == 'CANCEL_WORKING' and scope == 'POSITION':
        return {'_status': 'SKIPPED', 'why': 'working orders are cancelled per scope, not per position'}
    if a in ('SIZE_CUT', 'CAUTION', 'REDUCING', 'HALTED'):
        state = 'CAUTION' if a in ('SIZE_CUT', 'CAUTION') else a
        cur = states.effective(db, {scope: tid} if scope != 'FIRM' else {})
        own = [r for r in cur['rows'] if r['scope'] == scope and str(r.get('target_id') or '') == str(tid or '')]
        if own and states.RANK[own[0]['state']] >= states.RANK[state]:
            return {'state': own[0]['state'], 'unchanged': True}
        cfg = settings.get(db)
        cancel = step.get('cancel_working') or (cfg['default_cancel_on_halt'] if state == 'HALTED' else 'NONE')
        release_at = None
        if step.get('cooldown'):
            release_at = datetime.now().astimezone() + timedelta(minutes=int(cfg['behaviour']['cooldown_minutes']))
        states.set_state(db, who, states.StateIn(scope=scope, target_id=tid, state=state, cancel_working=cancel,
                                                 size_factor=step.get('factor') if state == 'CAUTION' else None, auto_release_at=release_at,
                                                 reason=why if len(why) >= 5 else 'Risk playbook'), trigger='PLAYBOOK', playbook=playbook['code'])
        if cancel != 'NONE':
            deferred.append({'op': 'CANCEL', 'scope': scope, 'target_id': tid, 'adding_only': cancel == 'RISK_ADDING', 'reason': why})
        return {'state': state, 'cancel_working': cancel, 'auto_release_at': release_at.isoformat() if release_at else None}
    if a == 'CANCEL_WORKING':
        mode = step.get('cancel_working') or 'RISK_ADDING'
        deferred.append({'op': 'CANCEL', 'scope': scope, 'target_id': tid, 'adding_only': mode == 'RISK_ADDING', 'reason': why})
        return {'queued': 'cancel', 'which': mode}
    if a == 'FLATTEN':
        deferred.append({'op': 'FLATTEN', 'scope': scope, 'target_id': tid, 'key': trigger_key, 'reason': why})
        return {'queued': 'flatten'}
    if a == 'OPEN_CASE':
        from . import cases
        c = cases.open_case(db, who, title=why[:200], severity=step.get('severity') or 'MEDIUM', scope=scope, target_id=tid,
                            source={'trigger_key': trigger_key, 'context': context})
        return {'case_id': c['id']}
    return {'_status': 'SKIPPED', 'why': f'unknown action {a}'}


def execute_deferred(deferred: list) -> list[dict]:
    """Cancels and flattens queued by run(), each in its own transaction through trading.oms (so the order state
    machine, audit and broker dispatch apply). UNKNOWN orders are never touched; a failure is recorded, not retried blind."""
    from ..trading import oms
    out = []
    for d in deferred:
        try:
            with store.transaction('read') as db:
                if d['op'] == 'CANCEL':
                    targets = [('CANCEL', o['id']) for o in sc.working_orders(db, d['scope'], d['target_id'], d['adding_only'])]
                else:
                    targets = sorted({('FLATTEN', (str(p['account_id']), str(p['instrument_id']), p['mode']))
                                      for p in sc.positions(db, d['scope'], d['target_id'])})
            for op, ref in targets:
                try:
                    if op == 'CANCEL':
                        oms.cancel('risk-engine', ref, d['reason'])
                    else:
                        oms.flatten('risk-engine', UUID(ref[0]), UUID(ref[1]), d['reason'], d.get('key') or 'risk', mode=ref[2])
                    out.append({'op': op, 'ref': str(ref), 'ok': True})
                except HTTPException as exc:
                    out.append({'op': op, 'ref': str(ref), 'ok': False, 'error': exc.detail})
        except Exception as exc:  # noqa: BLE001 - one failed response never stops the others
            log.exception('deferred risk action failed')
            out.append({'op': d['op'], 'ok': False, 'error': type(exc).__name__})
    return out


def approvals(db) -> list[dict]:
    return [store.clean(r) for r in db.execute("SELECT * FROM risk_actions WHERE status='WAITING' ORDER BY at").fetchall()]


def decide(actor: str, action_id: UUID, approve: bool, reason: str) -> dict:
    deferred: list = []
    with store.transaction('write') as db:
        row = db.execute("SELECT * FROM risk_actions WHERE id=%s AND status='WAITING' FOR UPDATE", (str(action_id),)).fetchone()
        if not row:
            raise HTTPException(404, 'This step is no longer waiting.')
        pb = db.execute('SELECT * FROM risk_playbooks WHERE code=%s AND tenant_id=%s', (row['playbook_code'], row['tenant_id'])).fetchone()
        db.execute('DELETE FROM risk_actions WHERE id=%s', (str(action_id),))
        store.audit(db, actor, 'APPROVE_RISK_ACTION' if approve else 'REJECT_RISK_ACTION', 'risk_action', action_id, dict(row), None, reason)
        if not approve:
            db.execute("INSERT INTO risk_actions(id, trigger_key, step_no, playbook_code, action, scope, target_id, status, detail, decided_by) "
                       "VALUES (%s,%s,%s,%s,%s,%s,%s,'REJECTED',%s,%s)", (uuid4(), row['trigger_key'], row['step_no'], row['playbook_code'],
                                                                         row['action'], row['scope'], row['target_id'],
                                                                         Jsonb({**(row['detail'] or {}), 'reason': reason}), actor))
            return {'rejected': True}
        ctx = (row['detail'] or {}).get('context') or {}
        done = run(db, dict(pb), row['trigger_key'], row['scope'], row['target_id'], ctx, deferred, start=row['step_no'], approved_by=actor)
    results = execute_deferred(deferred)
    return {'approved': True, 'steps': done, 'actions': results}


def escalate(db) -> int:
    n = 0
    for r in db.execute("SELECT * FROM risk_actions WHERE status='WAITING' AND due_at < now() AND NOT (detail ? 'escalated')").fetchall():
        _alert(db, 'CRITICAL', f"Overdue risk approval: {r['action'].lower()}", f"Playbook {r['playbook_code']} has waited since {r['at']:%H:%M}.",
               {'scope': r['scope'], 'target_id': str(r['target_id']) if r['target_id'] else None})
        db.execute("UPDATE risk_actions SET detail = detail || '{\"escalated\": true}' WHERE id=%s", (r['id'],))
        n += 1
    return n


def simulate(db, code: str, scope: str, target_id) -> dict:
    """What the playbook would do on this scope now — steps, approvals, the orders it would cancel and the positions it
    would close. Nothing is written."""
    pb = db.execute('SELECT * FROM risk_playbooks WHERE code=%s AND tenant_id=corei_ctx_tenant()', (code,)).fetchone()
    if not pb:
        raise HTTPException(404, 'Playbook not found.')
    mode = settings.get(db)['mode']
    steps = []
    for i, s in enumerate(pb['steps']):
        e = {'step': i + 1, 'action': s['action'], 'needs_approval': _needs_approval(s, mode)}
        if s['action'] in ('CANCEL_WORKING', 'HALTED'):
            which = s.get('cancel_working') or 'RISK_ADDING'
            e['would_cancel'] = 0 if which == 'NONE' else len(sc.working_orders(db, scope, target_id, which == 'RISK_ADDING'))
        if s['action'] == 'FLATTEN':
            e['would_close'] = len(sc.positions(db, scope, target_id))
        steps.append(e)
    return {'code': code, 'mode': mode, 'scope': scope, 'target_id': str(target_id) if target_id else None, 'steps': steps}


def history(db, limit: int = 300) -> list[dict]:
    return [store.clean(r) for r in db.execute('SELECT * FROM risk_actions ORDER BY at DESC LIMIT %s', (limit,)).fetchall()]
