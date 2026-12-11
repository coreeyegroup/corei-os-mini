"""The operate path: one ordered list from an empty installation to a reconciled trade, with the next step always known.

Why it exists: UX-04 (owner, 5 Dec 2026): going from set-up to a running strategy took too many screens and too much
prior knowledge. Set-up already had its eight gates (trading.setup_gates); what came after (deploy, run, order, fill,
reconcile) was spread over Strategies, Execution and Post-trade with nothing saying "this is next".
Purpose: path(db, track) → steps in order: MODE (the platform mode was chosen, UX-01), the track's set-up gates
(reused from setup_gates.status, never re-implemented), then DEPLOYED, RUNNING, FIRST_ORDER, FIRST_FILL, RECONCILED —
each with done, what is missing, how to fix it and where (view and section); next = the first step not done.
Responsibilities: every step is computed from real data on each read (a stopped runtime or an open break reopens its
step); a track is PAPER (paper deployments and orders) or DEMO/LIVE (broker deployments and orders on accounts of that
environment), so paper activity never counts as broker evidence.
1.25.0 (G-05): a step done only because its gate was overridden says so (state OVERRIDDEN, shown amber, counted in
`overridden`); STRATEGY_ORDER is done only when an order that the strategy itself created (source RUNTIME or REALIGN,
never a hand-made ticket or the end-to-end check's manual signal) has filled; on Paper, RECONCILED compares every
paper position with the sum of its fills instead of passing by definition.
1.40.0: the MODE step belongs to the platform team (owner PLATFORM): it is never a customer's next step.
Must never: tick a step by hand; start, send or change anything (it only reads); hide a step because an earlier one
is open (all steps are shown; next is only a pointer).
Dependencies: config_store, platform_mode, trading.setup_gates. Consumers: trading_api (/api/trading/operate), the
Operate path page and the top bar's Next chip.
Architectural position: cross-stage guidance over Stages 1–8 (read only).
"""
from __future__ import annotations

from . import setup_gates

TRACKS = ('PAPER', 'DEMO', 'LIVE')
RUN_STEPS = ('DEPLOYED', 'RUNNING', 'FIRST_ORDER', 'FIRST_FILL', 'STRATEGY_ORDER', 'RECONCILED', 'E2E_CHECK')
STRATEGY_SOURCES = ('RUNTIME', 'REALIGN')   # orders the strategy created itself (oms_orders.source)


def _scope(track: str) -> tuple[str, tuple]:
    """SQL for 'belongs to this track' over a deployment or order aliased x with account a and connection c."""
    if track == 'PAPER':
        return "x.mode='PAPER'", ()
    return "x.mode='BROKER' AND c.environment=%s", (track,)


def _step(key: str, title: str, done: bool, detail: str, fix: str, view: str, section: str, **extra) -> dict:
    state = extra.pop('state', None) or ('DONE' if done else 'OPEN')
    return {'key': key, 'title': title, 'done': bool(done), 'state': state, 'detail': detail, 'fix': '' if done else fix,
            'goto': {'view': view, 'section': section}, **extra}


