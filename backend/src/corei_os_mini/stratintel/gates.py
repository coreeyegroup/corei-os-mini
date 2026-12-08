"""Stage gates G0–G6 (1.30.0, SI-6/SI-11/SI-26): one engine decides whether a strategy case may move forward.

Why it exists: "ready" was judged in four places (evidence profile, LIVE readiness, the readiness engine, validation
stages) with different words. Leading platforms gate each stage with measured criteria (WorldQuant admission tests,
walk-forward robustness ratings, paper records, SEBI algo approval). Each gate here lists its checks with the value,
the threshold of the case's mode and the reason, stores the result, and can be waived (where the mode allows) for a
limited time with a reason. G6 (live approval) cannot be waived.
Purpose: evaluate(db, strategy_id, gate, actor) → {gate, passed, checks}; evaluate_all; waived(db, strategy_id, gate);
live_activation_problem(db, deployment) (used by strategy_registry before a BROKER activation, enforced per mode).
Must never: pass a gate on a missing measure where the mode requires it (missing = failed, with what to run); change
any record other than the gate result and the case history.
Dependencies: stratintel.settings / research / definitions / cases. Consumers: stratintel.cases (move),
strategy_registry.activation_policy_problem, stratintel_api.
Architectural position: Stage 4 governance.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from psycopg.types.json import Jsonb

from ..trading.common import D
from . import settings

GATES = ('G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6')
NAMES = {'G0': 'Idea recorded', 'G1': 'Definition valid', 'G2': 'Research evidence', 'G3': 'Robustness', 'G4': 'Paper record',
         'G5': 'Pilot and compliance', 'G6': 'Live approval'}


def _c(name: str, passed: bool, detail: str, value=None, threshold=None) -> dict:
    return {'name': name, 'passed': bool(passed), 'detail': detail, 'value': None if value is None else str(value),
            'threshold': None if threshold is None else str(threshold)}


def _days_since(ts) -> int:
    return (datetime.now(timezone.utc) - ts).days if ts else 0


def checks(db, strategy_id, gate: str) -> list[dict]:
    from . import cases, research
    c = cases._case(db, strategy_id)
    mode = settings.mode_of(db, c)
    t = settings.thresholds(db, mode)
    sid = str(strategy_id)
    if gate == 'G0':
        return [_c('hypothesis', bool(c['hypothesis'].strip()), 'why this should make money' if not c['hypothesis'].strip() else 'recorded'),
                _c('expected regime', bool(c['expected_regime'].strip()), 'when it should work' if not c['expected_regime'].strip() else 'recorded'),
                _c('failure condition', bool(c['failure_condition'].strip()), 'what would prove it wrong' if not c['failure_condition'].strip() else 'recorded')]
    if gate == 'G1':
        v = db.execute('SELECT v.*, d.layers FROM cfg_strategy_versions v LEFT JOIN si_definitions d ON d.strategy_version_id=v.id '
                       "WHERE v.strategy_id=%s AND v.state <> 'RETIRED' ORDER BY v.number DESC LIMIT 1", (sid,)).fetchone()
        if not v:
            return [_c('a version', False, 'build a version in the Builder')]
        from . import definitions
        problems = definitions.validate(v['layers'] or definitions.build(db, dict(v)))
        return [_c('a version', True, f"v{v['number']} ({v['algorithm']})"),
                _c('definition valid', not problems, '; '.join(problems) or 'all five layers present, parameters valid')]
    if gate == 'G2':
        bt = db.execute('SELECT b.* FROM tr_backtests b JOIN cfg_strategy_versions v ON v.id=b.strategy_version_id WHERE v.strategy_id=%s '
                        'ORDER BY b.created_at DESC LIMIT 1', (sid,)).fetchone()
        if not bt:
            return [_c('a backtest', False, 'run a backtest of a version (Backtest tab)')]
        m, s = bt['metrics'] or {}, bt['settings'] or {}
        days = (bt['range_to'] - bt['range_from']).days
        costs = s.get('cost_model') == 'SCHEDULE' or D(s.get('commission_per_lot', 0)) > 0 or int(s.get('spread_ticks', 0)) > 0 \
            or s.get('slippage_model') not in (None, 'NONE') or s.get('fill_model') == 'RECORDED_SPREAD'
        out = [_c('trades', (m.get('trades') or 0) >= int(t['min_trades']), f"{m.get('trades')} trades", m.get('trades'), t['min_trades']),
               _c('data window (days)', days >= int(t['min_days']), f'{days} days of history', days, t['min_days']),
               _c('profit after costs', D(m.get('net_pnl')) > 0, f"net {m.get('net_pnl')}", m.get('net_pnl'), '> 0')]
        # 1.31.0 (U1): the backtest must have run the logic the version holds now (a draft edited after its backtest is untested)
        if bt['strategy_version_id']:
            from ..studio import definition as sdef
            ver = db.execute('SELECT * FROM cfg_strategy_versions WHERE id=%s', (str(bt['strategy_version_id']),)).fetchone()
            if ver:
                same = sdef.tested_hash(db, dict(bt), sid) == sdef.logic_hash(db, dict(ver))
                out.append(_c('tested logic is the current logic', same, 'the backtest ran this logic' if same else
                              'the version changed after this backtest: run the backtest again'))
        if t.get('require_costs'):
            out.append(_c('costs modelled', costs, 'spread, commission, slippage or the fee schedule' if costs else
                          'the backtest has no costs: add spread, commission, slippage or the fee schedule'))
        return out
    if gate == 'G3':
        rob = db.execute("SELECT result FROM si_runs WHERE kind='ROBUSTNESS' AND strategy_id=%s ORDER BY created_at DESC LIMIT 1", (sid,)).fetchone()
        if not rob:
            return [_c('robustness run', False, 'run Robustness on the latest backtest')]
        r = rob['result']
        parts = r.get('parts') or {}
        tr = db.execute("SELECT count(*) FILTER (WHERE trial) AS n FROM studio_research_jobs WHERE strategy_id=%s", (sid,)).fetchone()
        info = _c('research trials counted', True, f"{tr['n'] if tr else 0} trials in the research log (the deflated Sharpe accounts for them)")
        out = [_c('robustness score', int(r['score']) >= int(t['robustness_min']), f"{r['score']} / 100", r['score'], t['robustness_min'])]
        for key, label, rule in (('pbo_max', 'probability of overfitting', lambda v, th: D(v) <= D(th)),
                                 ('dsr_min', 'deflated Sharpe', lambda v, th: D(v) >= D(th)),
                                 ('wfe_min', 'walk-forward efficiency %', lambda v, th: D(v) >= D(th))):
            th = t.get(key)
            if th in (None, ''):
                continue
            part = parts.get({'pbo_max': 'pbo', 'dsr_min': 'dsr', 'wfe_min': 'wfe'}[key])
            v = part and part.get({'pbo_max': 'pbo', 'dsr_min': 'dsr', 'wfe_min': 'efficiency_pct'}[key])
            if v is None:
                out.append(_c(label, False, 'not measured: run Optimise with walk-forward on this rule and source, then Robustness again', None, th))
            else:
                out.append(_c(label, rule(v, th), f'{v}', v, th))
        if t.get('corr_refuse'):
            lb = {x['strategy_id']: x for x in research.leaderboard(db)['items']}
            mine = lb.get(sid)
            corr = mine and mine.get('max_corr_to_live')
            out.append(_c('correlation to live strategies', corr is None or D(corr) < D(t['corr_refuse']),
                          'no overlap with live strategies' if corr is None else f'{corr}', corr, t['corr_refuse']))
        out.append(info)
        return out
    if gate == 'G4':
        paper = db.execute("SELECT d.id, d.activated_at, d.status, m.decay, m.health FROM cfg_deployments d LEFT JOIN si_live_metrics m ON m.deployment_id=d.id "
                           "WHERE d.strategy_id=%s AND d.mode='PAPER' AND d.activated_at IS NOT NULL ORDER BY d.activated_at LIMIT 1", (sid,)).fetchone()
        if not paper:
            return [_c('paper deployment', False, 'deploy a version on paper and activate it')]
        days = _days_since(paper['activated_at'])
        return [_c('paper days', days >= int(t['paper_days']), f'{days} days on paper', days, t['paper_days']),
                _c('no edge decay', paper['decay'] != 'DECAY', f"decay {paper['decay'] or 'not measured yet'}"),
                _c('health', paper['health'] is None or paper['health'] >= int(settings.get(db)['health']['warn_below']),
                   f"health {paper['health'] if paper['health'] is not None else 'not measured yet'}")]
    if gate == 'G5':
        out = []
        need = int(t['pilot_days'])
        if need:
            pilot = db.execute("SELECT d.activated_at, m.shortfall FROM cfg_deployments d LEFT JOIN si_live_metrics m ON m.deployment_id=d.id "
                               "WHERE d.strategy_id=%s AND d.mode='BROKER' AND d.pilot IS NOT NULL AND d.activated_at IS NOT NULL ORDER BY d.activated_at LIMIT 1",
                               (sid,)).fetchone()
            days = _days_since(pilot['activated_at']) if pilot else 0
            out.append(_c('pilot days', days >= need, f'{days} days at pilot size' if pilot else 'no pilot deployment yet', days, need))
            if pilot and pilot['shortfall']:
                within = pilot['shortfall'].get('within', True)
                out.append(_c('live vs backtest', within, pilot['shortfall'].get('detail', 'implementation shortfall')))
        else:
            out.append(_c('pilot', True, f'no pilot stage in {mode.lower()} mode'))
        india = db.execute("""SELECT 1 FROM cfg_deployments d JOIN cfg_accounts a ON a.id=d.account_id JOIN cfg_connections cn ON cn.id=a.connection_id
                              LEFT JOIN cfg_providers p ON p.id=cn.provider_id WHERE d.strategy_id=%s AND d.mode='BROKER'
                              AND (lower(coalesce(p.code, '')) LIKE '%%upstox%%' OR lower(coalesce(p.name, '')) LIKE '%%upstox%%') LIMIT 1""", (sid,)).fetchone()
        if india and settings.get(db)['compliance']['require_box_type_for_api']:
            out.append(_c('algo type (white / black box)', bool(c['box_type']), c['box_type'] or 'set it on the strategy case (SEBI retail algo framework)'))
            if c['box_type'] == 'BLACK':
                out.append(_c('exchange algo ID', bool(c['algo_id']), c['algo_id'] or 'record the exchange-approved algo ID'))
                latest = db.execute("SELECT d.hash FROM cfg_strategy_versions v JOIN si_definitions d ON d.strategy_version_id=v.id "
                                    "WHERE v.strategy_id=%s AND v.state='APPROVED' ORDER BY v.number DESC LIMIT 1", (sid,)).fetchone()
                if c['logic_hash'] and latest and latest['hash'] != c['logic_hash']:
                    out.append(_c('logic unchanged since approval', False, 'the logic changed: re-register the algo with the exchange, then update the algo ID'))
        return out
    if gate == 'G6':
        v = db.execute("SELECT number, approved_by FROM cfg_strategy_versions WHERE strategy_id=%s AND state='APPROVED' ORDER BY number DESC LIMIT 1",
                       (sid,)).fetchone()
        return [_c('approved version', bool(v), f"v{v['number']} approved by {v['approved_by']}" if v else 'approve a version (Strategies & evidence)'),
                _c('four-eyes', True, 'checked when the case moves to LIVE' if t.get('four_eyes') else f'not required in {mode.lower()} mode')]
    raise ValueError(gate)


def evaluate(db, strategy_id, gate: str, actor: str) -> dict:
    cs = checks(db, strategy_id, gate)
    passed = all(x['passed'] for x in cs)
    from . import cases
    mode = settings.mode_of(db, cases._case(db, strategy_id))
    db.execute('INSERT INTO si_gate_results(id, strategy_id, gate, passed, checks, mode, evaluated_by) VALUES (%s,%s,%s,%s,%s,%s,%s)',
               (uuid4(), str(strategy_id), gate, passed, Jsonb(cs), mode, actor))
    return {'gate': gate, 'name': NAMES[gate], 'passed': passed, 'checks': cs, 'mode': mode, 'waived': (not passed) and waived(db, strategy_id, gate)}


def evaluate_all(db, strategy_id, actor: str) -> list[dict]:
    return [evaluate(db, strategy_id, g, actor) for g in GATES]


def waived(db, strategy_id, gate: str) -> bool:
    r = db.execute("SELECT data FROM si_case_events WHERE strategy_id=%s AND kind='WAIVER' AND gate=%s ORDER BY at DESC LIMIT 1",
                   (str(strategy_id), gate)).fetchone()
    return bool(r and datetime.fromisoformat(r['data']['until']) > datetime.now(timezone.utc))


def live_activation_problem(db, dep: dict) -> str | None:
    """Before a BROKER deployment is activated: the case must be at PILOT (pilot size) or LIVE. Enforced in the modes
    set by enforce_live_gates (Institutional by default); elsewhere the case only records the warning."""
    if (dep.get('mode') or 'PAPER') != 'BROKER':
        return None
    from . import cases
    cases.ensure(db)
    c = db.execute('SELECT * FROM si_cases WHERE strategy_id=%s', (str(dep['strategy_id']),)).fetchone()
    if not c:
        return None
    mode = settings.mode_of(db, dict(c))
    need = 'PILOT' if dep.get('pilot') else 'LIVE'
    order = cases.ORDER
    if c['stage'] in order and order[c['stage']] >= order[need]:
        return None
    text = (f"Strategy case is at {c['stage']}; real-money activation needs the case at {need} "
            f"(gates {'G4' if need == 'PILOT' else 'G4, G5 and G6'}; Strategies › Gates & approvals).")
    if settings.get(db)['enforce_live_gates'].get(mode):
        return text
    cases.event(db, dep['strategy_id'], 'GATE', 'system', f'warning only in {mode.lower()} mode: {text}')
    return None
