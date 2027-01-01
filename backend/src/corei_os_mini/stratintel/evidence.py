"""Promotion evidence for one exact candidate (1.49.0, Part 3C, ADD-01 / ADD-02): which version a case is promoting,
which backtest, robustness run, Paper run and Pilot run belong to that version, and what those records measured.

Why it exists: every gate used to read the first record of the strategy it found: the latest backtest of any version,
the earliest Paper run of any version, account or timeframe, counted in calendar days. After a fork, a new version or a
changed timeframe the gate judged the wrong thing, and a paused, losing or never-measured Paper run read as a pass.
Leading practice ties a promotion to one identified version and its own lineage (a registry version linked to the run
that produced it) and repeats the testing before a material update is deployed.
Purpose: candidate(db, strategy_id, gate, case) → the version with its logic fingerprint and the rule that chose it;
backtest_of / robustness_of; paper_runs / pilot_runs (of that version only); resolve_paper (the named run, the only
run, or "name one" when several qualify); active_days; performance (closed sample and result after costs, from the one
portfolio formula); metrics (health and decay with their date); scope_backtest (a backtest of this version on the run's
instrument and timeframe); mark_active_day (called by the strategy runtime for each newly evaluated closed bar).
Must never: count a calendar day, a paused day or another version's day as Paper or Pilot time; treat a missing
measure as a value; pick one of several qualifying Paper runs silently; change a version, a deployment or an order.
Dependencies: trading.portfolio (performance), studio.definition (logic fingerprint). Consumers: stratintel.gates,
stratintel.readiness, stratintel.cases, trading.runtime.
Architectural position: Stage 4 governance, read side (one small write: the active-day ledger).
"""
from __future__ import annotations

from decimal import Decimal

from ..trading.common import D, ZERO

RESEARCH_GATES = ('G0', 'G1', 'G2', 'G3')   # these judge the version being researched; G4–G6 the version being promoted


def _version(db, row) -> dict:
    from ..studio import definition as sdef
    v = dict(row)
    params = v.get('parameters') or {}
    return {'version_id': str(v['id']), 'number': v['number'], 'state': v['state'], 'algorithm': v['algorithm'],
            'timeframe': params.get('timeframe'), 'logic_hash': sdef.logic_hash(db, v), 'approved_by': v.get('approved_by'),
            'approved_at': v['approved_at'].isoformat() if v.get('approved_at') else None,
            'evidence_snapshot': bool(v.get('evidence')) or bool(v.get('approval_exception')), 'row': v}


def candidate(db, strategy_id, gate: str = 'G4', case: dict | None = None) -> dict | None:
    """The version this gate judges. A version named on the case wins. Otherwise the research gates (G0–G3) judge the
    latest version that is not retired, and the promotion gates (G4–G6) the latest approved version (the latest version
    when none is approved, so the gate can say so). 'basis' says which rule chose it."""
    sid = str(strategy_id)
    named = (case or {}).get('candidate_version_id')
    if named:
        row = db.execute("SELECT * FROM cfg_strategy_versions WHERE id=%s AND strategy_id=%s AND state <> 'RETIRED'", (str(named), sid)).fetchone()
        if row:
            return {**_version(db, row), 'basis': 'NAMED', 'basis_text': 'named on the case'}
    if gate not in RESEARCH_GATES:
        row = db.execute("SELECT * FROM cfg_strategy_versions WHERE strategy_id=%s AND state='APPROVED' ORDER BY number DESC LIMIT 1", (sid,)).fetchone()
        if row:
            return {**_version(db, row), 'basis': 'LATEST_APPROVED', 'basis_text': 'the latest approved version'}
    row = db.execute("SELECT * FROM cfg_strategy_versions WHERE strategy_id=%s AND state <> 'RETIRED' ORDER BY number DESC LIMIT 1", (sid,)).fetchone()
    if not row:
        return None
    return {**_version(db, row), 'basis': 'LATEST', 'basis_text': 'the latest version' + ('' if gate in RESEARCH_GATES else ' (none is approved)')}


def public(cand: dict | None) -> dict | None:
    """The candidate without its database row (for storing and for the screens)."""
    return None if cand is None else {k: v for k, v in cand.items() if k != 'row'}