def path(db, track: str | None = None, platform: bool = True) -> dict:
    from .. import platform_mode
    track = track or setup_gates.policy(db)['target_track']
    steps: list[dict] = []
    mode = platform_mode.get(db)
    steps.append(_step('MODE', 'Choose how this installation runs', mode['chosen'],
                       f"{mode['mode'].title()} mode" + ('' if mode['chosen'] else ' (nobody chose it yet: Production rules apply)'),
                       'Choose Development (build and test) or Production (real trading).', 'Configuration', 'mode', owner='PLATFORM'))
    for g in setup_gates.status(db, (track,))['tracks'][track]['gates']:
        first = (g['open_items'] or [{}])[0]
        steps.append(_step(g['id'], g['name'], g['state'] in ('DONE', 'OVERRIDDEN'),
                           ('Overridden — not met: ' if g['state'] == 'OVERRIDDEN' else '')
                           + (first.get('text') or ('Done' if g['state'] == 'DONE' else 'override in force')), first.get('fix') or '',
                           g['goto']['view'], g['goto']['section'], gate=True, level=g['level'],
                           state='OVERRIDDEN' if g['state'] == 'OVERRIDDEN' else None))
    where, args = _scope(track)
    deps = db.execute(f"""SELECT x.id FROM cfg_deployments x JOIN cfg_accounts a ON a.id=x.account_id JOIN cfg_connections c ON c.id=a.connection_id
                          WHERE x.status='ACTIVE' AND {where}""", args).fetchall()
    dep_ids = [r['id'] for r in deps]
    steps.append(_step('DEPLOYED', 'Deploy a strategy', bool(dep_ids), f'{len(dep_ids)} active deployment(s) on {track}',
                       f'Deploy an approved strategy version on a {track} account and activate it (Strategies › Deployments).',
                       'Strategies', 'deployments'))
    run = db.execute("""SELECT count(*) FILTER (WHERE last_run_at > now() - interval '1 hour') AS fresh, max(last_run_at) AS last,
                               (array_agg(last_error ORDER BY last_run_at DESC) FILTER (WHERE last_error IS NOT NULL))[1] AS error
                          FROM tr_runtime_state WHERE deployment_id = ANY(%s)""", (dep_ids,)).fetchone()
    steps.append(_step('RUNNING', 'The strategy runs', bool(run['fresh']),
                       (f"{run['fresh']} evaluated in the last hour" if run['fresh'] else
                        f"last evaluated {run['last'].isoformat()}" if run['last'] else 'not evaluated yet') + (f" · last error: {run['error']}" if run['error'] else ''),
                       'Check Strategies › Runtime: the runtime evaluates each deployment on every new bar (it needs live market data).',
                       'Strategies', 'runtime'))
    orders = db.execute(f"""SELECT count(*) AS n, count(*) FILTER (WHERE x.filled_qty > 0) AS filled, max(x.created_at) AS last,
                                   count(*) FILTER (WHERE x.filled_qty > 0 AND x.source IN ('RUNTIME', 'REALIGN')) AS strategy_filled,
                                   count(*) FILTER (WHERE x.source NOT IN ('RUNTIME', 'REALIGN')) AS by_hand
                              FROM oms_orders x JOIN cfg_accounts a ON a.id=x.account_id JOIN cfg_connections c ON c.id=a.connection_id
                             WHERE x.created_at > now() - interval '30 days' AND {where}""", args).fetchone()
    steps.append(_step('FIRST_ORDER', 'First order', orders['n'] > 0, f"{orders['n']} order(s) in 30 days",
                       'Wait for a signal, or send one by hand (Execution › Order ticket) to prove the route.', 'Execution', 'orders'))
    steps.append(_step('FIRST_FILL', 'First fill', orders['filled'] > 0, f"{orders['filled']} order(s) with fills in 30 days",
                       'Open the order (Execution › Orders): its history says whether it waits, was refused, or its outcome is unknown.',
                       'Execution', 'orders'))
    steps.append(_step('STRATEGY_ORDER', 'The strategy traded by itself', orders['strategy_filled'] > 0,
                       f"{orders['strategy_filled']} filled order(s) created by the strategy on a closed bar in 30 days"
                       + (f" · {orders['by_hand']} other order(s) (tickets, end-to-end check, flatten, protection) do not count" if orders['by_hand'] else ''),
                       'Let the deployment run until its own rules signal on a closed bar (Strategies › Runtime and Strategy signals). '
                       'A hand-made ticket or the end-to-end check proves the route, not the strategy.', 'Strategies', 'signals'))
    if track == 'PAPER':
        book = paper_book_breaks(db)
        steps.append(_step('RECONCILED', 'Paper book consistent', book['checked'] > 0 and not book['breaks'],
                           (f"{book['checked']} paper position(s) match the sum of their fills" if not book['breaks'] else
                            f"{len(book['breaks'])} of {book['checked']} paper position(s) differ from their fills") if book['checked']
                           else 'no paper fills yet',
                           'Post-trade › Positions: a paper position that differs from its fills means a lost or doubled fill; '
                           'open the order audit trail of that instrument.' if book['breaks'] else 'Wait for the first paper fill.',
                           'Post-trade', 'breaks', breaks=book['breaks'][:20]))
    else:
        rec = db.execute(f"""SELECT count(DISTINCT a.id) AS accounts,
                                    count(DISTINCT r.account_id) FILTER (WHERE r.at > now() - interval '24 hours') AS recent,
                                    (SELECT count(*) FROM pt_breaks b JOIN cfg_accounts a2 ON a2.id=b.account_id JOIN cfg_connections c2 ON c2.id=a2.connection_id
                                      WHERE b.state='OPEN' AND c2.environment=%s) AS open_breaks
                               FROM oms_orders x JOIN cfg_accounts a ON a.id=x.account_id JOIN cfg_connections c ON c.id=a.connection_id
                               LEFT JOIN pt_recon_runs r ON r.account_id=a.id
                              WHERE x.created_at > now() - interval '30 days' AND {where}""", (track, *args)).fetchone()
        ok = rec['accounts'] > 0 and rec['recent'] >= rec['accounts'] and rec['open_breaks'] == 0
        steps.append(_step('RECONCILED', 'Reconciled with the broker', ok,
                           f"{rec['recent']}/{rec['accounts']} traded account(s) reconciled in 24 h · {rec['open_breaks']} open break(s)",
                           'Post-trade › Breaks: run a reconciliation and resolve each break (COREI reconciles every minute while the dispatcher runs).',
                           'Post-trade', 'breaks'))
    e2e = db.execute("""SELECT outcome, finished_at FROM tr_e2e_runs WHERE track=%s AND finished_at > now() - interval '7 days'
                         ORDER BY (outcome='PASSED') DESC, finished_at DESC LIMIT 1""", (track,)).fetchone()
    steps.append(_step('E2E_CHECK', 'End-to-end check passed', bool(e2e and e2e['outcome'] == 'PASSED'),
                       (f"passed {e2e['finished_at'].isoformat()}" if e2e and e2e['outcome'] == 'PASSED' else
                        'last run failed: open it for the step that stopped' if e2e else 'not run in 7 days'),
                       'Run the end-to-end check on an active deployment (Setup › Operate path › End-to-end check): price, signal, risk, '
                       'order, fill, position, close, flat and reconcile in one recorded run.' + ('' if track == 'PAPER' else f' It sends real {track} orders: type {track} to confirm.'),
                       'Configuration', 'operate'))
    # 1.40.0 (DEC-192): a step only the platform team can do is listed for everyone but is never a customer's "Next".
    nxt = next((s for s in steps if not s['done'] and (platform or s.get('owner') != 'PLATFORM')), None)
    done = sum(s['done'] for s in steps)
    return {'track': track, 'steps': steps, 'done': done, 'total': len(steps), 'complete': nxt is None,
            'overridden': sum(s['state'] == 'OVERRIDDEN' for s in steps),
            'next': {k: nxt[k] for k in ('key', 'title', 'detail', 'fix', 'goto')} if nxt else None}


