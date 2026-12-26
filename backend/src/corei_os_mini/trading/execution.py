"""Order dispatcher (Stage 7 · Execution intelligence): real orders to demo and live accounts, safely.

Why it exists: a real order must be on record as SUBMITTED before it leaves COREI, and whatever happens next — an
answer, a refusal, silence — must be recorded exactly. The order engine (oms) cannot do this inside its transaction,
because a broker call must never hold a database transaction open; this module does it in three short steps.
Purpose:
  dispatch   APPROVED BROKER orders (not held for four-eyes): last gate (kill switches, order sending, adapter),
             optional broker pre-check (MT5 order_check), SUBMITTED committed, then the adapter call, then the
             broker's answer applied in a new transaction: fills (once per deal ticket), ACKNOWLEDGED with the broker's
             order number, REJECTED with its reason — or UNKNOWN when no answer came.
  sync       working and UNKNOWN orders are looked up at the broker by their tag (MT5 comment, Upstox tag) every few
             seconds: new deals become fills; cancelled, rejected or expired orders are closed; a SUBMITTED order left
             by a crash becomes UNKNOWN first. Nothing is ever sent again to find out.
  cancel     CANCEL_PENDING is committed, then the broker is asked, then the result is looked up.
  streams    1.21.0: Upstox accounts with today's login keep a portfolio stream; each pushed order update runs the same
             look-up at once (trading.upstox_portfolio), so fills and rejections show in about a second, not 15 s.
  replace    an amendment left REPLACE_PENDING (no answer) is looked up: the new price working at the broker applies it;
             otherwise it waits for an operator (alerted), never amended again blindly.
Must never: send an order that risk refused or that a kill switch now blocks; send an UNKNOWN order again; hold a
transaction during a broker call; apply a broker deal twice (oms_fills.broker_deal_id is unique per account).
Dependencies: trading.oms (state machine and fills), trading.brokers (adapters), trading.risk (kill switches),
config_store. Consumers: oms.ticket/flatten and signals (dispatch_soon), the background loop (start), trading_api.
Architectural position: Stage 7, between the order engine and the broker.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time as _time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID

from fastapi import HTTPException

from .. import config_store as store
from . import adapters, brokers, oms, risk
from .common import D, ZERO, settings

log = logging.getLogger('corei.execution')
_wake = threading.Event()
_started = threading.Lock()
_running = {'thread': None}
STATUS: dict = {'last_dispatch_at': None, 'last_sync_at': None, 'sent': 0, 'unknown': 0, 'errors': []}
WORKING = ('ACKNOWLEDGED', 'PARTIALLY_FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING', 'UNKNOWN')


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dec(v) -> Decimal | None:
    try:
        d = Decimal(str(v))
        return d if d.is_finite() else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _lock(db, order_id) -> dict | None:
    row = db.execute('SELECT * FROM oms_orders WHERE id=%s FOR UPDATE', (str(order_id),)).fetchone()
    return dict(row) if row else None


# ---------- the gate just before sending ----------

def _live_blocked(db) -> bool:
    from .. import platform_mode
    return platform_mode.live_blocked(db)


def gate(db, o: dict) -> tuple[str | None, list[str]]:
    """(adapter, reasons): what still stops this approved order now (a kill switch engaged after approval, order
    sending turned off, no adapter). Cheap, so it runs before the broker pre-check; the full risk recheck against the
    book as it is now runs under the order lock just before SUBMITTED (recheck, 1.47.0)."""
    reasons: list[str] = []
    dep = db.execute('SELECT strategy_id FROM cfg_deployments WHERE id=%s', (str(o['deployment_id']),)).fetchone() if o.get('deployment_id') else None
    scopes = {'ACCOUNT': str(o['account_id']), 'INSTRUMENT': str(o['instrument_id']), 'DEPLOYMENT': str(o['deployment_id']) if o.get('deployment_id') else None,
              'STRATEGY': str(dep['strategy_id']) if dep else None}
    for k in risk.engaged(db, scopes):
        if not (o.get('source') == 'FLATTEN' and o.get('reduce_only')):
            reasons.append(f"KILL_SWITCH_{k['scope']}: {k['reason']}")
    env = db.execute('SELECT c.environment FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id=%s',
                     (str(o['account_id']),)).fetchone()['environment']
    if not (store.execution_controls(db).get(env) or {}).get('trading_enabled'):
        reasons.append(f'ORDER_SENDING_OFF_{env}: order sending is off for {env} accounts')
    elif env == 'LIVE' and _live_blocked(db):
        from .. import platform_mode
        reasons.append(platform_mode.LIVE_BLOCKED_REASON)
    elif env == 'LIVE':
        # Checked again here, at the last moment: a switch turned on earlier, an exception that expired or a limit
        # removed since cannot let new LIVE risk through. Orders that only reduce a position still go.
        from . import readiness
        policy = readiness.live_policy(db)
        if not policy['ok'] and readiness.adds_risk(db, o):
            reasons.append('LIVE_POLICY_UNMET: ' + '; '.join(u['detail'] for u in policy['unmet'])[:900])
    if env in ('DEMO', 'LIVE'):
        from . import readiness, setup_gates
        hard = setup_gates.hard_reason(db, env, o['account_id']) if readiness.adds_risk(db, o) else None
        if hard:
            reasons.append(hard)
    if env == 'DEMO':
        from . import governance, readiness
        if governance.risk_policy(db)['enforce_demo_at_dispatch'] and readiness.adds_risk(db, o):
            unmet = governance.demo_unmet(db, [o['account_id']])
            if unmet:
                reasons.append('DEMO_POLICY_UNMET: ' + '; '.join(u['detail'] for u in unmet)[:900])
    cap = brokers.capability(db, o['account_id'])
    reasons += cap['reasons']
    if not o.get('broker_symbol'):
        reasons.append('NO_BROKER_SYMBOL: map the instrument to this account\'s broker symbol (Setup › Instruments › mapping)')
    return cap.get('adapter'), reasons


def _plan_note(db, o: dict, name: str, reason: str) -> None:
    """An order that came from a cockpit plan: tell the plan's history what became of it (EX-09)."""
    if o.get('source') == 'COCKPIT':
        from . import cockpit
        cockpit.order_note(db, o, name, reason[:1500])


