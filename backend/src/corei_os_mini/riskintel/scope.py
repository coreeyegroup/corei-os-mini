"""Which orders and positions a risk scope covers (1.28.0).

Why it exists: playbooks and the monitor act on a scope (firm, account, strategy, instrument, run, desk, broker,
user) and must find exactly the working orders and open positions under it — no more, no fewer.
Purpose: positions(db, scope, target_id) and working_orders(db, scope, target_id, adding_only).
Must never: return an order whose outcome is UNKNOWN as cancellable (it is resolved, never resent or cancelled blind);
write anything.
Dependencies: database tables only. Consumers: riskintel.playbooks, riskintel.monitor, riskintel.whatif.
Architectural position: Stage 5, read helper.
"""
from __future__ import annotations

from decimal import Decimal

_WHERE = {
    'FIRM': ('TRUE', False),
    'POSITION': ('{t}.id=%s', True),   # one position (positions only: the longest-holding rule)
    'ACCOUNT': ('{t}.account_id=%s', True),
    'INSTRUMENT': ('{t}.instrument_id=%s', True),
    'DEPLOYMENT': ('{t}.deployment_id=%s', True),
    'STRATEGY': ('{t}.deployment_id IN (SELECT id FROM cfg_deployments WHERE strategy_id=%s)', True),
    'DESK': ('{t}.deployment_id IN (SELECT deployment_id FROM ws_runs WHERE workspace_id=%s)', True),
    'BROKER': ('{t}.account_id IN (SELECT a.id FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE c.provider_id=%s)', True),
}
WORKING = ('APPROVED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED')


def _clause(scope: str, target_id, t: str) -> tuple[str, list]:
    if scope == 'USER':
        return (f'{t}.account_id IN (SELECT account_id FROM oms_orders WHERE created_by=(SELECT username FROM cfg_users WHERE id=%s))', [str(target_id)])
    sql, needs = _WHERE[scope]
    return sql.format(t=t), ([str(target_id)] if needs else [])


def positions(db, scope: str, target_id) -> list[dict]:
    sql, args = _clause(scope, target_id, 'p')
    return [dict(r) for r in db.execute(f'SELECT p.* FROM pf_positions p WHERE p.quantity <> 0 AND {sql} ORDER BY p.opened_at', args).fetchall()]


def working_orders(db, scope: str, target_id, adding_only: bool = False) -> list[dict]:
    """Working orders under the scope (never UNKNOWN, SUBMITTED-at-broker or pending ones: those are resolved first).
    adding_only: only those that would make the position larger."""
    sql, args = _clause(scope, target_id, 'o')
    if scope == 'USER':
        sql, args = 'o.created_by=(SELECT username FROM cfg_users WHERE id=%s)', [str(target_id)]
    rows = [dict(r) for r in db.execute(f'SELECT o.* FROM oms_orders o WHERE o.state = ANY(%s) AND {sql} ORDER BY o.created_at',
                                         [list(WORKING)] + args).fetchall()]
    if not adding_only:
        return rows
    out = []
    for o in rows:
        r = db.execute('SELECT COALESCE(sum(quantity), 0) AS q FROM pf_positions WHERE account_id=%s AND instrument_id=%s AND mode=%s',
                       (str(o['account_id']), str(o['instrument_id']), o['mode'])).fetchone()
        held = Decimal(r['q'])
        signed = Decimal(o['quantity']) if o['side'] == 'BUY' else -Decimal(o['quantity'])
        if held == 0 or (held > 0) == (signed > 0):
            out.append(o)
    return out