def paper_book_breaks(db) -> dict:
    """Every paper position (account, instrument, deployment) against the signed sum of its paper fills.
    COREI is the book on Paper, so this is the reconciliation that exists: a difference means a fill was lost or doubled."""
    rows = db.execute("""WITH f AS (SELECT account_id, instrument_id, deployment_id,
                                           sum(CASE side WHEN 'BUY' THEN quantity ELSE -quantity END) AS qty
                                      FROM oms_fills WHERE mode='PAPER' GROUP BY 1, 2, 3),
                              p AS (SELECT account_id, instrument_id, deployment_id, sum(quantity) AS qty
                                      FROM pf_positions WHERE mode='PAPER' GROUP BY 1, 2, 3)
                         SELECT COALESCE(f.account_id, p.account_id) AS account_id, COALESCE(f.instrument_id, p.instrument_id) AS instrument_id,
                                COALESCE(f.deployment_id, p.deployment_id) AS deployment_id, COALESCE(f.qty, 0) AS fills, COALESCE(p.qty, 0) AS position
                           FROM f FULL JOIN p ON p.account_id=f.account_id AND p.instrument_id=f.instrument_id
                                             AND p.deployment_id IS NOT DISTINCT FROM f.deployment_id""").fetchall()
    breaks = [{'account_id': str(r['account_id']), 'instrument_id': str(r['instrument_id']),
               'deployment_id': str(r['deployment_id']) if r['deployment_id'] else None,
               'fills_qty': str(r['fills']), 'position_qty': str(r['position'])} for r in rows if r['fills'] != r['position']]
    return {'checked': len(rows), 'breaks': breaks}
