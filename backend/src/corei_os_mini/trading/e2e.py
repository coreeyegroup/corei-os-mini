"""End-to-end check: one recorded run of the whole flow on a deployment, through the same path a strategy uses.

Why it exists: the last step before Gate E (owner, 6 Dec 2026: "we do end to end flow successful"). Each stage had its
own tests; nothing proved on the owner's own installation that a price becomes a signal, passes risk, becomes an
order, fills, moves the position, closes and reconciles — in one run, with times.
Purpose: start(actor, deployment, confirm) → a run that records each step: PRICE (a fresh price on the deployment's
data, < 2 min old) → OPEN_SIGNAL (a manual BUY signal through signals.manual: the runtime's own validation, decision,
risk and execution) → OPEN_FILL → POSITION → CLOSE_SIGNAL (FLAT) → CLOSE_FILL → FLAT → RECONCILED (broker runs:
posttrade.reconcile, then no open break on the account; paper: COREI is the book). A pass writes evidence (gap
E2E-FLOW, kind TEST on paper, DEMO_RUN on DEMO). The operate path ends with it.
Responsibilities: stop at the first failed step and say why; refuse before anything is sent when the deployment is not
active, already holds a position, or the environment word was not typed for a broker deployment.
1.26.0 (CR-19): scenarios. FLOW (above) now also proves LINEAGE (each order traces to its signal, intent, fills and
the deployment's version, read back from the database alone — what a restart relies on) and, on Paper, checks the
paper book instead of passing by definition. RISK_REFUSAL engages a DEPLOYMENT kill switch (audited, with this run in
the reason, which also raises the normal kill-switch alert), sends a BUY signal, requires a refusal with a reason and
zero orders, then releases the switch it engaged (never one that was already on). Partial fills and an uncertain
(UNKNOWN) broker outcome cannot be forced safely on a real account: they are covered by the order-engine tests and by
the owner's DEMO drill in docs/GAP_REGISTER.md (CR-19).
Must never: run on LIVE (a LIVE pilot is the owner's own decision, order by order); trade over an existing position;
cancel or amend anything (a broker order left working is reported with its ID for the operator); bypass risk or order
sending (it goes through them like any signal).
Dependencies: config_store, trading.common (deployments, quote, data_source), trading.signals (manual), trading.posttrade.
Consumers: trading_api (/api/trading/e2e-checks), trading.operate (E2E_CHECK step), the Operate path page.
Architectural position: cross-stage verification over Stages 2–8 (it acts through their public paths only).
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .. import config_store as store

BACKGROUND = True
FRESH_SECONDS = 120
FILL_WAIT_SECONDS = 90
GAP = 'E2E-FLOW'
GAP_REFUSAL = 'E2E-RISK-REFUSAL'


class CheckIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    deployment_id: UUID
    confirm: str = ''
    scenario: Literal['FLOW', 'RISK_REFUSAL'] = 'FLOW'   # 1.26.0 (CR-19)


def _track(dep: dict) -> str:
    return 'PAPER' if dep['mode'] == 'PAPER' else str(dep['environment'])


def start(actor: str, data: CheckIn, confirmed: bool = True) -> dict:
    from .common import deployments
    with store.transaction('write') as db:
        deps = deployments(db, None, data.deployment_id)
        if not deps:
            raise HTTPException(404, 'Deployment not found.')
        dep = deps[0]
        track = _track(dep)
        if track == 'LIVE':
            raise HTTPException(422, 'The end-to-end check does not run on LIVE: a LIVE pilot is your own decision, order by order.')
        if track != 'PAPER' and data.confirm.strip().upper() != track:
            raise HTTPException(422, f'This sends real orders to the {track} broker account. Type {track} to confirm.')
        if track != 'PAPER' and not confirmed:
            raise HTTPException(428, 'Re-enter your password to confirm this action.')
        rid = uuid4()
        db.execute('INSERT INTO tr_e2e_runs(id, deployment_id, track, started_by, scenario) VALUES (%s,%s,%s,%s,%s)',
                   (rid, str(dep['id']), track, actor, data.scenario))
        store.audit(db, actor, 'START_E2E_CHECK', 'deployment', dep['id'], None, {'run': str(rid), 'track': track, 'scenario': data.scenario})
    if BACKGROUND:
        threading.Thread(target=run, args=(rid, actor), daemon=True, name=f'e2e-{rid}').start()
    else:
        run(rid, actor)
    return get(rid)


def get(run_id) -> dict:
    with store.transaction('read') as db:
        r = db.execute("""SELECT r.*, s.code AS strategy_code, i.symbol, a.code AS account_code FROM tr_e2e_runs r
                            JOIN cfg_deployments d ON d.id=r.deployment_id JOIN cfg_strategies s ON s.id=d.strategy_id
                            JOIN cfg_instruments i ON i.id=d.instrument_id JOIN cfg_accounts a ON a.id=d.account_id WHERE r.id=%s""",
                       (str(run_id),)).fetchone()
    if not r:
        raise HTTPException(404, 'End-to-end check not found.')
    return store.clean(r)


def listing(limit: int = 50) -> list[dict]:
    with store.transaction('read') as db:
        rows = db.execute("""SELECT r.*, s.code AS strategy_code, i.symbol, a.code AS account_code FROM tr_e2e_runs r
                               JOIN cfg_deployments d ON d.id=r.deployment_id JOIN cfg_strategies s ON s.id=d.strategy_id
                               JOIN cfg_instruments i ON i.id=d.instrument_id JOIN cfg_accounts a ON a.id=d.account_id
                              ORDER BY r.started_at DESC LIMIT %s""", (limit,)).fetchall()
    return [store.clean(r) for r in rows]


class _Run:
    def __init__(self, run_id, actor: str):
        self.id, self.actor, self.steps = run_id, actor, []

    def step(self, key: str, ok: bool, detail: str, t0: float, **extra) -> bool:
        self.steps.append({'key': key, 'ok': bool(ok), 'detail': detail[:400], 'ms': round((time.monotonic() - t0) * 1000), **extra})
        with store.transaction('write') as db:
            db.execute('UPDATE tr_e2e_runs SET steps=%s WHERE id=%s', (Jsonb(self.steps), str(self.id)))
        return ok

    def finish(self, outcome: str, dep: dict | None = None, track: str = 'PAPER', scenario: str = 'FLOW') -> None:
        with store.transaction('write') as db:
            db.execute('UPDATE tr_e2e_runs SET outcome=%s, finished_at=now() WHERE id=%s', (outcome, str(self.id)))
            if outcome == 'PASSED' and dep:
                what = ('price, signal, risk, order, fill, position, close, flat, lineage, reconciled' if scenario == 'FLOW'
                        else 'deliberate kill switch, signal refused with a reason, zero orders sent, switch released')
                db.execute("""INSERT INTO gov_evidence(id, claim, gap_ids, kind, environment, artifact, observed_on, verified_by, note)
                              VALUES (%s,%s,%s,%s,%s,%s,current_date,%s,%s)""",
                           (uuid4(), f"End-to-end {scenario.lower().replace('_', ' ')} passed on {track}: {dep['strategy_code']} {dep['instrument_symbol']} — {what}"[:500],
                            [GAP if scenario == 'FLOW' else GAP_REFUSAL], 'TEST' if track == 'PAPER' else 'DEMO_RUN', track,
                            f'e2e-check:{self.id}', self.actor, 'Recorded by the end-to-end check'))
            store.audit(db, self.actor, 'FINISH_E2E_CHECK', 'e2e_check', self.id, None, {'outcome': outcome, 'steps': len(self.steps)})


def _position(db, dep) -> Decimal:
    r = db.execute('SELECT COALESCE(sum(quantity), 0) AS q FROM pf_positions WHERE deployment_id=%s', (str(dep['id']),)).fetchone()
    return Decimal(r['q'])


def _wait_fill(order_id) -> dict:
    deadline = time.monotonic() + FILL_WAIT_SECONDS
    while True:
        with store.transaction('read') as db:
            o = db.execute('SELECT id, state, filled_qty, quantity, reasons, broker_order_id FROM oms_orders WHERE id=%s', (str(order_id),)).fetchone()
        if o['state'] in ('FILLED', 'REJECTED', 'CANCELLED', 'EXPIRED') or time.monotonic() > deadline:
            return dict(o)
        time.sleep(1)


def _signal(r: _Run, dep: dict, side: str, key: str) -> str | None:
    """A manual signal through the runtime's own path; returns the order ID it produced, or None (step failed)."""
    from . import signals
    t0 = time.monotonic()
    try:
        out = signals.manual(r.actor, signals.ManualIn(deployment_id=dep['id'], side=side, strength=60, reason=f'End-to-end check {r.id}'))
    except HTTPException as exc:
        r.step(key, False, f'refused: {exc.detail}', t0)
        return None
    with store.transaction('read') as db:
        intent = db.execute('SELECT outcome, reasons, order_id FROM tr_intents WHERE signal_id=%s ORDER BY created_at DESC LIMIT 1',
                            (out['signal']['id'],)).fetchone()
    if not intent or not intent['order_id']:
        why = '; '.join((intent or {}).get('reasons') or out['signal'].get('reasons') or []) or out['signal']['state']
        r.step(key, False, f"no order: {(intent or {}).get('outcome', out['signal']['state'])} — {why}", t0, signal=str(out['signal']['id']))
        return None
    r.step(key, True, f"{side} signal → intent {intent['outcome']} → order placed", t0, signal=str(out['signal']['id']), order=str(intent['order_id']))
    return str(intent['order_id'])