def backtest_of(db, cand: dict) -> dict | None:
    r = db.execute('SELECT * FROM tr_backtests WHERE strategy_version_id=%s ORDER BY created_at DESC LIMIT 1', (cand['version_id'],)).fetchone()
    return dict(r) if r else None


def other_backtest(db, strategy_id, cand: dict) -> dict | None:
    """The latest backtest of another version of the strategy (only to say whose evidence exists)."""
    r = db.execute('SELECT b.created_at, v.number FROM tr_backtests b JOIN cfg_strategy_versions v ON v.id=b.strategy_version_id '
                   'WHERE v.strategy_id=%s AND v.id <> %s ORDER BY b.created_at DESC LIMIT 1', (str(strategy_id), cand['version_id'])).fetchone()
    return dict(r) if r else None


def robustness_of(db, strategy_id, cand: dict) -> dict | None:
    """The latest robustness run of this version: stored against the version, or against a backtest of the version."""
    r = db.execute("""SELECT r.* FROM si_runs r LEFT JOIN tr_backtests b ON b.id=r.backtest_id
                      WHERE r.kind='ROBUSTNESS' AND r.strategy_id=%s AND (r.strategy_version_id=%s OR b.strategy_version_id=%s)
                      ORDER BY r.created_at DESC LIMIT 1""", (str(strategy_id), cand['version_id'], cand['version_id'])).fetchone()
    return dict(r) if r else None


def other_robustness(db, strategy_id, cand: dict) -> dict | None:
    r = db.execute("""SELECT r.created_at, v.number FROM si_runs r LEFT JOIN tr_backtests b ON b.id=r.backtest_id
                      LEFT JOIN cfg_strategy_versions v ON v.id=COALESCE(r.strategy_version_id, b.strategy_version_id)
                      WHERE r.kind='ROBUSTNESS' AND r.strategy_id=%s AND COALESCE(r.strategy_version_id, b.strategy_version_id) IS DISTINCT FROM %s
                      ORDER BY r.created_at DESC LIMIT 1""", (str(strategy_id), cand['version_id'])).fetchone()
    return dict(r) if r else None


_RUN = """SELECT d.id, d.strategy_id, d.strategy_version_id, d.account_id, d.instrument_id, d.mode, d.status, d.pilot, d.role, d.activated_at,
                 d.evidence_backtest_id, d.updated_at, COALESCE(d.timeframe, v.parameters->>'timeframe') AS timeframe, v.number AS version_number,
                 i.symbol, a.code AS account_code
          FROM cfg_deployments d JOIN cfg_strategy_versions v ON v.id=d.strategy_version_id JOIN cfg_instruments i ON i.id=d.instrument_id
          JOIN cfg_accounts a ON a.id=d.account_id """


def _run(row) -> dict:
    r = dict(row)
    return {'deployment_id': str(r['id']), 'version_id': str(r['strategy_version_id']), 'version_number': r['version_number'],
            'account_id': str(r['account_id']), 'account_code': r['account_code'], 'book': r['mode'], 'symbol': r['symbol'],
            'instrument_id': str(r['instrument_id']), 'timeframe': r['timeframe'], 'status': r['status'], 'role': r.get('role') or 'RUN',
            'activated_at': r['activated_at'].isoformat() if r['activated_at'] else None,
            'updated_at': r['updated_at'].isoformat() if r.get('updated_at') else None,
            'evidence_backtest_id': str(r['evidence_backtest_id']) if r.get('evidence_backtest_id') else None,
            'name': f"{r['account_code']} · {r['symbol']} {r['timeframe'] or ''}".strip()}


def paper_runs(db, strategy_id, version_id: str | None = None) -> list[dict]:
    """Paper runs of the strategy (role RUN: a shadow run trades nothing and is no record). With a version: that one only."""
    rows = db.execute(_RUN + "WHERE d.strategy_id=%s AND d.mode='PAPER' AND COALESCE(d.role, 'RUN')='RUN' AND d.status <> 'ENDED' "
                      'ORDER BY d.activated_at NULLS LAST, d.id', (str(strategy_id),)).fetchall()
    out = [_run(r) for r in rows]
    return out if version_id is None else [r for r in out if r['version_id'] == str(version_id)]