def _recheck_clock() -> datetime:
    """The clock the pre-send recheck reads. Its own function so a test whose orders and prices carry a fixed date can
    set it without moving the dispatcher's other timers."""
    return _now()


def recheck(db, o: dict, now: datetime | None = None) -> list[str]:
    """1.47.0 (EX-01): the reasons an approved broker order may no longer be sent — checked under the order lock, at the
    moment before SUBMITTED. An order can wait between approval and sending (a second person's release, the rate
    limit, a restart, a busy dispatcher); a limit lowered, a grant revoked or a lifetime ended meanwhile must count.
    Runs every admission check again (risk.check, phase DISPATCH) against the book as it is now, without this order's
    own reservation. An order that only reduces a position passes as it does at admission. The decision is recorded
    (risk_decisions) whether it passes or not."""
    now = now or _recheck_clock()
    reasons: list[str] = []
    if o.get('expires_at') and o['expires_at'] <= now:
        return [f"ORDER_EXPIRED: its lifetime ended at {o['expires_at']:%Y-%m-%d %H:%M} UTC before it could be sent"]
    flatten = bool(o.get('reduce_only'))
    if not flatten and o.get('created_by'):
        # The person (or the person an automatic plan acts for) must still be allowed to trade this account and market.
        from ..access import people as _people
        try:
            oms.require_trading_account(db, o['created_by'], o['account_id'])
            _people.org_may_place(db, o['account_id'])
            _people.person_may_place(db, o['created_by'], o['account_id'], o['instrument_id'], quantity=D(o['quantity']),
                                     price=o.get('limit_price') or o.get('stop_price'), at=now)
        except HTTPException as exc:
            reasons.append(f'PERMISSION_CHANGED: {exc.detail}')
    dep = next(iter(oms.deployments(db, None, o['deployment_id'])), None) if o.get('deployment_id') else None
    if dep and dep['status'] != 'ACTIVE' and not flatten:
        reasons.append('DEPLOYMENT_NOT_ACTIVE: the deployment was paused or stopped after the order was approved')
    pin = oms._decision_quote(db, o)
    q = oms.pinned_quote(db, o['account_id'], o['instrument_id'], pin, dep) if pin else None
    q = q or oms.quote(db, o['account_id'], o['instrument_id'])
    verdict = risk.check(db, o, dep, now, q, flatten=flatten, phase='DISPATCH')
    return reasons + [r for r in verdict['reasons'] if r not in reasons]


# ---------- dispatch ----------

