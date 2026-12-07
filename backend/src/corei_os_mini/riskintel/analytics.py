"""Risk analytics and the cockpit (1.28.0, R18/R19/R21–R26): where the risk is, who took it, and the daily record.

Why it exists: limits say "too much"; analytics say "of what, where and from whom". Concentration (HHI, effective
number of positions), exposure per broker (counterparty risk across accounts), liquidity (spread now against its
recent normal, slippage paid), attribution (P&L and tail risk per strategy and run), and a cockpit that puts
utilisation, states, approvals, cases and health on one screen. A daily report freezes the day for review.
Purpose: concentration, brokers, liquidity, attribution, cockpit, daily report (save_report, reports).
Must never: add amounts in different currencies into one number (totals are per currency); hide holdings that cannot
be valued (they are listed); write anything except a report row.
Dependencies: trading.portfolio / var / common, riskintel.states / playbooks / cases / monitor.
Consumers: trading_api (Risk › Cockpit, Concentration, Brokers, Liquidity, Attribution, Reports), riskintel.monitor.
Architectural position: Stage 5, risk analytics.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from psycopg.types.json import Jsonb

from .. import config_store as store
from ..trading import portfolio
from ..trading.common import D, ZERO

C2 = Decimal('0.01')


def concentration(db, mode: str | None = None) -> list[dict]:
    exp = portfolio.exposure(db, None, mode)
    out = []
    for a in exp['accounts']:
        rows = sorted((i for i in exp['instruments'] if i['account_id'] == a['account_id'] and i['gross']), key=lambda i: -i['gross'])
        gross = a['gross']
        if not gross:
            continue
        w = [i['gross'] / gross for i in rows]
        hhi = sum((x * x for x in w), ZERO)
        out.append({'account_id': a['account_id'], 'account': a['account_code'], 'currency': a['currency'], 'gross': str(gross.quantize(C2)),
                    'hhi': str(hhi.quantize(Decimal('0.0001'))), 'effective_n': str((1 / hhi).quantize(Decimal('0.1'))) if hhi else None,
                    'top3_pct': str((sum(w[:3], ZERO) * 100).quantize(Decimal('0.1'))),
                    'positions': [{'symbol': i['symbol'], 'gross': str(i['gross'].quantize(C2)), 'net': str(i['net'].quantize(C2)),
                                   'share_pct': str((i['gross'] / gross * 100).quantize(Decimal('0.1')))} for i in rows]})
    return out


def brokers(db, mode: str | None = None) -> list[dict]:
    exp = portfolio.exposure(db, None, mode)
    names = {str(r['id']): r for r in db.execute("""SELECT a.id, a.code, COALESCE(p.name, c.provider_id::text, 'unknown') AS broker, c.provider_id
                                                    FROM cfg_accounts a LEFT JOIN cfg_connections c ON c.id=a.connection_id
                                                    LEFT JOIN cfg_providers p ON p.id=c.provider_id""").fetchall()}
    agg: dict = {}
    for a in exp['accounts']:
        n = names.get(a['account_id']) or {}
        key = (n.get('broker', 'unknown'), a['currency'])
        e = agg.setdefault(key, {'broker': key[0], 'provider_id': str(n.get('provider_id')) if n.get('provider_id') else None, 'currency': key[1],
                                 'gross': ZERO, 'net': ZERO, 'accounts': []})
        e['gross'] += a['gross']; e['net'] += a['net']; e['accounts'].append(a['account_code'])
    return [{**e, 'gross': str(e['gross'].quantize(C2)), 'net': str(e['net'].quantize(C2))} for e in sorted(agg.values(), key=lambda e: -e['gross'])]


def liquidity(db, mode: str | None = None) -> list[dict]:
    from ..trading.common import quote
    out = []
    held = db.execute('SELECT DISTINCT p.account_id, p.instrument_id, i.symbol FROM pf_positions p JOIN cfg_instruments i ON i.id=p.instrument_id '
                      'WHERE p.quantity <> 0 AND (%s::text IS NULL OR p.mode=%s)', (mode, mode)).fetchall()
    for h in held:
        q = quote(db, h['account_id'], h['instrument_id'])
        now = ((D(q['ask']) - D(q['bid'])) / D(q['mid']) * 100) if q and q.get('mid') else None
        hist = db.execute("""SELECT avg((quote_ask - quote_bid) / NULLIF((quote_ask + quote_bid) / 2, 0) * 100) AS normal,
                                    avg(abs(slippage)) AS slip, count(*) AS n FROM oms_fills
                             WHERE instrument_id=%s AND at > now() - interval '30 days' AND quote_ask IS NOT NULL""",
                          (str(h['instrument_id']),)).fetchone()
        normal = D(hist['normal']) if hist and hist['normal'] is not None else None
        out.append({'account_id': str(h['account_id']), 'symbol': h['symbol'], 'spread_pct_now': str(now.quantize(Decimal('0.0001'))) if now is not None else None,
                    'spread_pct_normal': str(normal.quantize(Decimal('0.0001'))) if normal is not None else None,
                    'spread_ratio': str((now / normal).quantize(Decimal('0.01'))) if now is not None and normal else None,
                    'avg_slippage': str(D(hist['slip']).quantize(Decimal('0.00001'))) if hist and hist['slip'] is not None else None,
                    'fills_30d': int(hist['n']) if hist else 0,
                    'flag': 'WIDE' if now is not None and normal and now > normal * 2 else None})
    return out


def attribution(db, mode: str | None = None, since: datetime | None = None) -> list[dict]:
    since = since or portfolio.trading_day_start(db)
    rows = db.execute("""SELECT COALESCE(s.code, 'Manual') AS strategy, d.id AS deployment_id, i.symbol, a.code AS account, f.currency,
                                sum(f.realised_pnl) AS realised, count(*) AS fills
                         FROM oms_fills f JOIN cfg_accounts a ON a.id=f.account_id JOIN cfg_instruments i ON i.id=f.instrument_id
                         LEFT JOIN cfg_deployments d ON d.id=f.deployment_id LEFT JOIN cfg_strategies s ON s.id=d.strategy_id
                         WHERE f.at >= %s AND (%s::text IS NULL OR f.mode=%s)
                         GROUP BY 1, 2, 3, 4, 5 ORDER BY 1, 3""", (since, mode, mode)).fetchall()
    unreal: dict = {}
    for p in portfolio.positions(db, None, mode=mode):
        key = str(p.get('deployment_id') or '')
        if p.get('unrealised_account') is not None:
            unreal[key] = unreal.get(key, ZERO) + p['unrealised_account']
    out: dict = {}
    for r in rows:
        k = (r['strategy'], r['currency'])
        e = out.setdefault(k, {'strategy': r['strategy'], 'currency': r['currency'], 'realised': ZERO, 'fills': 0, 'runs': set(), 'symbols': set()})
        e['realised'] += D(r['realised']); e['fills'] += r['fills']; e['symbols'].add(r['symbol'])
        if r['deployment_id']:
            e['runs'].add(str(r['deployment_id']))
    res = []
    for e in out.values():
        u = sum((unreal.get(x, ZERO) for x in e['runs']), ZERO)
        res.append({'strategy': e['strategy'], 'currency': e['currency'], 'realised': str(e['realised'].quantize(C2)), 'open_unrealised': str(u.quantize(C2)),
                    'fills': e['fills'], 'runs': len(e['runs']), 'symbols': sorted(e['symbols'])})
    return sorted(res, key=lambda r: D(r['realised']))


def cockpit(db, mode: str | None = None) -> dict:
    from . import monitor, playbooks, settings, states
    cfg = settings.get(db)
    util = [store.clean(r) for r in db.execute("""SELECT u.*, a.code AS account, CASE u.scope WHEN 'ACCOUNT' THEN a.code WHEN 'INSTRUMENT' THEN (SELECT symbol FROM cfg_instruments WHERE id=u.target_id)
                    WHEN 'STRATEGY' THEN (SELECT code FROM cfg_strategies WHERE id=u.target_id) WHEN 'DESK' THEN (SELECT name FROM ws_workspaces WHERE id=u.target_id)
                    WHEN 'BROKER' THEN (SELECT name FROM cfg_providers WHERE id=u.target_id) WHEN 'USER' THEN (SELECT username FROM cfg_users WHERE id=u.target_id)
                    WHEN 'DEPLOYMENT' THEN (SELECT s.code || ' · ' || i.symbol FROM cfg_deployments d JOIN cfg_strategies s ON s.id=d.strategy_id
                                            JOIN cfg_instruments i ON i.id=d.instrument_id WHERE d.id=u.target_id) END AS target_name,
               (SELECT code FROM cfg_accounts WHERE id=u.account_id) AS account_code FROM risk_utilisation u LEFT JOIN cfg_accounts a ON a.id=u.target_id
                                                  WHERE %s::text IS NULL OR u.mode=%s ORDER BY u.pct DESC""", (mode, mode)).fetchall()]
    exp = portfolio.exposure(db, None, mode)
    accounts = []
    for a in exp['accounts']:
        eq = portfolio.equity(db, a['account_id'], mode)
        accounts.append({'account_id': a['account_id'], 'account': a['account_code'], 'currency': a['currency'], 'equity': str(D(eq['equity']).quantize(C2)),
                         'drawdown_pct': str(eq['drawdown_pct']), 'day_pnl': str(portfolio.day_pnl(db, a['account_id'], None, mode).quantize(C2)),
                         'gross': str(a['gross'].quantize(C2)), 'net': str(a['net'].quantize(C2))})
    events = [store.clean(r) for r in db.execute('SELECT * FROM risk_events ORDER BY at DESC LIMIT 40').fetchall()]
    day = portfolio.trading_day_start(db)
    refused = db.execute('SELECT count(*) AS n FROM risk_decisions WHERE NOT approved AND at >= %s', (day,)).fetchone()['n']
    worst = max((D(u['pct']) for u in util), default=ZERO)
    st = states.listing(db)
    return {'mode': cfg['mode'], 'book': mode or 'ALL', 'headline': {
        'worst_utilisation_pct': str(worst), 'states': len(st), 'halted': sum(1 for s in st if s['state'] in ('HALTED', 'FLATTEN')),
        'approvals': len(playbooks.approvals(db)), 'open_cases': db.execute("SELECT count(*) AS n FROM risk_cases WHERE status <> 'CLOSED'").fetchone()['n'],
        'refused_today': refused, 'monitor': monitor.health(db)['status']},
        'accounts': accounts, 'utilisation': util, 'states': st, 'approvals': playbooks.approvals(db), 'events': events,
        'unvalued': exp['unvalued']}


def save_report(db, actor: str, kind: str, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    day = portfolio.trading_day_start(db, now)
    content = {'cockpit': cockpit(db), 'attribution': attribution(db, None, day), 'concentration': concentration(db), 'brokers': brokers(db),
               'breaches': [store.clean(r) for r in db.execute("SELECT * FROM risk_events WHERE kind IN ('BREACH','STATE','BEHAVIOUR','SIGNAL') "
                                                                "AND at >= %s ORDER BY at", (day,)).fetchall()],
               'refused': [store.clean(r) for r in db.execute('SELECT order_id, account_id, instrument_id, side, requested_qty, reasons, explain, at '
                                                              'FROM risk_decisions WHERE NOT approved AND at >= %s ORDER BY at', (day,)).fetchall()],
               'cases': [store.clean(r) for r in db.execute("SELECT id, title, severity, status, cause FROM risk_cases WHERE opened_at >= %s OR status <> 'CLOSED'",
                                                            (day,)).fetchall()]}
    import json
    row = db.execute('INSERT INTO risk_reports(id, kind, trading_day, content, created_by) VALUES (%s,%s,%s,%s,%s) RETURNING id, kind, trading_day, at',
                     (uuid4(), kind, day.date(), Jsonb(json.loads(json.dumps(content, default=str))), actor)).fetchone()
    db.execute("INSERT INTO risk_events(id, kind, level, message) VALUES (%s,'REPORT','INFO',%s)", (uuid4(), f'{kind.lower()} risk report for {day:%Y-%m-%d}'))
    return store.clean(row)


def reports(db, limit: int = 60) -> list[dict]:
    return [store.clean(r) for r in db.execute('SELECT id, kind, trading_day, created_by, at FROM risk_reports ORDER BY at DESC LIMIT %s', (limit,)).fetchall()]


def report(db, report_id) -> dict | None:
    r = db.execute('SELECT * FROM risk_reports WHERE id=%s', (str(report_id),)).fetchone()
    return store.clean(r) if r else None