def pilot_runs(db, strategy_id, version_id: str) -> list[dict]:
    rows = db.execute(_RUN + "WHERE d.strategy_id=%s AND d.mode='BROKER' AND d.pilot IS NOT NULL AND d.strategy_version_id=%s AND d.status <> 'ENDED' "
                      'AND d.activated_at IS NOT NULL ORDER BY d.activated_at, d.id', (str(strategy_id), str(version_id))).fetchall()
    return [_run(r) for r in rows]


def resolve_paper(db, strategy_id, cand: dict, case: dict | None = None) -> dict:
    """The Paper record of the candidate: {'run', 'why', 'problem', 'choices', 'others'}. A run named on the case wins
    when it is a Paper run of this very version. Otherwise the only activated Paper run of the version. Several → no run
    is chosen and 'problem' asks a person to name one (never a silent pick). 'others' are Paper runs of other versions."""
    every = paper_runs(db, strategy_id)
    mine = [r for r in every if r['version_id'] == cand['version_id']]
    others = [r for r in every if r['version_id'] != cand['version_id']]
    named = (case or {}).get('paper_deployment_id')
    if named:
        run = next((r for r in every if r['deployment_id'] == str(named)), None)
        if run and run['version_id'] == cand['version_id']:
            return {'run': run, 'why': 'named on the case', 'problem': None, 'choices': mine, 'others': others}
        text = (f"the Paper run named on the case is of v{run['version_number']}; the candidate is v{cand['number']}" if run
                else 'the Paper run named on the case no longer exists or has ended')
        return {'run': None, 'why': None, 'problem': text + ': name a Paper run of this version (Strategy book › the case › Candidate)',
                'choices': mine, 'others': others}
    started = [r for r in mine if r['activated_at']]
    if len(started) == 1:
        return {'run': started[0], 'why': f"the only Paper run of v{cand['number']}", 'problem': None, 'choices': mine, 'others': others}
    if len(started) > 1:
        names = '; '.join(r['name'] for r in started[:4])
        return {'run': None, 'why': None, 'choices': mine, 'others': others,
                'problem': f"{len(started)} Paper runs of v{cand['number']} qualify ({names}): name the one that is the record (Strategy book › the case › Candidate)"}
    if mine:
        return {'run': None, 'why': None, 'choices': mine, 'others': others,
                'problem': f"the Paper run of v{cand['number']} is proposed and was never activated: activate it"}
    tail = f" (a Paper run exists for v{others[0]['version_number']}, which is not the candidate)" if others else ''
    return {'run': None, 'why': None, 'choices': mine, 'others': others,
            'problem': f"no Paper run of v{cand['number']}{tail}: deploy this version on paper and activate it"}


def active_days(db, deployment_id: str, version_id: str) -> dict:
    """Days on which the runtime evaluated at least one closed bar of this run and version."""
    r = db.execute("""SELECT count(*) AS days, COALESCE(sum(bars), 0) AS bars, min(day) AS first_day, max(day) AS last_day,
                             count(*) FILTER (WHERE source='SIGNAL_HISTORY') AS from_signals
                      FROM si_active_days WHERE deployment_id=%s AND strategy_version_id=%s""", (str(deployment_id), str(version_id))).fetchone()
    return {'days': int(r['days']), 'bars': int(r['bars']), 'first_day': r['first_day'].isoformat() if r['first_day'] else None,
            'last_day': r['last_day'].isoformat() if r['last_day'] else None, 'from_signals': int(r['from_signals'])}


def mark_active_day(db, dep: dict, bar_time) -> None:
    """One newly evaluated closed bar of a running deployment (strategy runtime). The day is the bar's UTC date."""
    db.execute("""INSERT INTO si_active_days(deployment_id, strategy_version_id, day, bars, first_bar, last_bar, source)
                  VALUES (%s, %s, (%s AT TIME ZONE 'UTC')::date, 1, %s, %s, 'RUNTIME')
                  ON CONFLICT (deployment_id, strategy_version_id, day) DO UPDATE SET bars=si_active_days.bars+1,
                      last_bar=GREATEST(si_active_days.last_bar, EXCLUDED.last_bar), first_bar=LEAST(si_active_days.first_bar, EXCLUDED.first_bar)""",
               (str(dep['id']), str(dep['strategy_version_id']), bar_time, bar_time, bar_time))