def dispatch(limit: int = 50) -> dict:
    ids = []
    with store.transaction('read') as db:
        ids = [r['id'] for r in db.execute("SELECT id FROM oms_orders WHERE mode='BROKER' AND state='APPROVED' AND NOT hold_for_approval "
                                           'ORDER BY created_at LIMIT %s', (limit,)).fetchall()]
    out = {'sent': 0, 'rejected': 0, 'unknown': 0}
    for oid in ids:
        try:
            r = send_one(oid)
        except Exception:  # noqa: BLE001 - one order's failure never stops the others
            log.exception('dispatch failed for order %s', oid)
            continue
        if r:
            out[{'REJECTED': 'rejected', 'UNKNOWN': 'unknown'}.get(r.get('state'), 'sent')] += 1
    STATUS['last_dispatch_at'] = _now().isoformat()
    STATUS['sent'] += out['sent']
    return out


def send_one(order_id) -> dict | None:
    """One approved order to its broker. Returns the order after the broker's answer (or None if not ours to send)."""
    with store.transaction('read') as db:
        o = db.execute("SELECT * FROM oms_orders WHERE id=%s AND state='APPROVED' AND mode='BROKER' AND NOT hold_for_approval", (str(order_id),)).fetchone()
        if not o:
            return None
        o = dict(o)
        cfg = settings(db)
        adapter, reasons = gate(db, o)
    if reasons:
        return _reject(order_id, reasons, sent=False)
    payload = brokers.mt5_order(o, o['broker_symbol'], int(cfg['broker_magic']), int(cfg['max_deviation_points'])) if adapter == 'MT5_BRIDGE' else None
    # Pre-check at the broker (MT5 order_check): margin, volume, price and trading rules, without trading.
    if adapter == 'MT5_BRIDGE' and cfg.get('pre_check_orders'):
        try:
            check = brokers.mt5_call(o['account_id'], 'dispatcher', 'trade', {'action': 'check', 'order': payload}, 'Pre-check an order at the broker', 20)
        except (brokers.NotSent, brokers.Lost) as exc:
            return _reject(order_id, [f'PRE_CHECK_FAILED: {exc}'], sent=False)
        bad = [r for r in check.get('results') or [] if not r.get('ok')]
        if check.get('error') or bad:
            return _reject(order_id, [f"BROKER_CHECK: {check.get('error') or bad[0].get('text')} ({(bad[0] if bad else {}).get('retcode')})"],
                           sent=False, detail={'check': check.get('results')})
    # The connection's order rate: when it is used up the order stays APPROVED (nothing sent) and the next dispatch
    # checks it again from the gate.
    try:
        brokers.throttle(o['account_id'], exchange=brokers.exchange_of(o), action='PLACE')
    except brokers.Throttled:
        STATUS['throttled'] = STATUS.get('throttled', 0) + 1
        return None
    # SUBMITTED is committed before anything leaves COREI.
    with store.transaction('write') as db:
        locked = db.execute("SELECT * FROM oms_orders WHERE id=%s AND state='APPROVED' AND NOT hold_for_approval FOR UPDATE SKIP LOCKED",
                            (str(order_id),)).fetchone()
        if not locked:
            return None  # another dispatcher has it, or it was cancelled meanwhile
        checked_adapter, blockers = gate(db, locked)
        if checked_adapter != adapter and not blockers:
            blockers.append('ADAPTER_CHANGED: the route changed during broker pre-check')
        if not blockers:
            blockers = recheck(db, dict(locked))
        if blockers:
            _plan_note(db, dict(locked), 'ORDER_REFUSED', 'refused when it was to be sent: ' + '; '.join(blockers))
            return _reject_locked(db, dict(locked), blockers, sent=False)
        o = oms._move(db, dict(locked), 'SUBMITTED', 'execution', {'adapter': adapter, 'tag': o['broker_tag'], 'symbol': o['broker_symbol']},
                      submitted_at=_now(), adapter=adapter)
    try:
        ad = adapters.get(adapter)   # the adapter contract (S-1.1): every provider is called the same way
        return ad.settle(order_id, ad.place(o, payload, cfg, 'dispatcher'))
    except brokers.NotSent as exc:
        return _settle(order_id, 'REJECTED', {'not_sent': True, 'reason': str(exc)}, reasons=[f'NOT_SENT: {exc}'])
    except brokers.Refused as exc:
        return _settle(order_id, 'REJECTED', {'broker': str(exc)}, reasons=[f'BROKER_REFUSED: {exc}'])
    except brokers.Lost as exc:
        STATUS['unknown'] += 1
        out = _settle(order_id, 'UNKNOWN', {'reason': str(exc), 'next': 'COREI looks the order up at the broker by its tag; it is never sent again'})
        with store.transaction('write') as db:
            oms._alert(db, 'CRITICAL', 'Order outcome unknown', f"{o['broker_symbol']} {o['side']} {o['quantity']}: {exc}. COREI is checking the broker.")
        return out


