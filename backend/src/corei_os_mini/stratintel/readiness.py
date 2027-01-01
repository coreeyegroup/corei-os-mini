"""One readiness answer per strategy (1.49.0, Part 3C: N7, T4, D3, D8, D9, T2, T3, T6, T9, T12): the state, the next
step and the reasons, computed once on the server from the exact candidate's records and shown word for word by the
Strategy book, Strategies & evidence, Strategy Studio and the desks.

Why it exists: three screens gave three next steps for one strategy; a paused, losing Paper run read "Promote to pilot";
"0 of 7 gates passed" did not tell never evaluated from failed; operational health stood alone, without its date and
without the result after costs; "Records differ" did not say what differed.
Purpose: answer(db, strategy_id) → {state, label, run, verdict, next_step, action, reasons, candidate, record, gates,
records_differ, also, limited}; listing(db) → every strategy's answer plus one line about what is running;
gate_states(db, strategy_id, case) → per gate: NEVER, PASSED, FAILED, EXPIRED or WAIVED with who, when and for which
version; differ(db, case, observed) → the named difference between the case stage and the records.
States (label): Retired · Live · Pilot active / paused · Paper proposed / active / paused with the verdict Paper evidence
incomplete / Review paper results / Ready for Pilot · Version approved · Validated, Research, Draft, Idea (case stage).
Must never: change any record (it only reads); call a measure that was never taken a pass or a value; upgrade a case
from a label; show a stored gate result of another version as the current one; approve, activate or move anything.
Dependencies: stratintel.evidence / gates / cases / settings, access.context. Consumers: stratintel.cases (listing,
detail), stratintel_api (/readiness), trading.workspace_control (desk), the four screens.
Architectural position: Stage 4 governance, read side.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import settings

LABELS = {'RETIRED': 'Retired', 'LIVE': 'Live', 'PILOT': 'Pilot', 'READY_FOR_PILOT': 'Ready for Pilot', 'REVIEW_PAPER': 'Review paper results',
          'PAPER_INCOMPLETE': 'Paper evidence incomplete', 'VERSION_APPROVED': 'Version approved', 'VALIDATED': 'Validated', 'RESEARCH': 'Research',
          'DRAFT': 'Draft', 'IDEA': 'Idea', 'PAUSED': 'Paused'}
GATE_LABELS = {'NEVER': 'never evaluated', 'PASSED': 'passed', 'FAILED': 'failed', 'EXPIRED': 'expired', 'WAIVED': 'waived'}
RESEARCH_NEXT = {'IDEA': 'Write the hypothesis, expected regime and failure condition (gate G0).',
                 'DRAFT': 'Build a version and run a backtest with costs (gate G1, then G2).',
                 'RESEARCH': 'Run the robustness and regime tests (gates G2 and G3).',
                 'VALIDATED': 'Approve a version (Strategies & evidence), then deploy it on paper.'}


def _when(ts) -> str:
    if not ts:
        return 'no date'
    if isinstance(ts, str):
        ts = datetime.fromisoformat(ts)
    return ts.strftime('%d %b %Y %H:%M UTC')


def gate_states(db, strategy_id, case: dict) -> dict[str, dict]:
    """Per gate: the latest stored result read against today's candidate. NEVER = nothing stored. EXPIRED = stored for
    another version or another logic, or older than revalidate_days. WAIVED = not passed and a waiver is in force."""
    from . import evidence as ev, gates
    sid = str(strategy_id)
    valid = int(settings.get(db)['revalidate_days'])
    rows = {r['gate']: dict(r) for r in db.execute('SELECT DISTINCT ON (gate) * FROM si_gate_results WHERE strategy_id=%s ORDER BY gate, at DESC', (sid,)).fetchall()}
    cands = {'R': ev.candidate(db, sid, 'G1', case), 'P': ev.candidate(db, sid, 'G4', case)}
    now = datetime.now(timezone.utc)
    out = {}
    for g in gates.GATES:
        r, cur = rows.get(g), cands['R' if g in ev.RESEARCH_GATES else 'P']
        item = {'gate': g, 'name': gates.NAMES[g], 'state': 'NEVER', 'text': 'Never evaluated', 'passed': None, 'at': None, 'by': None,
                'for_version': None, 'failing': [], 'waiver': None}
        if r:
            judged = (r.get('evidence') or {}).get('candidate') or {}
            age = (now - r['at']).days
            item |= {'passed': r['passed'], 'at': r['at'].isoformat(), 'by': r['evaluated_by'], 'for_version': judged.get('number'),
                     'failing': [f"{x['name']}: {x['detail']}" for x in (r['checks'] or []) if not x.get('passed')][:6]}
            who = f"{_when(r['at'])} by {r['evaluated_by']}" + (f" for v{judged['number']}" if judged.get('number') else ' (candidate not recorded: before 1.49.0)')
            if g != 'G0' and r.get('candidate_version_id') and cur and str(r['candidate_version_id']) != cur['version_id']:
                item |= {'state': 'EXPIRED', 'text': f"Expired: evaluated {who}; the candidate is now v{cur['number']}"}
            elif g != 'G0' and judged.get('logic_hash') and cur and judged['logic_hash'] != cur['logic_hash']:
                item |= {'state': 'EXPIRED', 'text': f"Expired: evaluated {who}; the version's logic changed since"}
            elif age > valid:
                item |= {'state': 'EXPIRED', 'text': f'Expired: evaluated {who}, {age} days ago (a result is current for {valid} days)'}
            else:
                item |= {'state': 'PASSED' if r['passed'] else 'FAILED', 'text': f"{'Passed' if r['passed'] else 'Failed'}: evaluated {who}"}
        if item['state'] != 'PASSED':
            w = gates.waiver(db, sid, g, case)
            if w:
                item |= {'state': 'WAIVED', 'waiver': w,
                         'text': f"Waived by {w['by']} until {_when(w['until'])} for {w['scope']}: {w['reason']}" + (f" ({item['text']})" if r else ' (never evaluated)')}
        out[g] = item
    return out


def differ(db, case: dict, observed: str) -> dict | None:
    """What exactly differs between the case stage and what the records show (T9)."""
    stage = case['stage']
    if observed == stage or stage == 'RETIRED':
        return None
    if observed == 'PAUSED':
        r = db.execute("SELECT count(*) AS n, max(updated_at) AS last FROM cfg_deployments WHERE strategy_id=%s AND status='PAUSED'", (str(case['strategy_id']),)).fetchone()
        text = f"Case stage {stage.title()}; no run is active: {r['n']} run(s) paused (last change {_when(r['last'])})"
    else:
        text = f"Case stage {stage.title()}; the records show {observed.title()}"
    return {'case': stage, 'records': observed, 'text': text}


def _run_state(runs: list[dict]) -> str:
    if any(r['status'] == 'ACTIVE' for r in runs):
        return 'ACTIVE'
    return 'PAUSED' if any(r['status'] == 'PAUSED' for r in runs) else 'PROPOSED'


def answer(db, strategy_id, case: dict | None = None) -> dict:
    from ..access import context
    from . import cases, evidence as ev, gates
    sid = str(strategy_id)
    c = case or cases._case(db, sid)
    mode = settings.mode_of(db, c)
    cfg = settings.get(db)
    observed = cases.observed_stage(db, sid)
    cand = ev.candidate(db, sid, 'G4', c)
    out = {'strategy_id': sid, 'code': c.get('code'), 'stage': c['stage'], 'observed_stage': observed, 'mode': mode, 'candidate': ev.public(cand),
           'run': None, 'verdict': None, 'record': None, 'reasons': [], 'action': None, 'gates': gate_states(db, sid, c),
           'records_differ': differ(db, c, observed), 'limited': bool(context.accounts()),
           'also': ['A real-money activation keeps its own checks (account, instrument, order sending, kill switch).',
                    ('A broker activation before Pilot or Live is refused' if cfg['enforce_live_gates'].get(mode) else
                     'A broker activation before Pilot or Live only records a warning') + f' in {mode.lower()} mode.']
           + (['Four-eyes applies to the Live approval in this mode.'] if cfg['thresholds'][mode].get('four_eyes') else [])}

    def finish(state: str, label: str, next_step: str, **more) -> dict:
        return out | {'state': state, 'label': label, 'next_step': next_step} | more

    if c['stage'] == 'RETIRED' or c.get('strategy_status') in ('RETIRED', 'ARCHIVED') or observed == 'RETIRED':
        return finish('RETIRED', LABELS['RETIRED'], 'Retired: evidence kept for reference.')
    broker = [dict(r) for r in db.execute("SELECT status, pilot FROM cfg_deployments WHERE strategy_id=%s AND mode='BROKER' AND status IN ('ACTIVE', 'PAUSED')",
                                          (sid,)).fetchall()]
    live = [r for r in broker if not r['pilot']]
    if any(r['status'] == 'ACTIVE' for r in live) or (c['stage'] == 'LIVE' and live):
        bad = db.execute("SELECT 1 FROM si_live_metrics m JOIN cfg_deployments d ON d.id=m.deployment_id WHERE m.strategy_id=%s AND d.status='ACTIVE' "
                         "AND (m.decay='DECAY' OR m.health < %s) LIMIT 1", (sid, int(cfg['health']['warn_below']))).fetchone()
        return finish('LIVE', LABELS['LIVE'] + ('' if any(r['status'] == 'ACTIVE' for r in live) else ' · paused'),
                      'Review the decay and health alarms.' if bad else 'Running: watch health, decay and the challenger.')
    if cand is None:
        st = c['stage'] if c['stage'] in ('IDEA', 'DRAFT') else 'IDEA'
        return finish(st, LABELS[st], RESEARCH_NEXT[st])
    pilots = [r for r in broker if r['pilot']]
    if pilots:
        g5, g6 = gates.assess(db, sid, 'G5', c), gates.assess(db, sid, 'G6', c)
        failing = [x for x in g5['checks'] + g6['checks'] if not x['passed']]
        run = _run_state(pilots)
        return finish('PILOT', f"Pilot {run.lower()}" + (' · ready for the Live approval' if not failing else ' · pilot evidence incomplete'),
                      'Approve live: move the case to Live (a Risk approver; gates G5 and G6 are evaluated again at the move).' if not failing
                      else f"Pilot record incomplete: {failing[0]['name']}: {failing[0]['detail']}.",
                      run={'state': run, 'kind': 'PILOT'}, reasons=[f"{x['name']}: {x['detail']}" for x in failing],
                      action=None if failing else {'method': 'POST', 'route': '/api/strategy-intel/cases/{strategy_id}/move', 'to_stage': 'LIVE'})
    paper = ev.paper_runs(db, sid)
    if paper:
        g4 = gates.assess(db, sid, 'G4', c)
        mine = [r for r in paper if r['version_id'] == cand['version_id']]
        run = _run_state(mine or paper)
        failing = [x for x in g4['checks'] if not x['passed']]
        bad_result = [x for x in failing if x.get('kind') == 'RESULT' and x.get('measured')]
        rec = g4['evidence'].get('records') or {}
        record = None
        if rec.get('paper_deployment_id'):
            record = {'deployment_id': rec['paper_deployment_id'], 'account': rec['account'], 'book': rec['book'], 'symbol': rec['symbol'],
                      'timeframe': rec['timeframe'], 'status': rec['status'], 'chosen': rec['chosen'], 'active_days': rec['active_days'],
                      'performance': rec['performance'], 'health': rec['health'], 'decay': rec['decay'], 'measured_at': rec['measured_at'],
                      'needs': g4['evidence'].get('thresholds') or {}}
        base = {'run': {'state': run, 'kind': 'PAPER', 'of_candidate': bool(mine)}, 'record': record,
                'reasons': [f"{x['name']}: {x['detail']}" for x in failing]}
        paused = ' The run is paused: resume it to go on building the record.' if run == 'PAUSED' else ''
        if not failing:
            return finish('READY_FOR_PILOT', f"Paper {run.lower()} · {LABELS['READY_FOR_PILOT']}",
                          f"Ready for Pilot: move the case to Pilot (Strategy book › the case › Move). Gate G4 is evaluated again at the move for v{cand['number']}.",
                          verdict='READY_FOR_PILOT', action={'method': 'POST', 'route': '/api/strategy-intel/cases/{strategy_id}/move', 'to_stage': 'PILOT'}, **base)
        if bad_result:
            first = bad_result[0]
            return finish('REVIEW_PAPER', f"Paper {run.lower()} · {LABELS['REVIEW_PAPER']}",
                          f"Review the paper results ({first['name']}: {first['detail']}). Then resume the run to extend the record, send the case "
                          'back to Research, or retire it.', verdict='REVIEW_PAPER', **base)
        first = failing[0]
        return finish('PAPER_INCOMPLETE', f"Paper {run.lower()} · {LABELS['PAPER_INCOMPLETE']}",
                      f"Paper record incomplete ({first['name']}: {first['detail']}).{paused}", verdict='PAPER_INCOMPLETE', **base)
    if cand['state'] == 'APPROVED':
        return finish('VERSION_APPROVED', LABELS['VERSION_APPROVED'],
                      f"Deploy v{cand['number']} on paper and activate it: My Workspaces › desk, or Strategies › Deployments (Paper needs no gate).")
    st = c['stage'] if c['stage'] in RESEARCH_NEXT else ('RESEARCH' if observed == 'RESEARCH' else 'DRAFT')
    return finish(st, LABELS[st], RESEARCH_NEXT[st])


def runs_line(db) -> dict:
    """One sentence about what is running, from the run records only (the worker's own heartbeat is Part 4)."""
    r = db.execute("""SELECT count(*) FILTER (WHERE status='ACTIVE') AS active, count(*) FILTER (WHERE status='PAUSED') AS paused,
                             count(*) FILTER (WHERE status='PROPOSED') AS proposed FROM cfg_deployments""").fetchone()
    last = db.execute("SELECT max(created_at) AS at FROM tr_signals WHERE source='RUNTIME'").fetchone()['at']
    text = f"{r['active']} run(s) active, {r['paused']} paused, {r['proposed']} proposed. Last strategy signal: {_when(last) if last else 'none yet'}."
    if not r['active'] and r['paused']:
        text += ' Nothing is evaluated while every run is paused: resume a run in Strategies › Runtime.'
    return {'active': r['active'], 'paused': r['paused'], 'proposed': r['proposed'], 'last_signal': last.isoformat() if last else None, 'text': text}


def listing(db, include_archived: bool = False) -> dict:
    from . import cases
    cases.ensure(db)
    rows = db.execute("""SELECT c.*, s.code, s.name, s.status AS strategy_status, s.applies_to FROM si_cases c JOIN cfg_strategies s ON s.id=c.strategy_id
                         WHERE %s OR s.status <> 'ARCHIVED' ORDER BY s.code""", (include_archived,)).fetchall()
    return {'items': {str(r['strategy_id']): answer(db, r['strategy_id'], dict(r)) for r in rows}, 'runs': runs_line(db),
            'gate_words': GATE_LABELS}
