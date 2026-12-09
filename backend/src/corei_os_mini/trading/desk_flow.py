"""Desk end-to-end flow (release 0.83.0): every stage's output for a desk's instruments, in the order a trade moves.

Why it exists: each stage (market data, market intelligence, signal intelligence, strategies, decision, risk,
execution, post-trade) has its own screen in depth, but a desk is where they are joined and execution is controlled.
Without one view of all of them for the desk's own instruments, accounts and runs, a trader could not see where a trade
stopped (no price? range market? signals flat? decision held? risk rejected? order UNKNOWN? break open?).
Purpose: flow(db, user, desk_id) — per stage a status, headline numbers and the screen to open; per instrument a row
across all stages (feed state, regime per timeframe, each signal's live score, strategy signals, last decision, risk
outcomes, orders by state, position, open breaks).
Responsibilities: read only; scope everything to the desk (its instruments, the price source each one uses, the
accounts and the deployments it controls); count "today" in UTC.
Must never: change anything, send anything, or show another desk's runs as this desk's.
Dependencies: trading.workspace_control (plan, desk row), config_store tables of each stage.
Consumers: trading_api GET /api/trading/desks/{id}/flow; the desk Flow strip, the Intelligence step and the Flow window.
Architectural position: read model across Stages 1–8, owned by My Workspaces.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from .common import instrument as wc_ins

DONE_STATES = ('FILLED', 'CANCELLED', 'REJECTED', 'EXPIRED')


def _f(v):
    return None if v is None else float(v)


def flow(db, user, desk_id: UUID, config=None, live: bool = False) -> dict:
    from . import workspace_control as wc
    desk = wc._row(db, desk_id, user)
    cfg = config or wc._desk_cfg(desk)
    pl = wc.plan(db, cfg, desk_id)
    dec = cfg.processing.decision
    tf = dec.engine.timeframe
    now = datetime.now(timezone.utc)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    deps = [str(r['deployment_id']) for r in db.execute('SELECT deployment_id FROM ws_runs WHERE workspace_id=%s', (str(desk_id),)).fetchall()]
    dep_rows = {str(r['id']): dict(r) for r in db.execute(
        """SELECT d.id, d.status, d.mode, d.instrument_id, d.account_id, d.strategy_id, r.role, r.activation_hold
           FROM ws_runs r JOIN cfg_deployments d ON d.id=r.deployment_id WHERE r.workspace_id=%s""", (str(desk_id),)).fetchall()}
    controlled = [d for d in dep_rows.values() if d['role'] in wc.CONTROL]
    active = sum(d['status'] == 'ACTIVE' for d in controlled)
    held = sum(d['status'] != 'ACTIVE' and d['activation_hold'] is not None for d in controlled)
    accounts = sorted({str(a) for a in cfg.output.accounts} | {str(d['account_id']) for d in dep_rows.values()})
    ins_ids = [str(i) for i in cfg.input.instruments]
    # the data account behind each instrument's price source (the collection plan on that connection)
    src: dict[str, tuple[str, str]] = {}
    for iid, f in pl['feeds'].items():
        p = db.execute("""SELECT p.id, p.account_id FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id
                          WHERE a.connection_id=%s AND p.broker_symbol=%s AND p.status <> 'ARCHIVED' ORDER BY p.created_at LIMIT 1""",
                       (f['connection_id'], f['broker_symbol'])).fetchone()
        if p:
            src[iid] = (str(p['account_id']), f['broker_symbol'], str(p['id']))
    sig_codes = list(dec.engine.signals)
    defs = db.execute("""SELECT id, code, name FROM sig_definitions WHERE status='ACTIVE' AND tenant_id = corei_ctx_tenant() AND (cardinality(%s::text[]) = 0 OR code = ANY(%s))
                         ORDER BY code""", (sig_codes, sig_codes)).fetchall()
    rows, totals = [], {k: 0 for k in ('feeds_live', 'mi_ready', 'si_live', 'signals_today', 'pass', 'hold', 'risk_ok', 'risk_no',
                                         'orders_today', 'working', 'unknown', 'rejected', 'open_positions', 'breaks')}
    for iid in ins_ids:
        ins = db.execute('SELECT symbol FROM cfg_instruments WHERE id=%s', (iid,)).fetchone()
        f = pl['feeds'].get(iid)
        r: dict = {'instrument_id': iid, 'symbol': ins['symbol'] if ins else iid[:8], 'source': f and f['connection'], 'source_name': f and (f.get('connection_name') or f['connection']), 'broker_symbol': f and f['broker_symbol'],
                   'pinned': bool(f and f['pinned'])}
        s = src.get(iid)
        r['account_id'] = s[0] if s else None   # the data account the chart reads this instrument from
        # 1 market data
        h = db.execute('SELECT state, detail, last_price_at FROM md_plan_health WHERE plan_id=%s', (s[2],)).fetchone() if s else None
        q = db.execute('SELECT bid, ask, source_time FROM md_latest WHERE account_id=%s AND broker_symbol=%s', (s[0], s[1])).fetchone() if s else None
        r['md'] = {'state': h['state'] if h else ('NO_PLAN' if f else 'NO_SOURCE'), 'detail': h['detail'] if h else '',
                   'age_s': int((now - q['source_time']).total_seconds()) if q and q['source_time'] else None,
                   'bid': str(q['bid']) if q and q['bid'] is not None else None, 'ask': str(q['ask']) if q and q['ask'] is not None else None}
        totals['feeds_live'] += r['md']['state'] == 'LIVE'
        # 2 market intelligence (every timeframe computed; the decision timeframe first)
        mi = db.execute("""SELECT timeframe, regime, volatility, confidence, bar_time FROM intel_snapshot WHERE account_id=%s AND broker_symbol=%s
                           ORDER BY array_position(ARRAY['M1','M5','M15','M30','H1','H4','D1'], timeframe)""", (s[0], s[1])).fetchall() if s else []
        r['mi'] = {'timeframe': tf, 'now': next(({k: (str(v) if k == 'bar_time' else v) for k, v in dict(m).items()} for m in mi if m['timeframe'] == tf), None),
                   'by_tf': {m['timeframe']: m['regime'] for m in mi}}
        totals['mi_ready'] += bool(r['mi']['now'] and r['mi']['now']['regime'] != 'WARMING_UP')
        # 3 signal intelligence (the Signal intelligence stage's live scores; the engine's chosen ones, else all active)
        si = db.execute("""SELECT d.code, l.score, l.previous_score, l.direction, l.bar_time FROM sig_live l JOIN sig_definitions d ON d.id=l.definition_id
                           WHERE l.account_id=%s AND l.broker_symbol=%s AND l.timeframe=%s AND l.definition_id = ANY(%s) ORDER BY d.code""",
                        (s[0], s[1], tf, [str(d['id']) for d in defs])).fetchall() if s and defs else []
        vals = [float(x['score']) for x in si if x['score'] is not None]
        r['si'] = {'items': [{'code': x['code'], 'score': _f(x['score']), 'previous': _f(x['previous_score']), 'direction': x['direction'],
                              'bar_time': str(x['bar_time'])} for x in si], 'mean': round(sum(vals) / len(vals), 1) if vals else None,
                   'long': sum(1 for x in si if x['direction'] == 'LONG'), 'short': sum(1 for x in si if x['direction'] == 'SHORT')}
        totals['si_live'] += len(si)
        # 4 strategies (this desk's runs on the instrument)
        mine = [d for d in dep_rows.values() if str(d['instrument_id']) == iid]
        ids = [str(d['id']) for d in mine]
        last = db.execute("""SELECT g.side, g.strength, g.state, g.bar_time, s.code FROM tr_signals g JOIN cfg_deployments d ON d.id=g.deployment_id
                             JOIN cfg_strategies s ON s.id=d.strategy_id WHERE g.deployment_id = ANY(%s) ORDER BY g.bar_time DESC LIMIT 1""", (ids,)).fetchone() if ids else None
        n_today = db.execute('SELECT count(*) AS n FROM tr_signals WHERE deployment_id = ANY(%s) AND created_at >= %s', (ids, day)).fetchone()['n'] if ids else 0
        own = [d for d in mine if d['role'] in wc.CONTROL]
        r['st'] = {'runs': len(own), 'active': sum(d['status'] == 'ACTIVE' for d in own),
                   'held': sum(d['status'] != 'ACTIVE' and d['activation_hold'] is not None for d in own),
                   'watched': len(mine) - len(own), 'signals_today': n_today,
                   'last': {**dict(last), 'bar_time': str(last['bar_time'])} if last else None}
        totals['signals_today'] += n_today
        # 5 decision
        dl = db.execute("""SELECT outcome, engine, ai, side, reasons, created_at FROM tr_decisions WHERE desk_id=%s AND instrument_id=%s
                           ORDER BY created_at DESC LIMIT 1""", (str(desk_id), iid)).fetchone()
        dc = db.execute("""SELECT count(*) FILTER (WHERE outcome='PASS') AS pass, count(*) FILTER (WHERE outcome='HOLD') AS hold FROM tr_decisions
                           WHERE desk_id=%s AND instrument_id=%s AND created_at >= %s""", (str(desk_id), iid, day)).fetchone()
        r['decision'] = {'pass': dc['pass'], 'hold': dc['hold'], 'last': {'outcome': dl['outcome'], 'side': dl['side'], 'engine': (dl['engine'] or {}).get('decision'),
                         'score': (dl['engine'] or {}).get('score'), 'ai': (dl['ai'] or {}).get('decision'), 'reasons': dl['reasons'][:2], 'at': str(dl['created_at'])} if dl else None}
        # 0.88.0 option chain intelligence of the instrument's underlying (newest read within 30 minutes)
        from ..fno import chain as oc_chain
        oc = oc_chain.levels_for(db, r['symbol'], wc_ins(db, iid))
        r['oc'] = None if not oc else {'underlying': oc['underlying'], 'stale': oc.get('stale'), 'taken_at': str(oc['taken_at']) if oc.get('taken_at') else None,
                                       'score': oc.get('score'), 'regime': oc.get('regime'), 'levels': oc.get('levels'),
                                       'pcr': (oc.get('metrics') or {}).get('pcr_oi'), 'atm_iv': (oc.get('metrics') or {}).get('atm_iv')}
        # 0.87.0 live: the engine now on this instrument's source — confirmed (last closed bar) and provisional (forming bar,
        # shown only, never ordered)
        if live and s:
            from fastapi import HTTPException
            from . import decision_trace as dt
            try:
                tr = dt.trace(db, dec.engine, UUID(s[0]), s[1], UUID(iid), provisional=True, replay=False)
                r['engine_now'] = {'confirmed': tr['confirmed'], 'provisional': tr['provisional']}
            except HTTPException as e:
                r['engine_now'] = {'error': str(e.detail)}
        elif live:
            r['engine_now'] = {'error': 'No price source collects this instrument yet, so the engine has no bars.'}
        totals['pass'] += dc['pass']
        totals['hold'] += dc['hold']
        # 6 risk
        rk = db.execute("""SELECT count(*) FILTER (WHERE approved) AS ok, count(*) FILTER (WHERE NOT approved) AS no,
                                  (array_agg(reasons ORDER BY at DESC) FILTER (WHERE NOT approved))[1] AS last_no
                           FROM risk_decisions WHERE deployment_id = ANY(%s) AND at >= %s""", (ids, day)).fetchone() if ids else None
        r['risk'] = {'ok': rk['ok'] if rk else 0, 'no': rk['no'] if rk else 0, 'last_rejection': (rk['last_no'] or [])[:2] if rk else []}
        totals['risk_ok'] += r['risk']['ok']
        totals['risk_no'] += r['risk']['no']
        # 7 execution
        od = db.execute("""SELECT state, count(*) AS n FROM oms_orders WHERE deployment_id = ANY(%s) AND (created_at >= %s OR state <> ALL(%s))
                           GROUP BY state""", (ids, day, list(DONE_STATES))).fetchall() if ids else []
        by = {o['state']: o['n'] for o in od}
        r['orders'] = {'by_state': by, 'working': sum(n for k, n in by.items() if k not in DONE_STATES and k != 'UNKNOWN'), 'unknown': by.get('UNKNOWN', 0),
                       'rejected': by.get('REJECTED', 0), 'today': sum(by.values())}
        for k in ('working', 'unknown', 'rejected'):
            totals[k] += r['orders'][k]
        totals['orders_today'] += r['orders']['today']
        # 8 post-trade
        ps = db.execute("""SELECT mode, sum(quantity) AS qty, sum(realised_pnl) AS realised, min(currency) AS ccy, count(*) FILTER (WHERE quantity <> 0) AS open
                           FROM pf_positions WHERE deployment_id = ANY(%s) GROUP BY mode""", (ids,)).fetchall() if ids else []
        br = db.execute("""SELECT count(*) AS n FROM pt_breaks WHERE state='OPEN' AND account_id = ANY(%s) AND instrument_id=%s""", (accounts, iid)).fetchone()['n'] if accounts else 0
        r['post'] = {'positions': [{'mode': p['mode'], 'quantity': str(p['qty']), 'realised': str(p['realised']), 'currency': p['ccy']} for p in ps if p['qty'] is not None],
                     'open': sum(p['open'] for p in ps), 'breaks': br}
        totals['open_positions'] += r['post']['open']
        totals['breaks'] += br
        rows.append(r)
    kills = db.execute("""SELECT scope, reason, engaged_at FROM risk_kill_switches WHERE engaged AND ((scope='FIRM' AND tenant_id = corei_ctx_tenant())
                          OR (scope='ACCOUNT' AND target_id = ANY(%s)) OR (scope='INSTRUMENT' AND target_id = ANY(%s))
                          OR (scope='STRATEGY' AND target_id = ANY(%s)) OR (scope='DEPLOYMENT' AND target_id = ANY(%s)))""",
                       (accounts, ins_ids, list({str(d['strategy_id']) for d in dep_rows.values()}), deps)).fetchall()
    n = len(ins_ids) or 1

    def st(ok, warn, fail=False):
        return 'fail' if fail else 'ok' if ok else 'warn' if warn else 'idle'
    stages = [
        {'key': 'md', 'name': 'Market data', 'view': 'Market data', 'section': 'live', 'status': st(totals['feeds_live'] == len(ins_ids) and ins_ids, totals['feeds_live'] > 0, not totals['feeds_live'] and bool(ins_ids)),
         'headline': f"{totals['feeds_live']}/{len(ins_ids)} live", 'detail': 'Price feeds of the desk instruments, on the source each one uses.'},
        {'key': 'mi', 'name': 'Market intelligence', 'view': 'Intelligence', 'section': None, 'status': st(totals['mi_ready'] == len(ins_ids) and ins_ids, totals['mi_ready'] > 0),
         'headline': f"{totals['mi_ready']}/{len(ins_ids)} classified · {tf}", 'detail': 'Regime, volatility and trend per timeframe.'},
        {'key': 'si', 'name': 'Signal intelligence', 'view': 'Signals', 'section': None, 'status': st(totals['si_live'] > 0, False),
         'headline': f"{totals['si_live']} live scores · {len(defs)} signals", 'detail': 'Live score −100…+100 of each signal definition.'},
        {'key': 'st', 'name': 'Strategies', 'view': 'Strategies', 'section': None, 'status': st(bool(controlled) and active == len(controlled), bool(dep_rows)),
         'headline': f"{active}/{len(controlled)} controlled runs active" + (f" · {held} held" if held else ''),
         'detail': 'Watched runs contribute to the signal and order counts. The desk controls Owned and Adopted runs.'},
        {'key': 'dec', 'name': 'Decision', 'view': None, 'section': None, 'status': st(totals['pass'] > 0 or dec.route == 'STRATEGY', totals['hold'] > 0),
         'headline': f"{dec.route.replace('_', ' ').lower()} · {totals['pass']} pass / {totals['hold']} held today", 'detail': 'Engine and AI analyst on each strategy entry.'},
        {'key': 'risk', 'name': 'Risk', 'view': 'Risk', 'section': None, 'status': st(not kills and not totals['risk_no'], totals['risk_no'] > 0, bool(kills)),
         'headline': (f"{len(kills)} kill switch(es) engaged" if kills else f"{totals['risk_ok']} approved / {totals['risk_no']} rejected today"),
         'detail': 'Pre-trade checks and kill switches over this desk.', 'kill_switches': [{'scope': k['scope'], 'reason': k['reason'], 'at': str(k['engaged_at'])} for k in kills]},
        {'key': 'ex', 'name': 'Execution', 'view': 'Execution', 'section': None, 'status': st(totals['unknown'] == 0 and totals['rejected'] == 0, totals['rejected'] > 0, totals['unknown'] > 0),
         'headline': f"{totals['orders_today']} orders · {totals['working']} working" + (f" · {totals['unknown']} UNKNOWN" if totals['unknown'] else ''), 'detail': 'Orders of this desk’s runs (today, and any still open).'},
        {'key': 'pt', 'name': 'Post-trade', 'view': 'Post-trade', 'section': 'breaks', 'status': st(totals['breaks'] == 0, False, totals['breaks'] > 0),
         'headline': f"{totals['open_positions']} open · {totals['breaks']} breaks", 'detail': 'Positions of this desk’s runs and open reconciliation breaks on its accounts.'},
    ]
    return {'desk_id': str(desk_id), 'at': now.isoformat(), 'timeframe': tf, 'stages': stages, 'rows': rows, 'totals': totals,
            'signals': [{'code': d['code'], 'name': d['name']} for d in defs], 'state': desk['state'], 'n': n}