def performance(db, deployment_id: str) -> dict:
    """The run's own record: fills, closed trades (closing fills), evaluated signals, and the result after costs from
    the one portfolio formula (net = realised − commission + broker charges + swap; slippage is already inside realised).
    'net' is None when nothing was closed: not measured, never zero."""
    from ..trading import portfolio
    rows = portfolio.performance(db, deployment_id=deployment_id, with_open=False)
    fills = sum(int(r['fills']) for r in rows)
    closed = sum(int(r['closing_fills']) for r in rows)
    nets = [r['net'] for r in rows]
    currencies = sorted({r['currency'] for r in rows})
    sig = db.execute('SELECT count(*) AS n, max(bar_time) AS last FROM tr_signals WHERE deployment_id=%s', (str(deployment_id),)).fetchone()
    window = db.execute('SELECT min(at) AS first, max(at) AS last FROM oms_fills WHERE deployment_id=%s', (str(deployment_id),)).fetchone()
    measured = closed > 0 and all(n is not None for n in nets) and len(currencies) == 1
    net = sum((D(n) for n in nets), ZERO).quantize(Decimal('0.01')) if measured else None
    gross = sum((D(r['realised']) for r in rows), ZERO).quantize(Decimal('0.01')) if rows else None
    costs = (gross - net).quantize(Decimal('0.01')) if measured and gross is not None else None
    why = None if measured else ('no closed trade yet' if not closed else
                                 'fills in more than one currency: open Portfolio › Performance for the run' if len(currencies) > 1
                                 else 'a broker charge could not be converted (missing exchange rate)')
    return {'fills': fills, 'closed_trades': closed, 'signals': int(sig['n']), 'last_signal': sig['last'].isoformat() if sig['last'] else None,
            'net_after_costs': str(net) if net is not None else None, 'gross': str(gross) if gross is not None else None,
            'costs': str(costs) if costs is not None else None, 'currency': currencies[0] if len(currencies) == 1 else None,
            'first_fill': window['first'].isoformat() if window['first'] else None, 'last_fill': window['last'].isoformat() if window['last'] else None,
            'not_measured': why}


def metrics(db, deployment_id: str) -> dict:
    """Operational health and edge decay of the run with the time they were last measured (None = never measured)."""
    m = db.execute('SELECT health, decay, decay_since, shortfall, updated_at FROM si_live_metrics WHERE deployment_id=%s', (str(deployment_id),)).fetchone()
    if not m:
        return {'health': None, 'decay': None, 'measured_at': None, 'shortfall': {}}
    return {'health': m['health'], 'decay': m['decay'], 'measured_at': m['updated_at'].isoformat() if m['updated_at'] else None,
            'shortfall': m['shortfall'] or {}}


def scope_backtest(db, strategy_id, cand: dict, run: dict) -> dict:
    """Is there a backtest of this version, with its current logic, on the run's instrument and timeframe?"""
    from ..studio import definition as sdef
    rows = db.execute('SELECT * FROM tr_backtests WHERE strategy_version_id=%s ORDER BY created_at DESC LIMIT 50', (cand['version_id'],)).fetchall()
    if not rows:
        return {'ok': False, 'detail': f"no backtest of v{cand['number']}: run one on {run['symbol']} {run['timeframe'] or ''}".strip()}
    seen = []
    for b in rows:
        b = dict(b)
        same_instrument = str(b.get('instrument_id') or '') == run['instrument_id'] or (b.get('broker_symbol') or '').upper() == (run['symbol'] or '').upper()
        same_tf = not run['timeframe'] or (b.get('timeframe') or '') == run['timeframe']
        if same_instrument and same_tf and sdef.tested_hash(db, b, strategy_id) == cand['logic_hash']:
            return {'ok': True, 'backtest_id': str(b['id']), 'detail': f"backtest of v{cand['number']} on {run['symbol']} {b.get('timeframe') or ''}".strip()}
        seen.append(f"{b.get('broker_symbol') or '?'} {b.get('timeframe') or ''}".strip())
    return {'ok': False, 'detail': (f"the backtests of v{cand['number']} are on {', '.join(sorted(set(seen))[:4])}; the run trades "
                                    f"{run['symbol']} {run['timeframe'] or ''}: run a backtest on the run's instrument and timeframe").replace('  ', ' ')}