def _fill(r: _Run, order_id: str, key: str) -> bool:
    t0 = time.monotonic()
    o = _wait_fill(order_id)
    if o['state'] == 'FILLED':
        return r.step(key, True, f"filled {o['filled_qty']}", t0, order=order_id)
    if o['state'] in ('REJECTED', 'CANCELLED', 'EXPIRED'):
        return r.step(key, False, f"order {o['state'].lower()}: {'; '.join(o['reasons'] or []) or 'no reason given'}", t0, order=order_id)
    return r.step(key, False, f"no fill within {FILL_WAIT_SECONDS} s (order {o['state'].lower()}, broker ID {o['broker_order_id'] or '—'}); "
                              'it is still working: see Execution › Orders', t0, order=order_id)


def run(run_id, actor: str) -> None:
    from . import posttrade
    from .common import data_source, deployments, quote
    r = _Run(run_id, actor)
    dep, track = None, 'PAPER'
    try:
        t0 = time.monotonic()
        with store.transaction('read') as db:
            row = db.execute('SELECT deployment_id, track, scenario FROM tr_e2e_runs WHERE id=%s', (str(run_id),)).fetchone()
            dep = (deployments(db, None, row['deployment_id']) or [None])[0]
            track, scenario = row['track'], row['scenario']
            if not dep or dep['status'] != 'ACTIVE':
                r.step('START', False, 'the deployment is not active: activate it first (Strategies › Deployments)', t0)
                return r.finish('FAILED')
            held = _position(db, dep)
            if held != 0:
                r.step('START', False, f'the deployment already holds a position ({held}): close it first; the check never trades over a position', t0)
                return r.finish('FAILED')
            q = quote(db, dep['account_id'], dep['instrument_id'], data_source(db, dep))
        if not q:
            r.step('PRICE', False, 'no price for this instrument: Market data › Sources (is the collector running?)', t0)
            return r.finish('FAILED')
        from ..md import markets
        from . import reference
        market = markets.market_for(dep.get('instrument_market'), q['broker_symbol'], dep.get('platform') or '', dep.get('asset_class') or '')
        with store.transaction('read') as db:
            is_open = reference.is_open(db, market, datetime.now(timezone.utc), dep.get('instrument_id'))
        if not is_open:
            r.step('PRICE', False, f'{market} is closed now: run the check during its trading hours (nothing was sent)', t0)
            return r.finish('FAILED')
        age = (datetime.now(timezone.utc) - q['received_at']).total_seconds()
        if not r.step('PRICE', age <= FRESH_SECONDS, f"{q['broker_symbol']} bid {q['bid']} ask {q['ask']}, {age:.0f} s old" +
                      ('' if age <= FRESH_SECONDS else f' (too old: more than {FRESH_SECONDS} s)'), t0):
            return r.finish('FAILED')
        if scenario == 'RISK_REFUSAL':
            return _refusal(r, dep, track)
        order = _signal(r, dep, 'BUY', 'OPEN_SIGNAL')
        opened = order
        if not order or not _fill(r, order, 'OPEN_FILL'):
            return r.finish('FAILED')
        t0 = time.monotonic()
        with store.transaction('read') as db:
            pos = _position(db, dep)
        if not r.step('POSITION', pos > 0, f'position {pos}', t0):
            return r.finish('FAILED')
        order = _signal(r, dep, 'FLAT', 'CLOSE_SIGNAL')
        if not order or not _fill(r, order, 'CLOSE_FILL'):
            return r.finish('FAILED')
        t0 = time.monotonic()
        with store.transaction('read') as db:
            pos = _position(db, dep)
        if not r.step('FLAT', pos == 0, f'position {pos}', t0):
            return r.finish('FAILED')
        t0 = time.monotonic()
        with store.transaction('read') as db:
            ok, detail = _lineage(db, dep, [opened, order])
        if not r.step('LINEAGE', ok, detail, t0):
            return r.finish('FAILED')
        t0 = time.monotonic()
        if track == 'PAPER':
            from .operate import paper_book_breaks
            with store.transaction('read') as db:
                book = paper_book_breaks(db)
            if not r.step('RECONCILED', not book['breaks'], f"paper book: {book['checked']} position(s) checked against their fills, "
                          f"{len(book['breaks'])} differ" + ('' if not book['breaks'] else ': Post-trade › Positions'), t0):
                return r.finish('FAILED')
        else:
            posttrade.reconcile(dep['account_id'], 'e2e-check')
            with store.transaction('read') as db:
                n = db.execute("SELECT count(*) AS n FROM pt_breaks WHERE account_id=%s AND state='OPEN'", (str(dep['account_id']),)).fetchone()['n']
            if not r.step('RECONCILED', n == 0, f'{n} open break(s) on the account after reconciling' + ('' if n == 0 else ': Post-trade › Breaks'), t0):
                return r.finish('FAILED')
        r.finish('PASSED', dep, track, 'FLOW')
    except Exception as exc:  # noqa: BLE001 - a check that breaks is recorded as failed with the reason, never silent
        r.step('ERROR', False, f'{type(exc).__name__}: {exc}', time.monotonic())
        r.finish('FAILED')