def _reject(order_id, reasons: list[str], sent: bool, detail: dict | None = None) -> dict:
    with store.transaction('write') as db:
        o = _lock(db, order_id)
        if o['state'] != 'APPROVED':
            return store.clean(o)
        return _reject_locked(db, o, reasons, sent, detail)


def _reject_locked(db, o: dict, reasons: list[str], sent: bool, detail: dict | None = None) -> dict:
    db.execute('INSERT INTO risk_decisions(id, order_id, account_id, instrument_id, side, requested_qty, approved, reasons, inputs, deployment_id) '
               'VALUES (gen_random_uuid(),%s,%s,%s,%s,%s,false,%s,%s,%s)',
               (str(o['id']), str(o['account_id']), str(o['instrument_id']), o['side'], o['quantity'], json.dumps(reasons),
                json.dumps({'stage': 'dispatch', 'sent': sent}), str(o['deployment_id']) if o.get('deployment_id') else None))
    out = oms._move(db, o, 'REJECTED', 'execution', {'reasons': reasons, 'sent': sent, **(detail or {})}, reasons=json.dumps(reasons))
    oms._alert(db, 'WARNING', f"Order not sent: {o.get('broker_symbol')} {o['side']} {D(o['quantity']).normalize()}", '; '.join(reasons)[:1500])
    return store.clean(out)


def _settle(order_id, to: str, detail: dict, reasons: list[str] | None = None) -> dict:
    with store.transaction('write') as db:
        o = _lock(db, order_id)
        if to not in oms.TRANSITIONS.get(o['state'], set()):
            return store.clean(o)
        fields = {'reasons': json.dumps(reasons)} if reasons else {}
        return store.clean(oms._move(db, o, to, 'execution', detail, **fields))


# ---------- applying the broker's answer ----------

def apply_mt5(order_id, reply: dict) -> dict:
    """The bridge's answer to a send: fills per deal, ACKNOWLEDGED for a placed pending order, REJECTED with the
    terminal's reason; a reply showing the tag was already at the broker is applied like a look-up."""
    with store.transaction('write') as db:
        o = _lock(db, order_id)
        if reply.get('duplicate'):
            return store.clean(_apply_found(db, o, reply.get('found') or {}, 'broker'))
        results = reply.get('results') or []
        if reply.get('error') and not results:  # the bridge refused before sending anything (unknown symbol, bad action)
            return store.clean(oms._move(db, o, 'REJECTED', 'broker', {'reasons': [reply['error']], 'sent': False}, reasons=json.dumps([reply['error']])))
        now = _now()
        failed = None
        for r in results:
            if not r.get('ok'):
                failed = r
                break
            vol, price = _dec(r.get('volume')) or ZERO, _dec(r.get('price')) or ZERO
            if r.get('deal') and vol > 0 and price > 0:
                o = oms._fill(db, o, vol, price, None, 'broker', now, deal_id=str(r['deal']),
                              detail={'retcode': r.get('retcode'), 'broker_order': r.get('order'), 'via': reply.get('via')})
                if o.get('broker_order_id') is None and r.get('order'):
                    db.execute('UPDATE oms_orders SET broker_order_id=%s WHERE id=%s', (str(r['order']), str(order_id)))
            elif o['state'] == 'SUBMITTED':
                o = oms._move(db, o, 'ACKNOWLEDGED', 'broker', {'retcode': r.get('retcode'), 'text': r.get('text'), 'broker_order': r.get('order'),
                                                               'via': reply.get('via')}, broker_order_id=str(r.get('order') or ''), acknowledged_at=now)
        if failed:
            text = f"BROKER_{failed.get('retcode')}: {failed.get('text') or failed.get('error') or 'refused'}"
            if D(o['filled_qty']) > 0:
                o = oms._move(db, o, 'CANCELLED', 'broker', {'reason': f'rest not done: {text}', 'result': failed}, completed_at=now)
            else:
                o = oms._move(db, o, 'REJECTED', 'broker', {'reasons': [text], 'result': failed}, reasons=json.dumps([text]), completed_at=now)
                oms._alert(db, 'WARNING', f"Broker refused {o.get('broker_symbol')} {o['side']} {D(o['quantity']).normalize()}", text)
        elif o['state'] == 'SUBMITTED':
            o = oms._move(db, o, 'ACKNOWLEDGED', 'broker', {'note': 'sent; waiting for the deal'}, acknowledged_at=now)
        return store.clean(o)


