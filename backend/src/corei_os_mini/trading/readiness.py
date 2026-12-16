"""LIVE readiness (pre-LIVE policy): what must be true before COREI takes new risk on a LIVE account.

Why it exists: the order-sending switch said only "on" or "off". On 23 Nov 2026 LIVE was on with no risk limit, one
person holding every role, automated LIVE orders not held for a second person and no alert channel — and nothing
on Home said so. "Ready" had four meanings collapsed into one: switch on, adapter capable, policy applied, order
authorised. This module computes the policy part, the same way for the switch, the dispatcher and Home.
Purpose: `live_policy(db)` → {ok, unmet: [{code, step, title, detail (plain words), fix, goto, …}], accounts}; 0.77.0: each
item carries what the Go-LIVE checklist needs to fix it in place (account_id and missing limit kinds; the current rule). Rules (each can be waived only by a
recorded, expiring exception where marked):
  LIVE_LIMITS_MISSING        every LIVE account with Trading permission is covered (firm or account scope) by
                             MAX_ORDER_NOTIONAL, MAX_DAILY_LOSS and one of MAX_POSITION_QTY / MAX_GROSS_EXPOSURE.
                             No exception: limits are the minimum.
  LIVE_FOUR_EYES_NOT_ALL     the four-eyes rule holds every LIVE order (live_four_eyes = ALL) — waivable.
  LIVE_NO_SECOND_APPROVER    at least two active users can approve risk (RISK_APPROVER) — waivable.
  LIVE_NO_ALERT_CHANNEL      at least one active alert channel — waivable.
Where it is enforced: turning LIVE order sending on (config_store.set_execution_control) is refused while unmet;
the dispatcher (execution.gate) refuses (REJECTED, LIVE_POLICY_UNMET) any new LIVE order that adds risk while unmet, even if the switch was
turned on earlier; Home lists each unmet rule as CRITICAL. Reducing orders, flattens and cancels are never blocked
by this policy (they remove risk).
Must never: turn order sending off by itself (the owner decides), change a limit, or treat an expired or revoked
exception as valid.
Dependencies: config_store, trading.common. Consumers: config_store, trading.execution, controls_api, trading_api.
Architectural position: Stage 5 governance, read by Stage 7 just before sending.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException

from .. import config_store as store
from .common import settings

WAIVABLE = ('LIVE_FOUR_EYES_NOT_ALL', 'LIVE_NO_SECOND_APPROVER', 'LIVE_NO_ALERT_CHANNEL')
NEEDED_LIMITS = (('MAX_ORDER_NOTIONAL',), ('MAX_DAILY_LOSS',), ('MAX_POSITION_QTY', 'MAX_GROSS_EXPOSURE'))
GOTO_LIMITS = {'view': 'Risk', 'section': 'limits'}
GOTO_GO_LIVE = {'view': 'Configuration', 'section': 'controls'}   # 0.77.0: the checklist that fixes each step in place


def _exceptions(db) -> dict[str, dict]:
    rows = db.execute('SELECT * FROM cfg_policy_exceptions WHERE revoked_at IS NULL AND expires_at > now() ORDER BY expires_at DESC').fetchall()
    out: dict[str, dict] = {}
    for r in rows:
        out.setdefault(r['code'], dict(r))
    return out


def live_accounts(db) -> list[dict]:
    return [dict(r) for r in db.execute("""SELECT a.id, a.code FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                                             WHERE c.environment='LIVE' AND a.trading_permission='TRADING' ORDER BY a.code""").fetchall()]


def live_policy(db) -> dict:
    unmet: list[dict] = []
    waived: list[dict] = []
    exc = _exceptions(db)
    limits = [dict(r) for r in db.execute("SELECT scope, target_id, kind FROM risk_limits WHERE enabled AND scope IN ('FIRM','ACCOUNT')").fetchall()]
    accounts = live_accounts(db)
    for a in accounts:
        kinds = {lim['kind'] for lim in limits if lim['scope'] == 'FIRM' or str(lim['target_id']) == str(a['id'])}
        groups = [g for g in NEEDED_LIMITS if not kinds.intersection(g)]
        if groups:
            from .risk import missing_words
            # 0.77.0: plain words, plus what the screen needs to fix it in place (account, the limit kinds to ask for).
            unmet.append({'code': 'LIVE_LIMITS_MISSING', 'account': a['code'], 'account_id': str(a['id']), 'step': 'LIMITS',
                          'missing': [list(g) for g in groups], 'title': f"Set risk limits for {a['code']}",
                          'detail': f"{a['code']} needs {missing_words(groups)} before LIVE trading.",
                          'fix': 'Enter the amounts in the Go LIVE checklist (Setup › Order sending), or in Risk › Limits.', 'goto': GOTO_GO_LIVE})
    rule = settings(db).get('live_four_eyes') or 'MANUAL'
    checks = []
    if rule != 'ALL':
        checks.append({'code': 'LIVE_FOUR_EYES_NOT_ALL', 'step': 'SECOND_PERSON', 'rule': rule, 'title': 'Choose the second-person check',
                       'detail': 'Strategy orders on LIVE would go to the broker without anyone confirming them. Choose: hold every LIVE order until '
                                 'it is released, or let strategy orders go automatically under a recorded waiver (renewed at most every 30 days).',
                       'fix': 'Choose one of the two options in the Go LIVE checklist.', 'goto': GOTO_GO_LIVE})
    approvers = db.execute("SELECT count(*) AS n FROM cfg_users WHERE status='ACTIVE' AND 'RISK_APPROVER' = ANY(roles)").fetchone()['n']
    from .. import platform_mode
    if approvers < 2 and not platform_mode.is_solo(db):
        checks.append({'code': 'LIVE_NO_SECOND_APPROVER', 'step': 'APPROVER', 'title': 'Add a second approver',
                       'detail': f'Only {approvers} person can approve risk; team mode needs two. Add a user with the Risk approver role, '
                                 'or switch Platform mode to single user (SOLO).', 'fix': 'Access › Team (give a second person the Risk approver role), or Setup › Platform mode.',
                       'goto': {'view': 'Access', 'section': 'team'}})
    channels = db.execute("SELECT count(*) AS n FROM cfg_alert_channels WHERE status='ACTIVE'").fetchone()['n']
    if not channels:
        checks.append({'code': 'LIVE_NO_ALERT_CHANNEL', 'step': 'ALERTS', 'title': 'Add an alert channel',
                       'detail': 'No alert channel is active, so a LIVE problem would reach nobody. Add Telegram or e-mail and send a test.',
                       'fix': 'Add it in the Go LIVE checklist, or in Setup › Alerts.', 'goto': GOTO_GO_LIVE})
    for c in checks:
        if c['code'] in exc:
            waived.append({**c, 'exception': {'reason': exc[c['code']]['reason'], 'approved_by': exc[c['code']]['approved_by'],
                                              'expires_at': exc[c['code']]['expires_at'].isoformat()}})
        else:
            unmet.append(c)
    return {'ok': not unmet, 'unmet': unmet, 'waived': waived, 'accounts': [a['code'] for a in accounts]}


def release_coverage(db) -> dict:
    """Evidence visible in the release checklist. Scope and state are independent of order authorization."""
    from .. import evidence, platform_mode
    from . import setup_gates

    setup = setup_gates.status(db, ('LIVE',))['tracks']['LIVE']
    control = store.execution_controls(db).get('LIVE', {})
    recon = db.execute("""SELECT a.code, r.status, r.at, r.coverage, r.interval_from, r.interval_to,
                                 (SELECT count(*) FROM pt_breaks b WHERE b.account_id=a.id AND b.state='OPEN') AS open_breaks,
                                 (SELECT count(*) FROM oms_orders o WHERE o.account_id=a.id AND o.mode='BROKER' AND o.state='UNKNOWN') AS unknown_orders
                          FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id
                          LEFT JOIN LATERAL (
                              SELECT status, at, coverage, interval_from, interval_to FROM pt_recon_runs
                              WHERE account_id=a.id AND kind='BROKER' ORDER BY at DESC, id DESC LIMIT 1
                          ) r ON true
                          WHERE c.environment='LIVE' AND a.trading_permission='TRADING'
                          ORDER BY a.code""").fetchall()
    return {
        'setup': [{k: g[k] for k in ('id', 'name', 'level', 'state', 'goto')} for g in setup['gates'] if g['id'] != 'ORDER_SENDING'],
        'order_sending': {'enabled': bool(control.get('trading_enabled')), 'platform_blocked': platform_mode.get(db)['live_blocked']},
        'broker_comparisons': [store.clean(dict(row)) for row in recon],
        # 1.6.0: read from the evidence register — a current REVIEW record for SIGNOFF-SANDBOX / SIGNOFF-OPERATIONS.
        'external_signoffs': [
            {'id': 'SANDBOX', 'name': 'Provider qualification', 'evidence_id': 'SIGNOFF-SANDBOX', **evidence.signoff(db, 'SANDBOX'),
             'required': 'Independent sign-off for the release and each provider/environment, with sandbox or demo order, cancel, reject, uncertain-result recovery and reconciliation evidence.'},
            {'id': 'OPERATIONS', 'name': 'Operations qualification', 'evidence_id': 'SIGNOFF-OPERATIONS', **evidence.signoff(db, 'OPERATIONS'),
             'required': 'Independent sign-off for the release and host, with book isolation, alert delivery, recovery and restore rehearsals, and the measured workload.'},
        ],
    }


def require_live_policy(db) -> None:
    status = live_policy(db)
    if not status['ok']:
        raise HTTPException(409, {'message': 'LIVE order sending stays off until the pre-LIVE policy is met.', 'unmet': status['unmet']})


def add_exception(actor: str, code: str, reason: str, days: int) -> dict:
    """A recorded, expiring waiver of one waivable rule (an owner decision), audited."""
    if code not in WAIVABLE:
        raise HTTPException(422, f'Only {", ".join(WAIVABLE)} can be waived; risk limits cannot.')
    if not 1 <= days <= 30:
        raise HTTPException(422, 'An exception lasts 1 to 30 days.')
    if len(reason.strip()) < 5:
        raise HTTPException(422, 'Give a reason (at least 5 characters).')
    with store.transaction('write') as db:
        row = db.execute('INSERT INTO cfg_policy_exceptions(id, code, reason, approved_by, expires_at) VALUES (%s,%s,%s,%s,%s) RETURNING *',
                         (uuid4(), code, reason.strip(), actor, datetime.now(timezone.utc) + timedelta(days=days))).fetchone()
        store.audit(db, actor, 'ADD_POLICY_EXCEPTION', 'policy exception', row['id'], None, dict(row), reason)
        return store.clean(row)


def revoke_exception(actor: str, exception_id, reason: str) -> dict:
    with store.transaction('write') as db:
        before = db.execute('SELECT * FROM cfg_policy_exceptions WHERE id=%s FOR UPDATE', (str(exception_id),)).fetchone()
        if not before:
            raise HTTPException(404, 'Exception not found.')
        after = db.execute('UPDATE cfg_policy_exceptions SET revoked_at=now() WHERE id=%s RETURNING *', (str(exception_id),)).fetchone()
        store.audit(db, actor, 'REVOKE_POLICY_EXCEPTION', 'policy exception', exception_id, dict(before), dict(after), reason)
        return store.clean(after)


def adds_risk(db, order: dict) -> bool:
    """True unless the order only shrinks its book's open position (a flatten or reduce-only order that fits)."""
    from . import portfolio
    from .common import D
    cur = portfolio.position_qty(db, order['account_id'], order['instrument_id'], mode=order['mode'])
    signed = D(order['quantity']) - D(order.get('filled_qty') or 0)
    signed = signed if order['side'] == 'BUY' else -signed
    after = cur + signed
    return not (cur != 0 and abs(after) <= abs(cur) and (after == 0 or (after > 0) == (cur > 0)))