def _lineage(db, dep: dict, orders: list[str]) -> tuple[bool, str]:
    """Each order of the run, read back from the database alone: signal → intent → order → fills on this deployment and
    its version (what a restart relies on). The deployment's evidence run is named when it has one."""
    rows = db.execute("""SELECT o.id, o.deployment_id, i.signal_id, s.deployment_id AS signal_deployment, d.strategy_version_id,
                                (SELECT count(*) FROM oms_fills f WHERE f.order_id=o.id AND f.deployment_id=o.deployment_id) AS fills
                           FROM oms_orders o LEFT JOIN tr_intents i ON i.order_id=o.id LEFT JOIN tr_signals s ON s.id=i.signal_id
                           LEFT JOIN cfg_deployments d ON d.id=o.deployment_id WHERE o.id = ANY(%s::uuid[])""", (orders,)).fetchall()
    broken = [str(x['id'])[:8] for x in rows if not (x['signal_id'] and str(x['signal_deployment']) == str(dep['id'])
                                                     and str(x['deployment_id']) == str(dep['id']) and x['fills'] > 0
                                                     and str(x['strategy_version_id']) == str(dep['strategy_version_id']))]
    ev = db.execute('SELECT evidence_backtest_id FROM cfg_deployments WHERE id=%s', (str(dep['id']),)).fetchone()
    tail = f" · evidence run {str(ev['evidence_backtest_id'])[:8]}" if ev and ev['evidence_backtest_id'] else ' · no evidence run linked (Strategies › Deployments)'
    if len(rows) != len(orders) or broken:
        return False, f"trail broken for order(s) {', '.join(broken) or 'missing'}: signal, intent, fills or version do not link"
    return True, f'{len(rows)} order(s): signal → intent → order → fill → deployment v{dep.get("version_number") or "?"} all linked{tail}'


