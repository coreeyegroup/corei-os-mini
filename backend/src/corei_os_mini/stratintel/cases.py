"""Strategy cases (1.30.0, SI-1/SI-22/SI-26): one record per strategy that carries its stage, hypothesis, evidence,
decisions, compliance and history — from idea to retirement.

Why it exists: drafts, versions, deployments, desk runs and research results lived in separate records, so nobody
could say where a strategy stands or why. A case is created for every strategy (its first stage derived from what
already exists), moves through the stages with gates (stratintel.gates), and keeps an insert-only history.
Purpose: ensure(db) (a case for every strategy, definitions for every version), observed_stage, listing (cockpit),
detail, update (hypothesis, regime, failure condition, owner, mode, compliance), move (stage change through the gate
engine, or a waiver), event(), next_action(). 1.49.0 (Part 3C): listing and detail carry the one readiness answer
(stratintel.readiness) and the per-gate states; set_candidate names the candidate version and the Paper run that is
its record (audited); a waiver names the version it was given for.
Must never: change a strategy version, a deployment or an order; move a case forward past a failing gate without a
waiver; delete history.
Dependencies: config_store, stratintel.settings / definitions / gates. Consumers: stratintel_api, stratintel.monitor.
Architectural position: Stage 4, the strategy spine.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .. import config_store as store
from . import settings

ORDER = {s: i for i, s in enumerate(('IDEA', 'DRAFT', 'RESEARCH', 'VALIDATED', 'PAPER', 'PILOT', 'LIVE'))}
ENTRY_GATES = {'DRAFT': ['G0'], 'RESEARCH': ['G1'], 'VALIDATED': ['G2', 'G3'], 'PAPER': [], 'PILOT': ['G4'], 'LIVE': ['G5', 'G6']}


def event(db, strategy_id, kind: str, actor: str, reason: str = '', *, data: dict | None = None, from_stage=None, to_stage=None, gate=None) -> None:
    db.execute('INSERT INTO si_case_events(id, strategy_id, kind, from_stage, to_stage, gate, data, actor, reason) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)',
               (uuid4(), str(strategy_id), kind, from_stage, to_stage, gate, Jsonb(data or {}), actor, reason[:2000]))


def observed_stage(db, strategy_id) -> str:
    """The stage the existing records show (deployments, versions, backtests), independent of the case."""
    s = db.execute('SELECT status FROM cfg_strategies WHERE id=%s', (str(strategy_id),)).fetchone()
    if not s:
        raise HTTPException(404, 'Strategy not found.')
    if s['status'] == 'RETIRED':
        return 'RETIRED'
    deps = db.execute('SELECT mode, status, pilot FROM cfg_deployments WHERE strategy_id=%s', (str(strategy_id),)).fetchall()
    active = [d for d in deps if d['status'] == 'ACTIVE']
    if any(d['mode'] == 'BROKER' and not d['pilot'] for d in active):
        return 'LIVE'
    if any(d['mode'] == 'BROKER' for d in active):
        return 'PILOT'
    if active:
        return 'PAPER'
    if any(d['status'] == 'PAUSED' for d in deps):
        return 'PAUSED'
    versions = db.execute('SELECT id, state FROM cfg_strategy_versions WHERE strategy_id=%s', (str(strategy_id),)).fetchall()
    if any(v['state'] == 'APPROVED' for v in versions):
        return 'VALIDATED'
    if versions:
        tested = db.execute('SELECT 1 FROM tr_backtests WHERE strategy_version_id = ANY(%s) LIMIT 1',
                            ([str(v['id']) for v in versions],)).fetchone()
        return 'RESEARCH' if tested else 'DRAFT'
    return 'IDEA'


def ensure(db) -> int:
    """A case for every strategy and a definition for every version (idempotent)."""
    from . import definitions
    n = 0
    for s in db.execute('SELECT s.id, s.code FROM cfg_strategies s LEFT JOIN si_cases c ON c.strategy_id=s.id WHERE c.strategy_id IS NULL').fetchall():
        stage = observed_stage(db, s['id'])
        db.execute('INSERT INTO si_cases(strategy_id, stage) VALUES (%s,%s) ON CONFLICT DO NOTHING', (s['id'], stage))
        event(db, s['id'], 'CREATED', 'system', 'case opened from the existing records', to_stage=stage)
        n += 1
    definitions.ensure(db)
    return n


def _case(db, strategy_id, lock: bool = False) -> dict:
    ensure(db)
    r = db.execute('SELECT c.*, s.code, s.name, s.description, s.status AS strategy_status, s.applies_to FROM si_cases c JOIN cfg_strategies s ON s.id=c.strategy_id '
                   'WHERE c.strategy_id=%s' + (' FOR UPDATE OF c' if lock else ''), (str(strategy_id),)).fetchone()
    if not r:
        raise HTTPException(404, 'Strategy case not found.')
    return dict(r)


def next_action(case: dict, gates: dict, live: list[dict]) -> str:
    st = case['stage']
    if st == 'IDEA':
        return 'Write the hypothesis, expected regime and failure condition (gate G0).'
    if st == 'DRAFT':
        return 'Build a version and run a backtest with costs (gate G1, then G2).'
    if st == 'RESEARCH':
        return 'Run the robustness and regime tests (gates G2 and G3).'
    if st == 'VALIDATED':
        return 'Deploy to paper and build the paper record (gate G4).'
    if st == 'PAPER':
        return 'Promote to pilot when the paper record passes gate G4.'
    if st == 'PILOT':
        return 'Approve live when the pilot passes gates G5 and G6.'
    if st == 'LIVE':
        bad = [m for m in live if m['decay'] == 'DECAY' or m['health'] < 60]
        return 'Review the decay and health alarms.' if bad else 'Running: watch health, decay and the challenger.'
    if st == 'PAUSED':
        return 'Review why it was paused: resume, send back to research or retire.'
    return 'Retired: evidence kept for reference.'


def listing(db, include_archived: bool = False) -> list[dict]:
    """Every case with its strategy; 1.37.0: archived strategies are left out unless asked for."""
    from . import readiness
    ensure(db)
    rows = db.execute("""SELECT c.*, s.code, s.name, s.status AS strategy_status, s.applies_to,
                                (SELECT count(*) FROM cfg_strategy_versions v WHERE v.strategy_id=c.strategy_id) AS versions,
                                (SELECT count(*) FROM cfg_deployments d WHERE d.strategy_id=c.strategy_id AND d.status='ACTIVE') AS active_runs
                         FROM si_cases c JOIN cfg_strategies s ON s.id=c.strategy_id
                         WHERE %s OR s.status <> 'ARCHIVED' ORDER BY s.code""", (include_archived,)).fetchall()
    out = []
    for r in rows:
        live = [dict(x) for x in db.execute('SELECT m.*, d.mode FROM si_live_metrics m JOIN cfg_deployments d ON d.id=m.deployment_id '
                                            'WHERE m.strategy_id=%s', (r['strategy_id'],)).fetchall()]
        gates = {g['gate']: g['passed'] for g in db.execute('SELECT DISTINCT ON (gate) gate, passed FROM si_gate_results WHERE strategy_id=%s '
                                                            'ORDER BY gate, at DESC', (r['strategy_id'],)).fetchall()}
        today = db.execute("SELECT COALESCE(sum(realised_pnl), 0) AS p FROM oms_fills f JOIN cfg_deployments d ON d.id=f.deployment_id "
                           "WHERE d.strategy_id=%s AND f.at >= date_trunc('day', now())", (r['strategy_id'],)).fetchone()['p']
        obs = observed_stage(db, r['strategy_id'])
        ready = readiness.answer(db, r['strategy_id'], dict(r))
        out.append({**store.clean(r), 'observed_stage': obs, 'stage_mismatch': obs != r['stage'] and r['stage'] not in ('RETIRED',),
                    'records_differ': ready['records_differ'], 'readiness': store.clean(ready), 'gate_states': ready['gates'],
                    'gates': gates, 'health': min((m['health'] for m in live), default=None),
                    'health_at': max((m['updated_at'] for m in live), default=None),
                    'decay': 'DECAY' if any(m['decay'] == 'DECAY' for m in live) else ('WATCH' if any(m['decay'] == 'WATCH' for m in live) else None),
                    'pnl_today': str(today), 'mode_effective': settings.mode_of(db, dict(r)), 'next_action': ready['next_step']})
    return [store.clean(x) for x in out]


def detail(db, strategy_id) -> dict:
    c = _case(db, strategy_id)
    versions = [store.clean(v) for v in db.execute('SELECT v.*, d.hash AS definition_hash, d.kind AS definition_kind, d.layers FROM cfg_strategy_versions v '
                                                   'LEFT JOIN si_definitions d ON d.strategy_version_id=v.id WHERE v.strategy_id=%s ORDER BY v.number DESC',
                                                   (str(strategy_id),)).fetchall()]
    deps = [store.clean(d) for d in db.execute("""SELECT d.id, d.mode, d.status, d.pilot, d.strategy_version_id, d.weight, i.symbol, a.code AS account_code,
                                                         m.health, m.decay, m.metrics, m.trades
                                                  FROM cfg_deployments d JOIN cfg_instruments i ON i.id=d.instrument_id JOIN cfg_accounts a ON a.id=d.account_id
                                                  LEFT JOIN si_live_metrics m ON m.deployment_id=d.id WHERE d.strategy_id=%s ORDER BY d.status, i.symbol""",
                                               (str(strategy_id),)).fetchall()]
    runs = [store.clean(r) for r in db.execute('SELECT id, kind, strategy_version_id, backtest_id, inputs_hash, created_by, created_at, result FROM si_runs '
                                               'WHERE strategy_id=%s ORDER BY created_at DESC LIMIT 30', (str(strategy_id),)).fetchall()]
    backtests = [store.clean(b) for b in db.execute('SELECT b.id, b.strategy_version_id, b.timeframe, b.broker_symbol, b.range_from, b.range_to, b.metrics, b.created_at '
                                                    'FROM tr_backtests b JOIN cfg_strategy_versions v ON v.id=b.strategy_version_id WHERE v.strategy_id=%s '
                                                    'ORDER BY b.created_at DESC LIMIT 20', (str(strategy_id),)).fetchall()]
    gates = [store.clean(g) for g in db.execute('SELECT DISTINCT ON (gate) * FROM si_gate_results WHERE strategy_id=%s ORDER BY gate, at DESC',
                                                (str(strategy_id),)).fetchall()]
    history = [store.clean(e) for e in db.execute('SELECT * FROM si_case_events WHERE strategy_id=%s ORDER BY at DESC LIMIT 200', (str(strategy_id),)).fetchall()]
    from . import evidence, readiness
    ready = readiness.answer(db, strategy_id, c)
    for v in versions:   # T6: an approval is shown with what was stored with it; nothing is inferred
        v['approval_record'] = (None if v['state'] != 'APPROVED' and not v.get('approved_at') else
                                'evidence stored with the approval' if v.get('evidence') else
                                'approved by exception: ' + str(v['approval_exception']) if v.get('approval_exception') else
                                'no evidence snapshot was stored with this approval')
    return {**store.clean(c), 'observed_stage': observed_stage(db, strategy_id), 'mode_effective': settings.mode_of(db, c),
            'versions': versions, 'deployments': deps, 'runs': runs, 'backtests': backtests, 'gates': gates, 'history': history,
            'readiness': store.clean(ready), 'gate_states': ready['gates'], 'records_differ': ready['records_differ'],
            'paper_runs': evidence.paper_runs(db, strategy_id), 'next_action': ready['next_step']}


class CaseIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    hypothesis: str | None = Field(default=None, max_length=2000)
    expected_regime: str | None = Field(default=None, max_length=500)
    failure_condition: str | None = Field(default=None, max_length=1000)
    owner: str | None = Field(default=None, max_length=80)
    mode: Literal['RETAIL', 'PROFESSIONAL', 'INSTITUTIONAL', ''] | None = None
    box_type: Literal['', 'WHITE', 'BLACK'] | None = None
    algo_id: str | None = Field(default=None, max_length=80)
    allowed_regimes: list[str] | None = None
    tags: list[str] | None = None
    reason: str = Field(min_length=5, max_length=500)


def update(actor: str, strategy_id: UUID, data: CaseIn) -> dict:
    with store.transaction('write') as db:
        before = _case(db, strategy_id, lock=True)
        sets = {k: v for k, v in data.model_dump(exclude={'reason'}).items() if v is not None}
        if 'mode' in sets and sets['mode'] == '':
            sets['mode'] = None
        if 'allowed_regimes' in sets:
            sets['allowed_regimes'] = Jsonb(sets['allowed_regimes'])
        if not sets:
            raise HTTPException(422, 'Nothing to change.')
        cols = ', '.join(f'{k}=%s' for k in sets)
        db.execute(f'UPDATE si_cases SET {cols}, version=version+1, updated_at=now() WHERE strategy_id=%s', [*sets.values(), str(strategy_id)])
        after = _case(db, strategy_id)
        kind = 'COMPLIANCE' if {'box_type', 'algo_id'} & set(sets) else ('REGIME' if 'allowed_regimes' in sets else 'NOTE')
        event(db, strategy_id, kind, actor, data.reason, data={k: (v if not isinstance(v, Jsonb) else v.obj) for k, v in sets.items()})
        store.audit(db, actor, 'UPDATE_STRATEGY_CASE', 'si_case', strategy_id, store.clean(before), store.clean(after), data.reason)
        return store.clean(after)


class MoveIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    to_stage: Literal['IDEA', 'DRAFT', 'RESEARCH', 'VALIDATED', 'PAPER', 'PILOT', 'LIVE', 'PAUSED', 'RETIRED']
    reason: str = Field(min_length=5, max_length=500)


def move(actor: str, strategy_id: UUID, data: MoveIn, can_approve: bool) -> dict:
    """Forward moves need the entry gates of every stage passed over (or an unexpired waiver); backward moves, PAUSED and
    RETIRED need only a reason. LIVE in a four-eyes mode needs an approver other than the person who moved it to PILOT."""
    from . import gates
    with store.transaction('write') as db:
        c = _case(db, strategy_id, lock=True)
        cur, to = c['stage'], data.to_stage
        if cur == to:
            raise HTTPException(409, f'The case is already {to}.')
        if cur == 'RETIRED':
            raise HTTPException(409, 'A retired case stays retired; copy the strategy to start again.')
        base = ORDER['VALIDATED'] if cur == 'PAUSED' else ORDER.get(cur, 0)   # a paused case re-enters through the run gates
        forward = to in ORDER and ORDER[to] > base
        results = []
        if forward:
            need = [g for s, i in ORDER.items() if base < i <= ORDER[to] for g in ENTRY_GATES.get(s, [])]
            for g in need:
                r = gates.evaluate(db, strategy_id, g, actor)
                if not r['passed'] and not gates.waived(db, strategy_id, g):
                    failing = '; '.join(f"{x['name']}: {x['detail']}" for x in r['checks'] if not x['passed'])[:600]
                    raise HTTPException(409, f'Gate {g} is not passed ({failing}). Fix it, or record a waiver where your mode allows.')
                results.append(r)
            if to == 'LIVE':
                if not can_approve:
                    raise HTTPException(403, 'Moving a strategy to LIVE needs a Risk approver.')
                t = settings.thresholds(db, settings.mode_of(db, c))
                if t.get('four_eyes'):
                    last = db.execute("SELECT actor FROM si_case_events WHERE strategy_id=%s AND kind='STAGE' AND to_stage='PILOT' ORDER BY at DESC LIMIT 1",
                                      (str(strategy_id),)).fetchone()
                    if last and last['actor'] == actor:
                        raise HTTPException(409, 'Four-eyes: the person who moved it to PILOT cannot also approve LIVE.')
        db.execute('UPDATE si_cases SET stage=%s, version=version+1, updated_at=now() WHERE strategy_id=%s', (to, str(strategy_id)))
        if to == 'LIVE':
            from . import evidence
            cand = evidence.candidate(db, strategy_id, 'G6', c)   # the version that was approved and piloted, not "the latest"
            latest = cand and db.execute('SELECT hash FROM si_definitions WHERE strategy_version_id=%s', (cand['version_id'],)).fetchone()
            if latest:
                db.execute('UPDATE si_cases SET logic_hash=%s WHERE strategy_id=%s', (latest['hash'], str(strategy_id)))
        event(db, strategy_id, 'STAGE', actor, data.reason, from_stage=cur, to_stage=to, data={'gates': [r['gate'] for r in results]})
        store.audit(db, actor, 'MOVE_STRATEGY_CASE', 'si_case', strategy_id, {'stage': cur}, {'stage': to}, data.reason)
        return {'strategy_id': str(strategy_id), 'from': cur, 'to': to, 'gates': results}


class WaiverIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    gate: Literal['G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6']
    days: int = Field(default=14, ge=1, le=90)
    reason: str = Field(min_length=10, max_length=1000)


def waive(actor: str, strategy_id: UUID, data: WaiverIn) -> dict:
    with store.transaction('write') as db:
        c = _case(db, strategy_id)
        cfg = settings.get(db)
        mode = settings.mode_of(db, c)
        if mode not in cfg['waivers']['modes']:
            raise HTTPException(409, f'Waivers are not allowed in {mode.lower()} mode (Strategy settings › waivers).')
        if data.days > int(cfg['waivers']['max_days']):
            raise HTTPException(422, f"A waiver lasts at most {cfg['waivers']['max_days']} days.")
        if data.gate == 'G6':
            raise HTTPException(409, 'The live approval (G6) cannot be waived.')
        until = datetime.now(timezone.utc) + timedelta(days=data.days)
        from . import evidence
        cand = evidence.candidate(db, strategy_id, data.gate, c)   # 1.49.0: a waiver belongs to the version it was given for
        scope = {'version_id': cand['version_id'], 'version_number': cand['number']} if cand and data.gate != 'G0' else {}
        event(db, strategy_id, 'WAIVER', actor, data.reason, gate=data.gate, data={'until': until.isoformat(), **scope})
        store.audit(db, actor, 'WAIVE_STRATEGY_GATE', 'si_case', strategy_id, None, {'gate': data.gate, 'until': until.isoformat(), **scope}, data.reason)
        return {'gate': data.gate, 'until': until.isoformat(), **scope}


class CandidateIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version_id: UUID | None = None            # None = by rule (research gates: the latest version; promotion gates: the latest approved)
    paper_deployment_id: UUID | None = None   # None = by rule (the only activated Paper run of the candidate)
    reason: str = Field(min_length=5, max_length=500)


def set_candidate(actor: str, strategy_id: UUID, data: CandidateIn) -> dict:
    """Name the version a case is promoting and the Paper run that is its record, or return both to the rule. The run must
    be a Paper run of that very version. Changes nothing else: no version, deployment, gate result or stage."""
    from . import evidence, readiness
    with store.transaction('write') as db:
        before = _case(db, strategy_id, lock=True)
        sid = str(strategy_id)
        if data.version_id:
            v = db.execute('SELECT number, state FROM cfg_strategy_versions WHERE id=%s AND strategy_id=%s', (str(data.version_id), sid)).fetchone()
            if not v:
                raise HTTPException(422, 'That version does not belong to this strategy.')
            if v['state'] == 'RETIRED':
                raise HTTPException(422, f"v{v['number']} is retired and cannot be the candidate.")
        db.execute('UPDATE si_cases SET candidate_version_id=%s, paper_deployment_id=NULL, version=version+1, updated_at=now() WHERE strategy_id=%s',
                   (str(data.version_id) if data.version_id else None, sid))
        after = _case(db, strategy_id)
        if data.paper_deployment_id:
            cand = evidence.candidate(db, sid, 'G4', after)
            run = next((r for r in evidence.paper_runs(db, sid) if r['deployment_id'] == str(data.paper_deployment_id)), None)
            if not run:
                raise HTTPException(422, 'That is not a Paper run of this strategy (a shadow run or an ended run is no record).')
            if not cand or run['version_id'] != cand['version_id']:
                raise HTTPException(422, f"That Paper run is of v{run['version_number']}; the candidate is "
                                         f"{'v' + str(cand['number']) if cand else 'not set'}. Name the version first, or a run of the candidate.")
            db.execute('UPDATE si_cases SET paper_deployment_id=%s WHERE strategy_id=%s', (str(data.paper_deployment_id), sid))
            after = _case(db, strategy_id)
        names = {'candidate_version_id': str(data.version_id) if data.version_id else None,
                 'paper_deployment_id': str(data.paper_deployment_id) if data.paper_deployment_id else None}
        event(db, strategy_id, 'CANDIDATE', actor, data.reason, data=names)
        store.audit(db, actor, 'SET_STRATEGY_CANDIDATE', 'si_case', strategy_id,
                    {'candidate_version_id': before.get('candidate_version_id'), 'paper_deployment_id': before.get('paper_deployment_id')}, names, data.reason)
        return store.clean(readiness.answer(db, strategy_id, after))


def history(db, strategy_id, limit: int = 200) -> list[dict]:
    return [store.clean(e) for e in db.execute('SELECT * FROM si_case_events WHERE strategy_id=%s ORDER BY at DESC LIMIT %s', (str(strategy_id), limit)).fetchall()]