def _apply_found(db, o: dict, found: dict, actor: str) -> dict:
    """What the broker holds under this order's tag → the order's state. Deals become fills (once each). An order
    found by its tag (after an unanswered send) gets the broker's order ID on record, so later cancels, amendments,
    look-ups and reconciliation use it."""
    now = _now()
    seen_id = found.get('broker_order_id') or next((str(x['ticket']) for x in (found.get('orders') or []) + (found.get('history_orders') or [])
                                                    if x.get('ticket')), None)
    if seen_id and not o.get('broker_order_id'):
        o = dict(db.execute('UPDATE oms_orders SET broker_order_id=%s, updated_at=now() WHERE id=%s RETURNING *', (seen_id, str(o['id']))).fetchone())
        db.execute('INSERT INTO oms_order_events(order_id, state_from, state_to, detail, actor) VALUES (%s,%s,%s,%s,%s)',
                   (str(o['id']), o['state'], o['state'], json.dumps({'found_broker_order_id': seen_id}), actor))
    for d in sorted(found.get('deals') or [], key=lambda x: str(x.get('time'))):
        vol, price = _dec(d.get('volume')) or ZERO, _dec(d.get('price')) or ZERO
        if vol <= 0 or price <= 0 or d.get('side') != o['side']:
            continue
        if o['state'] in ('FILLED', 'CANCELLED', 'REJECTED', 'EXPIRED'):
            break
        if o['state'] in ('SUBMITTED',):
            o = oms._move(db, o, 'ACKNOWLEDGED', actor, {'found': 'deal at the broker'}, acknowledged_at=now)
        o = oms._fill(db, o, min(vol, D(o['quantity']) - D(o['filled_qty'])), price, None, actor, now, deal_id=str(d.get('ticket')),
                      detail={'found_by_tag': True, 'broker_time': d.get('time')})
    open_orders = found.get('orders') or []
    if o['state'] == 'REPLACE_PENDING' and open_orders:
        want = ((o.get('pending_replace') or {}).get('changes') or {}) if isinstance(o.get('pending_replace'), dict) else {}
        target = want.get('limit_price') or want.get('stop_price')
        seen = _dec(open_orders[0].get('price_open'))
        if target is not None and seen is not None and seen == D(target) and set(want) <= {'limit_price', 'stop_price'}:
            o = oms.close_replace(db, o, True, actor, {'found': 'the new price is working at the broker'})
    if o['state'] in ('UNKNOWN', 'SUBMITTED') and open_orders:
        o = oms._move(db, o, 'ACKNOWLEDGED', actor, {'found': 'working at the broker', 'ticket': open_orders[0].get('ticket')},
                      broker_order_id=str(open_orders[0].get('ticket')), acknowledged_at=now)
    elif not open_orders and o['state'] in ('ACKNOWLEDGED', 'PARTIALLY_FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING', 'UNKNOWN'):
        done = [h for h in found.get('history_orders') or [] if h.get('state') in ('CANCELED', 'REJECTED', 'EXPIRED')]
        if done:
            kind = done[-1]['state']
            to = 'EXPIRED' if kind == 'EXPIRED' else 'REJECTED' if kind == 'REJECTED' and D(o['filled_qty']) == 0 else 'CANCELLED'
            if to == 'REJECTED' and 'REJECTED' not in oms.TRANSITIONS.get(o['state'], set()):
                to = 'CANCELLED'
            if to in oms.TRANSITIONS.get(o['state'], set()):
                o = oms._move(db, o, to, actor, {'found': f'{kind.lower()} at the broker', 'ticket': done[-1].get('ticket')}, completed_at=now)
    return o


# ---------- looking orders up ----------