def _refusal(r: _Run, dep: dict, track: str) -> None:
    """RISK_REFUSAL: a deliberate kill switch on this deployment; the signal must be refused and send nothing."""
    from . import risk
    t0 = time.monotonic()
    with store.transaction('read') as db:
        already = [k for k in risk.engaged(db, {'DEPLOYMENT': str(dep['id'])}) if k['scope'] == 'DEPLOYMENT']
        started = db.execute('SELECT now() AS t').fetchone()['t']
    switch = None
    if already:
        r.step('KILL_SWITCH', True, 'a kill switch was already on for this deployment: used as is (it stays on)', t0)
    else:
        switch = risk.engage(r.actor, risk.KillIn(scope='DEPLOYMENT', target_id=dep['id'],
                                                   reason=f'End-to-end check {r.id}: deliberate risk refusal (released by the check)'))
        r.step('KILL_SWITCH', True, 'kill switch engaged on this deployment (audited; the normal alert is sent)', t0, switch=str(switch['id']))
    try:
        from . import signals
        t0 = time.monotonic()
        try:
            out = signals.manual(r.actor, signals.ManualIn(deployment_id=dep['id'], side='BUY', strength=60, reason=f'End-to-end check {r.id} (refusal)'))
            sig = out['signal']
        except HTTPException as exc:
            sig = {'id': None, 'state': 'REFUSED', 'reasons': [str(exc.detail)]}
        with store.transaction('read') as db:
            intent = db.execute('SELECT outcome, reasons, order_id FROM tr_intents WHERE signal_id=%s ORDER BY created_at DESC LIMIT 1',
                                (sig['id'],)).fetchone() if sig['id'] else None
            # Risk judges an order record, so a refused order exists as REJECTED; it must never have left COREI.
            made = db.execute('SELECT state, reasons, broker_order_id FROM oms_orders WHERE deployment_id=%s AND created_at >= %s',
                              (str(dep['id']), started)).fetchall()
        sent = [o for o in made if o['state'] != 'REJECTED' or o['broker_order_id']]
        killed = [o for o in made if any('KILL_SWITCH' in str(x) for x in (o['reasons'] or []))]
        why = ('; '.join(str(x) for o in killed for x in (o['reasons'] or []))[:200]
               or '; '.join((intent or {}).get('reasons') or sig.get('reasons') or []) or (intent or {}).get('outcome') or sig['state'])
        ok = not sent and (bool(killed) or not made)
        r.step('REFUSED', ok, (f'refused with a reason: {why} · 0 orders sent' + (f' ({len(made)} order record(s) kept as REJECTED for audit)' if made else '')
                               if ok else f'{len(sent)} order(s) left COREI despite the kill switch'), t0, signal=str(sig['id']) if sig['id'] else None)
    finally:
        if switch:
            t0 = time.monotonic()
            risk.release(r.actor, switch['id'], f'End-to-end check {r.id}: refusal scenario finished')
            r.step('RELEASED', True, 'the kill switch this check engaged is released (audited)', t0)
    r.finish('PASSED' if all(s['ok'] for s in r.steps) else 'FAILED', dep, track, 'RISK_REFUSAL')
