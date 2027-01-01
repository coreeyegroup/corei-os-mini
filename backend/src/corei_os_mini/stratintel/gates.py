"""Stage gates G0–G6 (1.30.0, SI-6/SI-11/SI-26): one engine decides whether a strategy case may move forward.

Why it exists: "ready" was judged in four places (evidence profile, LIVE readiness, the readiness engine, validation
stages) with different words. Leading platforms gate each stage with measured criteria (WorldQuant admission tests,
walk-forward robustness ratings, paper records, SEBI algo approval). Each gate here lists its checks with the value,
the threshold of the case's mode and the reason, stores the result, and can be waived (where the mode allows) for a
limited time with a reason. G6 (live approval) cannot be waived.
1.49.0 (Part 3C, DEC-214): every gate judges one exact candidate version (stratintel.evidence): G2 its own backtest, G3
its own robustness run, G4 its own Paper run measured in active days, closed trades and result after costs, G5 its own
Pilot run, G6 its own approval. The stored result names the version and the records it read.
Purpose: assess(db, strategy_id, gate) → {checks, evidence, candidate} (reads only); checks(); evaluate(db, strategy_id,
gate, actor) → {gate, passed, checks, candidate} (stores the result); evaluate_all; waiver / waived(db, strategy_id, gate);
live_activation_problem(db, deployment) (used by strategy_registry before a BROKER activation, enforced per mode).
Must never: pass a gate on a missing measure where the mode requires it (missing = failed, with what to run); judge a
version on another version's record; change any record other than the gate result and the case history.
Dependencies: stratintel.settings / research / definitions / cases / evidence. Consumers: stratintel.cases (move),
stratintel.readiness, strategy_registry.activation_policy_problem, stratintel_api.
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


def _c(name: str, passed: bool, detail: str, value=None, threshold=None, kind: str = 'RECORD', measured: bool = True) -> dict:
    """One check. kind: RECORD (the right record exists), SAMPLE (enough of it), RESULT (what it measured), INFO (shown,
    never decides). measured False = the figure does not exist yet (not the same as a bad figure)."""
    return {'name': name, 'passed': bool(passed), 'detail': detail, 'value': None if value is None else str(value),
            'threshold': None if threshold is None else str(threshold), 'kind': kind, 'measured': bool(measured)}


def _days_since(ts) -> int:
    return (datetime.now(timezone.utc) - ts).days if ts else 0


def _day(ts) -> str:
    return ts.strftime('%d %b %Y %H:%M UTC') if hasattr(ts, 'strftime') else (str(ts)[:16].replace('T', ' ') + ' UTC' if ts else 'no date')


def assess(db, strategy_id, gate: str, case: dict | None = None) -> dict:
    """The checks of one gate for the exact candidate, with what was read. Reads only; evaluate() stores the result."""
    from . import cases, evidence as ev, research
    c = case or cases._case(db, strategy_id)
    mode = settings.mode_of(db, c)
    t = settings.thresholds(db, mode)
    sid = str(strategy_id)
    cand = ev.candidate(db, sid, gate, c)
    found: dict = {'candidate': ev.public(cand), 'policy': {'name': 'Strategy gates (Strategy settings)', 'mode': mode}, 'records': {}, 'thresholds': {}}

    def done(out: list[dict]) -> dict:
        return {'checks': out, 'evidence': found, 'candidate': ev.public(cand)}

    if gate == 'G0':
        return done([_c('hypothesis', bool(c['hypothesis'].strip()), 'why this should make money' if not c['hypothesis'].strip() else 'recorded'),
                     _c('expected regime', bool(c['expected_regime'].strip()), 'when it should work' if not c['expected_regime'].strip() else 'recorded'),
                     _c('failure condition', bool(c['failure_condition'].strip()), 'what would prove it wrong' if not c['failure_condition'].strip() else 'recorded')])
    if not cand:
        return done([_c('a version', False, 'build a version in the Builder')])
    v = cand['row']
    label = f"v{cand['number']}"
    if gate == 'G1':
        from . import definitions
        d = db.execute('SELECT layers FROM si_definitions WHERE strategy_version_id=%s', (cand['version_id'],)).fetchone()
        problems = definitions.validate((d and d['layers']) or definitions.build(db, dict(v)))
        return done([_c('a version', True, f"{label} ({v['algorithm']}) · {cand['basis_text']}"),
                     _c('definition valid', not problems, '; '.join(problems) or 'all five layers present, parameters valid')])
    if gate == 'G2':
        found['thresholds'] = {k: t.get(k) for k in ('min_trades', 'min_days', 'require_costs')}
        bt = ev.backtest_of(db, cand)
        if not bt:
            other = ev.other_backtest(db, sid, cand)
            return done([_c('a backtest of this version', False, (f"the latest backtest is of v{other['number']}, not of the candidate {label}: "
                                                               if other else '') + f'run a backtest of {label} (Backtest tab)')])
        found['records'] = {'backtest_id': str(bt['id']), 'symbol': bt.get('broker_symbol'), 'timeframe': bt.get('timeframe'),
                            'range_from': str(bt['range_from']), 'range_to': str(bt['range_to']), 'created_at': bt['created_at'].isoformat()}
        m, s = bt['metrics'] or {}, bt['settings'] or {}
        days = (bt['range_to'] - bt['range_from']).days
        costs = s.get('cost_model') == 'SCHEDULE' or D(s.get('commission_per_lot', 0)) > 0 or int(s.get('spread_ticks', 0)) > 0 \
            or s.get('slippage_model') not in (None, 'NONE') or s.get('fill_model') == 'RECORDED_SPREAD'
        out = [_c('a backtest of this version', True, f"{label} on {bt.get('broker_symbol') or '?'} {bt.get('timeframe') or ''}, run {_day(bt['created_at'])}".replace('  ', ' ')),
               _c('trades', (m.get('trades') or 0) >= int(t['min_trades']), f"{m.get('trades')} trades", m.get('trades'), t['min_trades'], 'SAMPLE'),
               _c('data window (days)', days >= int(t['min_days']), f'{days} days of history', days, t['min_days'], 'SAMPLE'),
               _c('profit after costs', D(m.get('net_pnl')) > 0, f"net {m.get('net_pnl')}", m.get('net_pnl'), '> 0', 'RESULT')]
        # 1.31.0 (U1): the backtest must have run the logic the version holds now (a draft edited after its backtest is untested)
        from ..studio import definition as sdef
        same = sdef.tested_hash(db, dict(bt), sid) == cand['logic_hash']
        out.append(_c('tested logic is the current logic', same, 'the backtest ran this logic' if same else
                      'the version changed after this backtest: run the backtest again'))
        if t.get('require_costs'):
            out.append(_c('costs modelled', costs, 'spread, commission, slippage or the fee schedule' if costs else
                          'the backtest has no costs: add spread, commission, slippage or the fee schedule'))
        return done(out)
    if gate == 'G3':
        found['thresholds'] = {k: t.get(k) for k in ('robustness_min', 'pbo_max', 'dsr_min', 'wfe_min', 'corr_refuse')}
        rob = ev.robustness_of(db, sid, cand)
        if not rob:
            other = ev.other_robustness(db, sid, cand)
            return done([_c('robustness run of this version', False, (f"the latest robustness run is of v{other['number']}, not of the candidate {label}: "
                                                                   if other and other.get('number') else '') + f'run Robustness on a backtest of {label}')])
        found['records'] = {'run_id': str(rob['id']), 'backtest_id': str(rob['backtest_id']) if rob.get('backtest_id') else None,
                            'created_at': rob['created_at'].isoformat()}
        r = rob['result']
        parts = r.get('parts') or {}
        tr = db.execute("SELECT count(*) FILTER (WHERE trial) AS n FROM studio_research_jobs WHERE strategy_id=%s", (sid,)).fetchone()
        info = _c('research trials counted', True, f"{tr['n'] if tr else 0} trials in the research log (the deflated Sharpe accounts for them)", kind='INFO')
        out = [_c('robustness run of this version', True, f"{label}, run {_day(rob['created_at'])}"),
               _c('robustness score', int(r['score']) >= int(t['robustness_min']), f"{r['score']} / 100", r['score'], t['robustness_min'], 'RESULT')]
        for key, name, rule in (('pbo_max', 'probability of overfitting', lambda x, th: D(x) <= D(th)),
                                ('dsr_min', 'deflated Sharpe', lambda x, th: D(x) >= D(th)),
                                ('wfe_min', 'walk-forward efficiency %', lambda x, th: D(x) >= D(th))):
            th = t.get(key)
            if th in (None, ''):
                continue
            part = parts.get({'pbo_max': 'pbo', 'dsr_min': 'dsr', 'wfe_min': 'wfe'}[key])
            x = part and part.get({'pbo_max': 'pbo', 'dsr_min': 'dsr', 'wfe_min': 'efficiency_pct'}[key])
            if x is None:
                out.append(_c(name, False, 'not measured: run Optimise with walk-forward on this rule and source, then Robustness again', None, th,
                              'RESULT', False))
            else:
                out.append(_c(name, rule(x, th), f'{x}', x, th, 'RESULT'))
        if t.get('corr_refuse'):
            lb = {x['strategy_id']: x for x in research.leaderboard(db)['items']}
            mine = lb.get(sid)
            corr = mine and mine.get('max_corr_to_live')
            out.append(_c('correlation to live strategies', corr is None or D(corr) < D(t['corr_refuse']),
                          'no overlap with live strategies' if corr is None else f'{corr}', corr, t['corr_refuse'], 'RESULT'))
        out.append(info)
        return done(out)
    if gate == 'G4':
        need_days, need_trades = int(t['paper_days']), int(t.get('paper_trades') or 0)
        found['thresholds'] = {'paper_days': need_days, 'paper_trades': need_trades, 'paper_require_decay': bool(t.get('paper_require_decay')),
                               'health_warn_below': int(settings.get(db)['health']['warn_below'])}
        out = [_c('candidate version', True, f"{label} ({str(v['state']).lower()}) · {cand['basis_text']} · logic {cand['logic_hash'][:10]}")]
        rec = ev.resolve_paper(db, sid, cand, c)
        run = rec['run']
        if not run:
            found['records'] = {'paper_problem': rec['problem'], 'paper_choices': [x['deployment_id'] for x in rec['choices']]}
            out.append(_c('paper run of this version', False, rec['problem']))
            return done(out)
        days, perf, met = ev.active_days(db, run['deployment_id'], cand['version_id']), ev.performance(db, run['deployment_id']), ev.metrics(db, run['deployment_id'])
        scope = ev.scope_backtest(db, sid, cand, run)
        found['records'] = {'paper_deployment_id': run['deployment_id'], 'account': run['account_code'], 'book': run['book'], 'symbol': run['symbol'],
                            'timeframe': run['timeframe'], 'status': run['status'], 'chosen': rec['why'], 'active_days': days, 'performance': perf,
                            'health': met['health'], 'decay': met['decay'], 'measured_at': met['measured_at'], 'scope_backtest_id': scope.get('backtest_id')}
        out.append(_c('paper run of this version', True, f"{run['name']} · {rec['why']} · now {run['status'].lower()}"))
        calendar = _days_since(datetime.fromisoformat(run['activated_at'])) if run['activated_at'] else 0
        older = f"; {days['from_signals']} of them from signal history before 1.49.0" if days['from_signals'] else ''
        out.append(_c('active paper days', days['days'] >= need_days,
                      f"{days['days']} active day(s) with an evaluated bar ({calendar} calendar day(s) since activation; paused days and days "
                      f"without a bar are not counted{older})", days['days'], need_days, 'SAMPLE'))
        out.append(_c('closed trades', perf['closed_trades'] >= need_trades,
                      f"{perf['closed_trades']} closed trade(s) from {perf['fills']} fill(s) and {perf['signals']} evaluated signal(s)",
                      perf['closed_trades'], need_trades, 'SAMPLE'))
        if perf['net_after_costs'] is None:
            out.append(_c('result after costs', False, f"not measured: {perf['not_measured']}", None, '> 0', 'RESULT', False))
        else:
            out.append(_c('result after costs', D(perf['net_after_costs']) > 0,
                          f"net {perf['net_after_costs']} {perf['currency'] or ''} after {perf['costs']} costs on {perf['closed_trades']} closed trade(s)".replace('  ', ' '),
                          perf['net_after_costs'], '> 0', 'RESULT'))
        decay = met['decay']
        if decay in (None, 'NO_DATA'):
            required = bool(t.get('paper_require_decay'))
            out.append(_c('no edge decay', not required,
                          ('not measured: the run needs its evidence backtest and enough closed trades (Strategy book › Health & decay)' if required
                           else f'not measured (not required in {mode.lower()} mode)'), None, 'OK or WATCH', 'RESULT' if required else 'INFO', False))
        else:
            out.append(_c('no edge decay', decay != 'DECAY', f"decay {decay}, measured {_day(met['measured_at'])}", decay, 'OK or WATCH', 'RESULT'))
        warn = int(settings.get(db)['health']['warn_below'])
        if met['health'] is None:
            out.append(_c('operational health', False, 'not measured: the strategy monitor has not measured this run', None, warn, 'RESULT', False))
        else:
            out.append(_c('operational health', met['health'] >= warn,
                          f"health {met['health']} (data, signals, refusals, slippage, decay; no profit input), measured {_day(met['measured_at'])}",
                          met['health'], warn, 'RESULT'))
        out.append(_c('backtest on the run\'s instrument and timeframe', scope['ok'], scope['detail']))
        return done(out)
    if gate == 'G5':
        out = []
        need = int(t['pilot_days'])
        found['thresholds'] = {'pilot_days': need}
        if need:
            runs = ev.pilot_runs(db, sid, cand['version_id'])
            if not runs:
                out.append(_c('pilot days', False, f'no pilot run of {label} yet', 0, need, 'SAMPLE'))
            else:
                pilot = runs[0]
                days, met = ev.active_days(db, pilot['deployment_id'], cand['version_id']), ev.metrics(db, pilot['deployment_id'])
                found['records'] = {'pilot_deployment_id': pilot['deployment_id'], 'account': pilot['account_code'], 'symbol': pilot['symbol'],
                                    'timeframe': pilot['timeframe'], 'status': pilot['status'], 'active_days': days}
                out.append(_c('pilot days', days['days'] >= need, f"{days['days']} active day(s) at pilot size of {label} on {pilot['name']}",
                              days['days'], need, 'SAMPLE'))
                if met['shortfall']:
                    within = met['shortfall'].get('within', True)
                    out.append(_c('live vs backtest', within, met['shortfall'].get('detail', 'implementation shortfall'), kind='RESULT'))
        else:
            out.append(_c('pilot', True, f'no pilot stage in {mode.lower()} mode', kind='INFO'))
        india = db.execute("""SELECT 1 FROM cfg_deployments d JOIN cfg_accounts a ON a.id=d.account_id JOIN cfg_connections cn ON cn.id=a.connection_id
                              LEFT JOIN cfg_providers p ON p.id=cn.provider_id WHERE d.strategy_id=%s AND d.mode='BROKER'
                              AND (lower(coalesce(p.code, '')) LIKE '%%upstox%%' OR lower(coalesce(p.name, '')) LIKE '%%upstox%%') LIMIT 1""", (sid,)).fetchone()
        if india and settings.get(db)['compliance']['require_box_type_for_api']:
            out.append(_c('algo type (white / black box)', bool(c['box_type']), c['box_type'] or 'set it on the strategy case (SEBI retail algo framework)'))
            if c['box_type'] == 'BLACK':
                out.append(_c('exchange algo ID', bool(c['algo_id']), c['algo_id'] or 'record the exchange-approved algo ID'))
                latest = db.execute('SELECT hash FROM si_definitions WHERE strategy_version_id=%s', (cand['version_id'],)).fetchone()
                if c['logic_hash'] and latest and latest['hash'] != c['logic_hash']:
                    out.append(_c('logic unchanged since approval', False, 'the logic changed: re-register the algo with the exchange, then update the algo ID'))
        return done(out)
    if gate == 'G6':
        approved = v['state'] == 'APPROVED'
        out = [_c('approved version', approved, f"{label} approved by {v['approved_by']} on {_day(v['approved_at'])}" if approved
                  else f"{label} is {str(v['state']).lower()}: approve it (Strategies & evidence)")]
        if approved:
            out.append(_c('approval evidence on record', True, 'stored with the approval' if cand['evidence_snapshot'] else
                          f"no evidence snapshot was stored with this approval ({_day(v['approved_at'])}); nothing is inferred", kind='INFO'))
        out.append(_c('four-eyes', True, 'checked when the case moves to LIVE' if t.get('four_eyes') else f'not required in {mode.lower()} mode', kind='INFO'))
        return done(out)
    raise ValueError(gate)


def checks(db, strategy_id, gate: str) -> list[dict]:
    return assess(db, strategy_id, gate)['checks']


def evaluate(db, strategy_id, gate: str, actor: str) -> dict:
    from . import cases
    case = cases._case(db, strategy_id)
    a = assess(db, strategy_id, gate, case)
    cs = a['checks']
    passed = all(x['passed'] for x in cs)
    mode = settings.mode_of(db, case)
    cand = a['candidate']
    db.execute('INSERT INTO si_gate_results(id, strategy_id, gate, passed, checks, mode, evaluated_by, candidate_version_id, evidence) '
               'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)',
               (uuid4(), str(strategy_id), gate, passed, Jsonb(cs), mode, actor, cand and cand['version_id'], Jsonb(a['evidence'])))
    return {'gate': gate, 'name': NAMES[gate], 'passed': passed, 'checks': cs, 'mode': mode, 'candidate': cand,
            'waived': (not passed) and waived(db, strategy_id, gate)}


def evaluate_all(db, strategy_id, actor: str) -> list[dict]:
    return [evaluate(db, strategy_id, g, actor) for g in GATES]


def waiver(db, strategy_id, gate: str, case: dict | None = None) -> dict | None:
    """The waiver in force for this gate, or None. A waiver recorded from 1.49.0 names the version it was given for and
    holds only while that version is the candidate; an older waiver (no version recorded) keeps its full scope."""
    r = db.execute("SELECT data, actor, reason, at FROM si_case_events WHERE strategy_id=%s AND kind='WAIVER' AND gate=%s ORDER BY at DESC LIMIT 1",
                   (str(strategy_id), gate)).fetchone()
    if not r or datetime.fromisoformat(r['data']['until']) <= datetime.now(timezone.utc):
        return None
    scoped = r['data'].get('version_id')
    if scoped:
        from . import evidence as ev
        case = case or db.execute('SELECT candidate_version_id FROM si_cases WHERE strategy_id=%s', (str(strategy_id),)).fetchone()
        cand = ev.candidate(db, strategy_id, gate, case)
        if not cand or cand['version_id'] != scoped:
            return None
    return {'by': r['actor'], 'reason': r['reason'], 'until': r['data']['until'], 'at': r['at'].isoformat(),
            'version_number': r['data'].get('version_number'), 'scope': 'this version' if scoped else 'the strategy (recorded before 1.49.0)'}


def waived(db, strategy_id, gate: str) -> bool:
    return waiver(db, strategy_id, gate) is not None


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