def check_one(order_id, actor: str = 'execution') -> dict | None:
    """Ask the broker what it holds under this order's tag and apply it. Lookups only — never a new order."""
    with store.transaction('read') as db:
        o = db.execute('SELECT * FROM oms_orders WHERE id=%s', (str(order_id),)).fetchone()
    if not o or o['mode'] != 'BROKER' or not o['broker_tag']:
        return None
    o = dict(o)
    now = _now()
    try:
        found = adapters.get(o['adapter'] or brokers_adapter(o['account_id']) or 'MT5_BRIDGE').lookup(o, actor)
    except (brokers.NotSent, brokers.Lost, brokers.Refused) as exc:
        with store.transaction('write') as db:
            db.execute('UPDATE oms_orders SET last_check_at=%s, last_check=%s, checks=checks+1 WHERE id=%s',
                       (now, json.dumps({'ok': False, 'error': str(exc)[:300]}), str(order_id)))
        return None
    with store.transaction('write') as db:
        cur = _lock(db, order_id)
        before = cur['state']
        if cur['state'] == 'SUBMITTED':  # left by a crash between the send and its answer
            cur = oms._move(db, cur, 'UNKNOWN', actor, {'reason': 'no answer recorded for the send; looking it up'})
        cur = _apply_found(db, cur, found, actor)
        nothing = not any(found.get(k) for k in ('deals', 'orders', 'positions', 'history_orders'))
        summary = {'ok': True, 'deals': len(found.get('deals') or []), 'open': len(found.get('orders') or []),
                   'history': len(found.get('history_orders') or []), 'nothing_at_broker': nothing}
        db.execute('UPDATE oms_orders SET last_check_at=%s, last_check=%s, checks=checks+1 WHERE id=%s', (now, json.dumps(summary), str(order_id)))
        if cur['state'] == 'UNKNOWN' and nothing and (cur['checks'] or 0) in (2, 20):
            oms._alert(db, 'CRITICAL', 'Order still unknown: the broker shows nothing under its tag',
                       f"{cur.get('broker_symbol')} {cur['side']} {cur['quantity']} (tag {cur['broker_tag']}). Check the terminal; then resolve it on "
                       'Execution › Orders. It will not be sent again.')
        if cur['state'] == 'REPLACE_PENDING' and (cur['checks'] or 0) in (2, 20):
            oms._alert(db, 'WARNING', 'Order amendment still unconfirmed',
                       f"{cur.get('broker_symbol')} {cur['side']} (tag {cur['broker_tag']}): the broker has not shown the new terms. Check the "
                       'terminal, then resolve the amendment on Execution › Orders. It will not be amended again blindly.')
        if cur['state'] != before:
            log.info('order %s %s → %s by look-up', order_id, before, cur['state'])
        return store.clean(cur)


def brokers_adapter(account_id) -> str | None:
    with store.transaction('read') as db:
        return brokers.capability(db, account_id).get('wanted')


def acknowledged(order_id, broker_order_id) -> dict:
    """A send the broker accepted with an order ID (API brokers): ACKNOWLEDGED, then looked up for fills."""
    with store.transaction('write') as db:
        cur = _lock(db, order_id)
        cur = oms._move(db, cur, 'ACKNOWLEDGED', 'broker', {'broker_order_id': broker_order_id}, broker_order_id=str(broker_order_id or ''),
                        acknowledged_at=_now())
    return check_one(order_id, 'dispatcher') or cur


def upstox_found(o: dict, actor: str) -> dict:
    """Upstox order history and trades in the bridge's 'tagged' shape."""
    up = brokers.Upstox(o['account_id'], actor, 'Look an order up at Upstox')
    hist = up.history(order_id=o['broker_order_id']) if o.get('broker_order_id') else up.history(tag=o['broker_tag'])
    hist = hist if isinstance(hist, list) else [hist]
    last = hist[-1] if hist else None
    found: dict = {'orders': [], 'history_orders': [], 'deals': [], 'positions': []}
    if not last:
        return found
    state = brokers.UPSTOX_STATE.get(str(last.get('status') or '').lower(), 'ACKNOWLEDGED')
    ticket = last.get('order_id')
    found['broker_order_id'] = str(ticket) if ticket else None
    if state in ('ACKNOWLEDGED', 'SUBMITTED', 'CANCEL_PENDING'):
        row = {'ticket': ticket, 'state': 'PLACED'}
        if 'pending' not in str(last.get('status') or '').lower():   # a settled working order shows its current price
            row['price_open'] = last.get('trigger_price') if str(last.get('order_type') or '').upper() == 'SL-M' else last.get('price')
        found['orders'].append(row)
    elif state in ('CANCELLED', 'REJECTED'):
        found['history_orders'].append({'ticket': ticket, 'state': 'CANCELED' if state == 'CANCELLED' else 'REJECTED', 'comment': last.get('status_message')})
    for t in up.trades(ticket) if ticket else []:
        found['deals'].append({'ticket': t.get('trade_id'), 'side': str(t.get('transaction_type') or '').upper(), 'volume': str(t.get('quantity')),
                               'price': str(t.get('average_price') or t.get('price')), 'time': t.get('exchange_timestamp') or t.get('order_timestamp')})
    return found


