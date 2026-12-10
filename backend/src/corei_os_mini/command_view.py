"""Command view (1.39.0, DEC-191, MW-87): every account the person may see, in one place, through five lenses.

Why it exists: the data to run accounts was all there — people, accounts, brokers, limits, positions, orders, fills,
reconciliation, strategies, alerts — but spread over Portfolio, Risk, Execution, Post-trade, Monitor and Setup. An
operator handling several people's accounts needs one grid: whose accounts, at which broker, how much risk is used,
what is open, what is running, what is broken, and what needs attention first — with one click to the screen that
fixes it.
Purpose:
  accounts(db, user)        one fact row per visible account: holder, relationship, broker and connection, environment
                            (PAPER / DEMO / LIVE), login expiry, equity, day P&L, positions, exposure, risk used per limit,
                            kill switches, running strategies, open / unknown / held orders, last fill, open breaks, watches.
  lens(db, user, lens, ...) the same facts grouped: PERSON (holder → accounts), BROKER (provider → connection → accounts),
                            STRATEGY (deployments × accounts with drift), RISK (accounts × limit kinds, used %),
                            EXECUTION (one blotter across accounts: unknown first, then held, rejected, working, filled).
  account_detail(...)       the drawer: risk and limits, portfolio, execution, strategies, activity (audit) of one account.
  attention(db, user)       what needs action first, ranked by severity, each with where to go: everything Home already
                            reports plus login expiry, loss-limit use ≥ 80 %, engaged kill switches, open breaks, orders
                            with an unknown outcome, orders held for a second person, cockpit plans waiting for
                            approval, research cells drifting live, strategies drifting.
  views: list / save / delete   saved views (lens, columns, filters, grouping, sort) per person, optionally shared.
Must never: show an account outside the person's account scope (operator_auth.scoped_accounts), change anything but the
person's own saved views, or turn money into floats (amounts stay exact decimal strings).
Dependencies: config_store, operator_auth (scope), trading.portfolio, trading.risk, trading.strategy_health, controls_api
(Home's attention list), trading.truth.
Consumers: cockpit_api (/api/command), ui/src/CommandView.tsx.
Architectural position: read model across Stages 5–8 plus the saved-view table.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import config_store as store
from .operator_auth import Principal, scoped_accounts

UTC = timezone.utc
LENSES = ('PERSON', 'BROKER', 'STRATEGY', 'RISK', 'EXECUTION')
USAGE_KINDS = ('MAX_DAILY_LOSS', 'MAX_GROSS_EXPOSURE', 'MAX_OPEN_ORDERS', 'MAX_POSITION_QTY', 'MAX_OPEN_POSITIONS', 'MAX_DRAWDOWN_PCT')


def _s(x) -> str | None:
    return None if x is None else str(x)


def visible(db, user: Principal) -> list[dict]:
    grants = scoped_accounts(user)
    rows = db.execute("""SELECT a.id, a.code, a.name, a.holder_name, a.relationship, a.base_currency, a.status, a.trading_permission,
                                c.id AS connection_id, c.code AS connection_code, c.platform, c.environment, c.purpose,
                                p.id AS provider_id, p.code AS provider_code, p.name AS provider_name,
                                (pa.account_id IS NOT NULL) AS paper
                         FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id JOIN cfg_providers p ON p.id=c.provider_id
                         LEFT JOIN pf_paper_accounts pa ON pa.account_id=a.id
                         WHERE (%s::uuid[] IS NULL OR a.id = ANY(%s::uuid[])) ORDER BY a.code""",
                      (grants, grants)).fetchall()
    return [dict(r) for r in rows]


def _usage(db, account: dict, limits: list[dict], facts: dict) -> list[dict]:
    out = []
    for lim in limits:
        if not lim.get('enabled', True) or lim['kind'] not in USAGE_KINDS:
            continue
        if not (lim['scope'] == 'FIRM' or (lim['scope'] == 'ACCOUNT' and str(lim['target_id']) == str(account['id']))):
            continue
        value = Decimal(str(lim['value']))
        used = None
        if lim['kind'] == 'MAX_DAILY_LOSS':
            pnl = facts.get('day_pnl')
            used = max(Decimal(0), -Decimal(pnl)) if pnl is not None else None
        elif lim['kind'] == 'MAX_GROSS_EXPOSURE':
            used = facts.get('gross')
        elif lim['kind'] == 'MAX_OPEN_ORDERS':
            used = Decimal(facts.get('open_orders', 0))
        elif lim['kind'] == 'MAX_OPEN_POSITIONS':
            used = Decimal(facts.get('positions', 0))
        elif lim['kind'] == 'MAX_POSITION_QTY':
            used = facts.get('largest_position')
        pct = None if used is None or not value else round(float(Decimal(used) / value * 100), 1)
        out.append({'kind': lim['kind'], 'scope': lim['scope'], 'limit': str(value.normalize()), 'used': _s(used), 'pct': pct,
                    'level': None if pct is None else 'RED' if pct >= 100 else 'AMBER' if pct >= 80 else 'OK'})
    return out


def accounts(db, user: Principal) -> list[dict]:
    from .trading import portfolio, risk
    accts = visible(db, user)
    if not accts:
        return []
    ids = [a['id'] for a in accts]
    limits = risk.limits(db)
    tokens = {r['account_id']: r for r in db.execute('SELECT account_id, expires_at FROM cfg_session_tokens WHERE account_id = ANY(%s)', (ids,)).fetchall()}
    orders = {r['account_id']: r for r in db.execute("""SELECT account_id,
            count(*) FILTER (WHERE state IN ('APPROVED','SUBMITTED','ACKNOWLEDGED','PARTIALLY_FILLED','CANCEL_PENDING','REPLACE_PENDING','UNKNOWN')) AS open,
            count(*) FILTER (WHERE state='UNKNOWN') AS unknown,
            count(*) FILTER (WHERE hold_for_approval AND state='APPROVED') AS held,
            count(*) FILTER (WHERE state='REJECTED' AND created_at > now() - interval '24 hours') AS rejected_24h
            FROM oms_orders WHERE account_id = ANY(%s) GROUP BY account_id""", (ids,)).fetchall()}
    fills = {r['account_id']: r['at'] for r in db.execute('SELECT account_id, max(at) AS at FROM oms_fills WHERE account_id = ANY(%s) GROUP BY account_id',
                                                         (ids,)).fetchall()}
    breaks = {r['account_id']: r['n'] for r in db.execute("SELECT account_id, count(*) AS n FROM pt_breaks WHERE state='OPEN' AND account_id = ANY(%s) GROUP BY account_id",
                                                         (ids,)).fetchall()}
    deps = {}
    for r in db.execute("""SELECT d.account_id, d.status, s.code FROM cfg_deployments d JOIN cfg_strategies s ON s.id=d.strategy_id
                           WHERE d.account_id = ANY(%s) AND d.status IN ('ACTIVE','PAUSED')""", (ids,)).fetchall():
        deps.setdefault(r['account_id'], []).append(f"{r['code']}{'' if r['status'] == 'ACTIVE' else ' (paused)'}")
    watches = {r['trade_account_id']: r['n'] for r in db.execute("SELECT trade_account_id, count(*) AS n FROM cockpit_watches WHERE trade_account_id = ANY(%s) "
                                                                 "GROUP BY trade_account_id", (ids,)).fetchall()}
    pos = {}
    for r in db.execute('SELECT account_id, count(*) AS n, max(abs(quantity)) AS largest FROM pf_positions WHERE quantity <> 0 AND account_id = ANY(%s) '
                        'GROUP BY account_id', (ids,)).fetchall():
        pos[r['account_id']] = r
    expo = portfolio.exposure(db)
    gross = {str(a['account_id']): a.get('gross') for a in expo.get('accounts', [])}
    kills = [dict(r) for r in db.execute('SELECT * FROM risk_kill_switches WHERE engaged').fetchall()]
    out = []
    now = datetime.now(UTC)
    for a in accts:
        try:
            eq = portfolio.equity(db, a['id'])
        except Exception:  # noqa: BLE001 - an account that cannot be valued still shows
            eq = {}
        try:
            day = portfolio.day_pnl(db, a['id'])
        except Exception:  # noqa: BLE001
            day = None
        o = orders.get(a['id']) or {}
        p = pos.get(a['id']) or {}
        tok = tokens.get(a['id'])
        env = 'PAPER' if a['paper'] else a['environment']
        k = [x for x in kills if x['scope'] == 'FIRM' or (x['scope'] == 'ACCOUNT' and str(x['target_id']) == str(a['id']))]
        facts = {'day_pnl': day, 'gross': Decimal(str(gross[str(a['id'])])) if gross.get(str(a['id'])) is not None else None,
                 'open_orders': o.get('open', 0), 'positions': p.get('n', 0), 'largest_position': p.get('largest')}
        usage = _usage(db, a, limits, facts)
        worst = max((u['pct'] for u in usage if u['pct'] is not None), default=None)
        expires = tok['expires_at'] if tok else None
        out.append({
            'id': str(a['id']), 'code': a['code'], 'name': a['name'], 'holder': a['holder_name'] or '', 'relationship': a['relationship'],
            'provider': a['provider_name'], 'provider_code': a['provider_code'], 'connection': a['connection_code'], 'platform': a['platform'],
            'environment': env, 'status': a['status'], 'trading_permission': a['trading_permission'], 'currency': a['base_currency'],
            'login_expires_at': expires.isoformat() if expires else None,
            'login_state': None if not expires else 'EXPIRED' if expires <= now else 'EXPIRING' if expires - now < timedelta(hours=4) else 'OK',
            'equity': _s(eq.get('equity')), 'equity_complete': eq.get('complete', True), 'day_pnl': _s(day),
            'positions': p.get('n', 0), 'gross_exposure': _s(facts['gross']), 'open_orders': o.get('open', 0), 'unknown_orders': o.get('unknown', 0),
            'held_orders': o.get('held', 0), 'rejected_24h': o.get('rejected_24h', 0),
            'last_fill': fills[a['id']].isoformat() if fills.get(a['id']) else None, 'breaks': breaks.get(a['id'], 0),
            'strategies': deps.get(a['id'], []), 'watches': watches.get(a['id'], 0), 'kill_switches': [{'scope': x['scope'], 'reason': x.get('reason')} for x in k],
            'risk': usage, 'risk_worst_pct': worst,
        })
    return out


def _kpis(rows: list[dict]) -> dict:
    eq: dict[str, Decimal] = {}
    pnl: dict[str, Decimal] = {}
    for r in rows:
        if r['equity'] is not None:
            eq[r['currency']] = eq.get(r['currency'], Decimal(0)) + Decimal(r['equity'])
        if r['day_pnl'] is not None:
            pnl[r['currency']] = pnl.get(r['currency'], Decimal(0)) + Decimal(r['day_pnl'])
    return {'accounts': len(rows), 'equity': {k: str(v) for k, v in eq.items()}, 'day_pnl': {k: str(v) for k, v in pnl.items()},
            'positions': sum(r['positions'] for r in rows), 'open_orders': sum(r['open_orders'] for r in rows),
            'unknown_orders': sum(r['unknown_orders'] for r in rows), 'breaks': sum(r['breaks'] for r in rows),
            'kill_switches': sum(1 for r in rows if r['kill_switches']), 'live': sum(1 for r in rows if r['environment'] == 'LIVE'),
            'risk_red': sum(1 for r in rows if (r['risk_worst_pct'] or 0) >= 100), 'risk_amber': sum(1 for r in rows if 80 <= (r['risk_worst_pct'] or 0) < 100)}


def lens(db, user: Principal, which: str, env: str | None = None, q: str | None = None) -> dict:
    which = which.upper()
    if which not in LENSES:
        raise HTTPException(422, f'Lens is one of {", ".join(LENSES)}.')
    rows = accounts(db, user)
    if env:
        rows = [r for r in rows if r['environment'] == env.upper()]
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in ' '.join(str(r.get(k) or '') for k in ('code', 'name', 'holder', 'provider', 'connection')).lower()
                or any(ql in s.lower() for s in r['strategies'])]
    out = {'lens': which, 'kpis': _kpis(rows), 'accounts': rows}
    if which == 'PERSON':
        groups: dict[str, list] = {}
        for r in rows:
            groups.setdefault(r['holder'] or 'Unassigned holder', []).append(r)
        logins = {}
        for u in db.execute('SELECT username, display_name, account_scope FROM cfg_users WHERE account_scope IS NOT NULL').fetchall():
            for aid in u['account_scope'] or []:
                logins.setdefault(str(aid), []).append(u['display_name'] or u['username'])
        out['groups'] = [{'key': k, 'title': k, 'accounts': v, 'kpis': _kpis(v), 'logins': sorted({n for a in v for n in logins.get(a['id'], [])})}
                         for k, v in sorted(groups.items())]
    elif which == 'BROKER':
        groups = {}
        for r in rows:
            groups.setdefault(r['provider'], []).append(r)
        out['groups'] = []
        for k, v in sorted(groups.items()):
            conns = sorted({r['connection'] for r in v})
            out['groups'].append({'key': k, 'title': k, 'accounts': v, 'kpis': _kpis(v), 'connections': conns,
                                  'login_expiring': sum(1 for r in v if r['login_state'] in ('EXPIRED', 'EXPIRING')),
                                  'rejected_24h': sum(r['rejected_24h'] for r in v), 'breaks': sum(r['breaks'] for r in v)})
        feeds = db.execute("""SELECT h.state, p.code, p.broker_symbol, a.code AS account_code FROM md_plan_health h JOIN md_collection_plans p ON p.id=h.plan_id
                              JOIN cfg_accounts a ON a.id=p.account_id WHERE p.status='ACTIVE'""").fetchall()
        out['feeds'] = [store.clean(f) for f in feeds]
    elif which == 'STRATEGY':
        from .trading import strategy_health
        ids = [r['id'] for r in rows]
        deps = db.execute("""SELECT d.id, d.status, d.account_id, s.code AS strategy_code, s.name, v.number AS version, i.symbol, a.code AS account_code,
                                    d.mode
                             FROM cfg_deployments d JOIN cfg_strategies s ON s.id=d.strategy_id JOIN cfg_strategy_versions v ON v.id=d.strategy_version_id
                             JOIN cfg_instruments i ON i.id=d.instrument_id JOIN cfg_accounts a ON a.id=d.account_id
                             WHERE d.account_id::text = ANY(%s) AND d.status <> 'ENDED' ORDER BY s.code, a.code""", (ids,)).fetchall() if ids else []
        try:
            drift = {str(x.get('deployment_id')): x for x in strategy_health.drift_report(db)}
        except Exception:  # noqa: BLE001 - drift needs paper history; the lens still lists the runs
            drift = {}
        out['strategies'] = [{**store.clean(d), 'drift': drift.get(str(d['id']))} for d in deps]
        out['watches'] = [store.clean(w) for w in db.execute("""SELECT w.id, w.broker_symbol, w.timeframe, w.mode, w.status, w.mode_reason, t.code AS trade_account_code
                                                                FROM cockpit_watches w LEFT JOIN cfg_accounts t ON t.id=w.trade_account_id
                                                                ORDER BY w.broker_symbol""").fetchall()]
    elif which == 'RISK':
        kinds = sorted({u['kind'] for r in rows for u in r['risk']})
        out['matrix'] = {'kinds': kinds, 'rows': [{'account': r['code'], 'id': r['id'], 'holder': r['holder'], 'environment': r['environment'],
                                                   'cells': {u['kind']: u for u in r['risk']}, 'kill_switches': r['kill_switches']} for r in rows]}
    else:
        ids = [r['id'] for r in rows]
        blotter = db.execute("""SELECT o.id, o.client_order_id, o.created_at, o.state, o.side, o.quantity, o.filled_qty, o.avg_fill_price, o.limit_price,
                                       o.mode, o.source, o.hold_for_approval, o.decision_bid, o.decision_ask, o.reasons, i.symbol, a.code AS account_code
                                FROM oms_orders o JOIN cfg_instruments i ON i.id=o.instrument_id JOIN cfg_accounts a ON a.id=o.account_id
                                WHERE o.account_id::text = ANY(%s) AND (o.created_at > now() - interval '7 days'
                                      OR o.state IN ('UNKNOWN','APPROVED','SUBMITTED','ACKNOWLEDGED','PARTIALLY_FILLED','CANCEL_PENDING','REPLACE_PENDING'))
                                ORDER BY CASE WHEN o.state='UNKNOWN' THEN 0 WHEN o.hold_for_approval AND o.state='APPROVED' THEN 1
                                              WHEN o.state='REJECTED' THEN 2 WHEN o.state IN ('SUBMITTED','ACKNOWLEDGED','PARTIALLY_FILLED') THEN 3 ELSE 4 END,
                                         o.created_at DESC LIMIT 500""", (ids,)).fetchall() if ids else []
        items = []
        for o in blotter:
            x = store.clean(o)
            ref = o['decision_ask'] if o['side'] == 'BUY' else o['decision_bid']
            if o['avg_fill_price'] and ref:
                d = (Decimal(o['avg_fill_price']) - Decimal(ref)) / Decimal(ref) * Decimal(10000) * (1 if o['side'] == 'BUY' else -1)
                x['slippage_bp'] = str(d.quantize(Decimal('0.01')))
            items.append(x)
        out['blotter'] = items
        out['pending_plans'] = [store.clean(d) for d in db.execute("""SELECT d.id, d.bar_time, d.side, d.p_final, d.plan, d.expires_at, w.broker_symbol, w.timeframe
                                                                     FROM cockpit_decisions d JOIN cockpit_watches w ON w.id=d.watch_id
                                                                     WHERE d.state='PENDING' ORDER BY d.created_at DESC""").fetchall()]
    return out


def account_detail(db, user: Principal, account_id: UUID) -> dict:
    scoped_accounts(user, account_id)
    from .trading import portfolio
    rows = [r for r in accounts(db, user) if r['id'] == str(account_id)]
    if not rows:
        raise HTTPException(404, 'Account not found.')
    a = rows[0]
    limits = [store.clean(r) for r in db.execute("SELECT * FROM risk_limits WHERE (scope='ACCOUNT' AND target_id=%s) OR scope='FIRM' ORDER BY scope, kind",
                                                 (str(account_id),)).fetchall()]
    positions = portfolio.positions(db, account_id)
    orders = [store.clean(r) for r in db.execute("""SELECT o.id, o.created_at, o.state, o.side, o.quantity, o.filled_qty, o.avg_fill_price, o.source, i.symbol
                                                    FROM oms_orders o JOIN cfg_instruments i ON i.id=o.instrument_id WHERE o.account_id=%s
                                                    ORDER BY o.created_at DESC LIMIT 100""", (str(account_id),)).fetchall()]
    fills = [store.clean(r) for r in db.execute("""SELECT f.id, f.at, f.side, f.quantity, f.price, i.symbol FROM oms_fills f JOIN cfg_instruments i ON i.id=f.instrument_id
                                                   WHERE f.account_id=%s ORDER BY f.at DESC LIMIT 100""", (str(account_id),)).fetchall()]
    deps = [store.clean(r) for r in db.execute("""SELECT d.id, d.status, s.code, v.number AS version, i.symbol FROM cfg_deployments d
                                                  JOIN cfg_strategies s ON s.id=d.strategy_id JOIN cfg_strategy_versions v ON v.id=d.strategy_version_id
                                                  JOIN cfg_instruments i ON i.id=d.instrument_id WHERE d.account_id=%s ORDER BY s.code""", (str(account_id),)).fetchall()]
    breaks = [store.clean(r) for r in db.execute("SELECT * FROM pt_breaks WHERE account_id=%s AND state='OPEN' ORDER BY last_seen DESC LIMIT 100",
                                                 (str(account_id),)).fetchall()]
    activity = [store.clean(r) for r in db.execute("""SELECT occurred_at AS at, actor, action, entity, reason FROM cfg_audit_log
                                                      WHERE entity_id=%s OR (entity='order' AND entity_id IN (SELECT id::text FROM oms_orders WHERE account_id=%s))
                                                      ORDER BY occurred_at DESC LIMIT 100""", (str(account_id), str(account_id))).fetchall()]
    return {'account': a, 'limits': limits, 'positions': positions, 'orders': orders, 'fills': fills, 'strategies': deps, 'breaks': breaks,
            'activity': activity}


def attention(db, user: Principal) -> list[dict]:
    from . import controls_api
    items: list[dict] = []
    try:
        home = controls_api.overview(Response(), user)
        for x in home.get('attention', []):
            items.append({**x, 'source': 'home'})
    except Exception:  # noqa: BLE001 - the account items still show
        pass
    for r in accounts(db, user):
        go_acc = {'view': 'Command', 'section': 'person', 'account': r['id']}
        if r['login_state'] == 'EXPIRED':
            items.append({'severity': 'CRITICAL', 'area': 'Broker login', 'title': f"{r['code']} ({r['provider']}): login expired",
                          'detail': 'Sign in again to keep prices and orders flowing.', 'goto': {'view': 'Configuration', 'section': 'accounts'}})
        elif r['login_state'] == 'EXPIRING':
            items.append({'severity': 'WARNING', 'area': 'Broker login', 'title': f"{r['code']} ({r['provider']}): login expires at {r['login_expires_at'][11:16]} UTC",
                          'detail': 'Sign in again before it expires.', 'goto': {'view': 'Configuration', 'section': 'accounts'}})
        for u in r['risk']:
            if u['pct'] is not None and u['pct'] >= 80:
                items.append({'severity': 'CRITICAL' if u['pct'] >= 100 else 'WARNING', 'area': 'Risk',
                              'title': f"{r['code']}: {u['kind'].replace('_', ' ').lower()} {u['pct']} % used",
                              'detail': f"used {u['used']} of {u['limit']} ({u['scope'].lower()} limit)", 'goto': {'view': 'Risk', 'section': 'limits'}, 'ref': go_acc})
        if r['kill_switches']:
            items.append({'severity': 'CRITICAL', 'area': 'Risk', 'title': f"{r['code']}: kill switch engaged",
                          'detail': '; '.join(k['reason'] or k['scope'] for k in r['kill_switches'])[:300], 'goto': {'view': 'Risk', 'section': 'kill'}})
        if r['unknown_orders']:
            items.append({'severity': 'CRITICAL', 'area': 'Execution', 'title': f"{r['code']}: {r['unknown_orders']} order(s) with an unknown outcome",
                          'detail': 'Resolve by asking the broker; never send again blindly.', 'goto': {'view': 'Execution', 'section': 'orders'}})
        if r['held_orders']:
            items.append({'severity': 'WARNING', 'area': 'Execution', 'title': f"{r['code']}: {r['held_orders']} LIVE order(s) wait for a second person",
                          'detail': 'A Risk approver other than the person who placed them releases them.', 'goto': {'view': 'Execution', 'section': 'orders'}})
        if r['breaks']:
            items.append({'severity': 'WARNING', 'area': 'Reconciliation', 'title': f"{r['code']}: {r['breaks']} open break(s)",
                          'detail': 'COREI and the broker disagree; review in Post-trade.', 'goto': {'view': 'Post-trade', 'section': 'breaks'}})
    pend = db.execute("SELECT count(*) AS n FROM cockpit_decisions WHERE state='PENDING'").fetchone()['n']
    if pend:
        items.append({'severity': 'WARNING', 'area': 'Cockpit', 'title': f'{pend} cockpit plan(s) wait for approval',
                      'detail': 'Approve or reject before they expire.', 'goto': {'view': 'Cockpit', 'section': 'decisions'}})
    for c in db.execute("SELECT kind, broker_symbol, timeframe, status_reason FROM truth_cells WHERE status='WATCH' ORDER BY updated_at DESC LIMIT 20").fetchall():
        items.append({'severity': 'WARNING', 'area': 'Signal truth', 'title': f"{c['kind']} {c['broker_symbol']} {c['timeframe']} is on Watch",
                      'detail': c['status_reason'][:300], 'goto': {'view': 'Cockpit', 'section': 'research'}})
    try:
        from .trading import strategy_health
        for d in strategy_health.drift_report(db):
            if (d.get('drift') or {}).get('status') in ('DRIFT', 'ALARM', 'PAUSED'):
                items.append({'severity': 'WARNING', 'area': 'Strategy health', 'title': f"{d.get('strategy')} {d.get('symbol') or ''} ({d.get('account_code')}): drifting",
                              'detail': '; '.join((d['drift'] or {}).get('reasons') or [])[:300], 'goto': {'view': 'Strategy Studio', 'section': 'flow-watch'}})
    except Exception:  # noqa: BLE001
        pass
    rank = {'CRITICAL': 0, 'WARNING': 1, 'INFO': 2}
    items.sort(key=lambda x: rank.get(x.get('severity'), 3))
    return items


class ViewIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=2, max_length=80)
    lens: str = Field(pattern=r'^(PERSON|BROKER|STRATEGY|RISK|EXECUTION)$')
    config: dict = Field(default_factory=dict)
    shared: bool = False
    pinned: bool = False
    version: int | None = None


def views(db, user: Principal) -> list[dict]:
    rows = db.execute('SELECT * FROM ops_saved_views WHERE owner=%s OR shared ORDER BY pinned DESC, name', (user.username,)).fetchall()
    return [{**store.clean(r), 'mine': r['owner'] == user.username} for r in rows]


def save_view(user: Principal, data: ViewIn, view_id: UUID | None = None) -> dict:
    if len(str(data.config)) > 20000:
        raise HTTPException(422, 'The view settings are too large.')
    with store.transaction('write') as db:
        if view_id:
            before = db.execute('SELECT * FROM ops_saved_views WHERE id=%s FOR UPDATE', (view_id,)).fetchone()
            if not before or before['owner'] != user.username:
                raise HTTPException(404, 'Saved view not found (only its owner changes it).')
            if data.version is not None and data.version != before['version']:
                raise HTTPException(409, 'The view changed meanwhile; reload and try again.')
            row = db.execute("""UPDATE ops_saved_views SET name=%s, lens=%s, config=%s, shared=%s, pinned=%s, version=version+1, updated_at=now()
                                WHERE id=%s RETURNING *""", (data.name, data.lens, Jsonb(data.config), data.shared, data.pinned, view_id)).fetchone()
        else:
            if db.execute('SELECT 1 FROM ops_saved_views WHERE owner=%s AND name=%s', (user.username, data.name)).fetchone():
                raise HTTPException(409, 'You already have a view with this name.')
            row = db.execute("""INSERT INTO ops_saved_views(id, owner, name, lens, config, shared, pinned) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                             (uuid4(), user.username, data.name, data.lens, Jsonb(data.config), data.shared, data.pinned)).fetchone()
    return store.clean(row)


def delete_view(user: Principal, view_id: UUID) -> None:
    with store.transaction('write') as db:
        r = db.execute('DELETE FROM ops_saved_views WHERE id=%s AND owner=%s RETURNING id', (view_id, user.username)).fetchone()
        if not r:
            raise HTTPException(404, 'Saved view not found (only its owner deletes it).')