def sync(now: datetime | None = None, limit: int = 50) -> dict:
    """Working, cancel-pending, UNKNOWN and stale SUBMITTED broker orders: look each up when due."""
    now = now or _now()
    with store.transaction('read') as db:
        cfg = settings(db)
        every = int(cfg.get('unknown_check_seconds') or 15)
        stale = now - timedelta(seconds=int(cfg.get('broker_timeout_seconds') or 30) + 30)
        rows = db.execute("""SELECT id FROM oms_orders WHERE mode='BROKER' AND broker_tag IS NOT NULL
                               AND ((state = ANY(%s) AND (last_check_at IS NULL OR last_check_at < %s))
                                    OR (state='SUBMITTED' AND submitted_at < %s))
                             ORDER BY updated_at LIMIT %s""", (list(WORKING), now - timedelta(seconds=every), stale, limit)).fetchall()
    n = 0
    for r in rows:
        try:
            check_one(r['id'], 'execution')
            n += 1
        except Exception:  # noqa: BLE001
            log.exception('look-up failed for order %s', r['id'])
    STATUS['last_sync_at'] = now.isoformat()
    return {'checked': n, 'ended': end_of_life(now)}


def end_of_life(now: datetime | None = None, limit: int = 50) -> int:
    """1.47.0 (EX-07): broker orders whose own end (expires_at) has passed. One not sent yet (waiting for a second
    person, or for the rate limit) is refused and never sent. One working at the broker is cancelled there through the
    normal cancel path: CANCEL_PENDING is committed first, then the broker is asked, then the order is looked up — the
    final state comes from the broker, never from the clock alone. A fill that arrives first still counts."""
    now = now or _now()
    with store.transaction('read') as db:
        rows = db.execute("""SELECT id, state FROM oms_orders WHERE mode='BROKER' AND expires_at IS NOT NULL AND expires_at <= %s
                               AND state IN ('APPROVED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED') ORDER BY expires_at LIMIT %s""", (now, limit)).fetchall()
    n = 0
    for r in rows:
        try:
            with store.transaction('write') as db:
                o = _lock(db, r['id'])
                if not o or not o['expires_at'] or o['expires_at'] > now:
                    continue
                why = f"ORDER_EXPIRED: its lifetime ended at {o['expires_at']:%Y-%m-%d %H:%M} UTC"
                if o['state'] == 'APPROVED':
                    _plan_note(db, o, 'ORDER_ENDED', why + ' before it was sent; it was never sent')
                    _reject_locked(db, o, [why + ' before it was sent'], sent=False)
                    n += 1
                    continue
                if o['state'] not in ('ACKNOWLEDGED', 'PARTIALLY_FILLED'):
                    continue
                _plan_note(db, o, 'ORDER_ENDED', why + ': cancel asked at the broker (a fill that arrives first still counts)')
                oms._move(db, o, 'CANCEL_PENDING', 'lifetime', {'reason': why})
            cancel_at_broker('lifetime', r['id'])
            n += 1
        except Exception:  # noqa: BLE001 - one order never stops the others; it is tried again on the next pass
            log.exception('end of lifetime failed for order %s', r['id'])
    return n


def cancel_at_broker(actor: str, order_id) -> dict:
    """After CANCEL_PENDING is committed: ask the broker to cancel, then look the order up for the final state."""
    with store.transaction('read') as db:
        o = dict(db.execute('SELECT * FROM oms_orders WHERE id=%s', (str(order_id),)).fetchone())
    try:
        brokers.throttle(o['account_id'], wait_up_to=3.0, exchange=brokers.exchange_of(o), action='CANCEL')  # a cancel removes risk: it waits for a slot rather than failing
        adapters.get(o['adapter'] or 'MT5_BRIDGE').cancel(o, actor)
    except (brokers.NotSent, brokers.Refused) as exc:
        with store.transaction('write') as db:
            cur = _lock(db, order_id)
            if cur['state'] == 'CANCEL_PENDING':
                cur = oms._move(db, cur, 'ACKNOWLEDGED', 'execution', {'cancel_failed': str(exc)})
            return {**store.clean(cur), 'cancel_error': str(exc)}
    except brokers.Lost:
        pass  # the look-up below (or the next sync) finds out
    return check_one(order_id, actor) or store.clean(o)


# ---------- the background loop ----------

def dispatch_soon() -> None:
    """Called after a transaction that approved BROKER orders has committed."""
    if os.getenv('COREI_DISPATCH') == 'sync':
        dispatch()
        return
    if _running['thread'] is not None and _running['thread'].is_alive():
        _wake.set()
    else:
        threading.Thread(target=_safe_dispatch, daemon=True, name='corei-dispatch-once').start()


def _safe_dispatch() -> None:
    try:
        dispatch()
    except Exception:  # noqa: BLE001
        log.exception('dispatch failed')


def start() -> None:
    """One dispatcher thread per process: sends approved orders at once (woken) and looks orders up every 2 s."""
    with _started:
        if _running['thread'] is not None and _running['thread'].is_alive():
            return
        t = threading.Thread(target=_loop, daemon=True, name='corei-dispatch')
        _running['thread'] = t
        t.start()


def check_nodes() -> int:
    from .. import bridge_nodes
    with store.transaction('read') as db:
        ids = [r['id'] for r in db.execute('SELECT id FROM cfg_bridge_nodes WHERE fingerprint IS NOT NULL AND token IS NOT NULL').fetchall()]
    for nid in ids:
        try:
            bridge_nodes.check(nid, 'health')
        except Exception:  # noqa: BLE001 - one node never stops the others
            log.warning('node check failed', exc_info=True)
    return len(ids)


def _protect() -> None:
    with store.transaction('write') as db:
        oms.protect(db, _now())


def _loop() -> None:
    last_recon = 0.0
    last_nodes = 0.0
    last_streams = 0.0
    while True:
        _wake.wait(2.0)
        _wake.clear()
        try:
            from ..access import tiers   # 1.34.0: once for the shared tables, once in each organisation's own schema
            tiers.each(_protect)      # paper and Upstox stops between trading cycles
            from . import algos
            tiers.each(lambda: algos.tick(_now()))   # execution algorithms (TWAP slices, iceberg clips)
            tiers.each(dispatch)
            tiers.each(sync)
            if _time.monotonic() - last_recon > 60:
                last_recon = _time.monotonic()
                from . import posttrade
                posttrade.reconcile_due()
            if _time.monotonic() - last_streams > 30:  # Upstox portfolio streams follow today's logins (1.21.0)
                last_streams = _time.monotonic()
                from . import upstox_portfolio
                upstox_portfolio.manage()
            if _time.monotonic() - last_nodes > 300:  # bridge nodes: version, clock, pool and certificate, every 5 minutes
                last_nodes = _time.monotonic()
                check_nodes()
        except Exception as exc:  # noqa: BLE001 - the loop keeps running; the error is shown on the screen
            STATUS['errors'] = ([f'{_now().isoformat()} {type(exc).__name__}: {exc}'[:300]] + STATUS['errors'])[:20]
            log.exception('execution loop')


def status(db) -> dict:
    counts = {r['state']: r['n'] for r in db.execute("SELECT state, count(*) AS n FROM oms_orders WHERE mode='BROKER' AND state = ANY(%s) GROUP BY 1",
                                                     (['APPROVED', 'SUBMITTED', *WORKING],)).fetchall()}
    held = db.execute("SELECT count(*) AS n FROM oms_orders WHERE state='APPROVED' AND hold_for_approval").fetchone()['n']
    from . import upstox_portfolio
    return {**STATUS, 'running': bool(_running['thread'] and _running['thread'].is_alive()), 'open': counts, 'held_for_approval': held,
            'order_update_streams': upstox_portfolio.status()}


def broker_order_detail(order_id: UUID) -> dict:
    """Look-up now (operator's button): what the broker holds for this order."""
    out = check_one(order_id, 'operator')
    if out is None:
        raise HTTPException(409, 'Only a real (broker) order that has been sent can be looked up; or the broker could not be reached — see the last check.')
    return out
